from __future__ import annotations

import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.models.document import PdfDocument
from app.storage.base import StorageBackend

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(value: str | None, default: str) -> str:
    candidate = Path(value or "").name.strip()
    candidate = _SAFE_NAME.sub("_", candidate).strip("._")
    return candidate or default


class CloudArtifacts:
    """Materializa insumos remotos y publica salidas del job en storage.

    Las operaciones siguen leyendo/escribiendo archivos locales. Este adaptador
    vive en el worker: la DB guarda URIs (`s3://...`), nunca rutas del servidor.
    """

    def __init__(
        self,
        *,
        storage: StorageBackend,
        tmp_root: Path,
        job_id: str,
        session_id: str,
        owner_id: str,
        jobs: Any,
    ) -> None:
        self.storage = storage
        self.root = Path(tmp_root)
        self.job_id = job_id
        self.session_id = session_id
        self.owner_id = owner_id or session_id
        self.jobs = jobs
        self.input_dir = self.root / "inputs"
        self.output_dir = self.root / "outputs"
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def wrap_documents(self, repository: Any) -> Any:
        """Vista de `DocumentRepository` con paths materializados."""

        class MaterializedDocuments:
            def __init__(self, inner: Any, artifacts: "CloudArtifacts") -> None:
                self._inner = inner
                self._artifacts = artifacts

            def included(self, session_id: str) -> list[PdfDocument]:
                docs = self._inner.included(session_id)
                result: list[PdfDocument] = []
                for doc in docs:
                    local = self._artifacts.materialize_input(doc.path, doc.id, doc.name)
                    result.append(doc if local is None else replace(doc, path=local))
                return result

            def __getattr__(self, name: str) -> Any:
                return getattr(self._inner, name)

        return MaterializedDocuments(repository, self)

    def materialize_input(self, uri: str | None, doc_id: str, name: str) -> str | None:
        if not uri or not self.storage.is_ours(uri):
            return uri
        dest = self.input_dir / f"{safe_name(doc_id, 'doc')}_{safe_name(name, 'input.pdf')}"
        self.storage.materialize(uri, dest)
        return str(dest)

    def prepare_params(self, params: dict[str, Any] | None) -> dict[str, Any]:
        """Fuerza salidas temporales; ignora rutas absolutas enviadas por el cliente."""
        prepared = dict(params or {})
        for key in ("image_path", "signature_path"):
            value = prepared.get(key)
            if isinstance(value, str):
                local = self.materialize_input(value, f"{key}_{self.job_id}", Path(value).name)
                if local:
                    prepared[key] = local
        for key in ("images", "paths"):
            values = prepared.get(key)
            if isinstance(values, list):
                prepared[key] = [
                    self.materialize_input(value, f"{key}_{index}", str(value))
                    or value
                    for index, value in enumerate(values)
                    if isinstance(value, str)
                ]

        output_name = safe_name(prepared.get("output_name"), "resultado.pdf")
        if "." not in output_name:
            output_name += ".pdf"
        prepared["output_dir"] = str(self.output_dir)
        prepared["output_path"] = str(self.output_dir / output_name)
        prepared["destination"] = str(self.output_dir)
        prepared["target_dir"] = str(self.output_dir)
        return prepared

    def _files(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for path in self.root.rglob("*"):
            if not path.is_file() or path.is_relative_to(self.input_dir):
                continue
            result[str(path)] = path.stat().st_mtime_ns
        return result

    def snapshot(self) -> dict[str, int]:
        return self._files()

    def publish(self, before: dict[str, int]) -> dict[str, str]:
        current = self._files()
        changed = sorted(path for path, stamp in current.items() if before.get(path) != stamp)
        mapping: dict[str, str] = {}
        scope = safe_name(self.owner_id, "owner")
        session = safe_name(self.session_id, "session")
        job = safe_name(self.job_id, "job")
        for index, path in enumerate(changed):
            key = f"{scope}/{session}/{job}/{index:03d}_{safe_name(Path(path).name, 'output.bin')}"
            uri = self.storage.save(Path(path), key)
            mapping[path] = uri
        return mapping

    def rewrite(self, value: Any, mapping: dict[str, str]) -> Any:
        if isinstance(value, str):
            if value in mapping:
                return mapping[value]
            normalized = str(Path(value))
            if normalized in mapping:
                return mapping[normalized]
            if normalized.startswith(str(self.root)):
                return "<temporary>"
            return value
        if isinstance(value, list):
            return [self.rewrite(item, mapping) for item in value]
        if isinstance(value, dict):
            result: dict[str, Any] = {}
            for key, item in value.items():
                if key == "output_dirs" and isinstance(item, list):
                    uris = [self.rewrite(entry, mapping) for entry in item]
                    result[key] = [uri for uri in uris if isinstance(uri, str) and uri != "<temporary>"]
                else:
                    result[key] = self.rewrite(item, mapping)
            return result
        return value

    def rewrite_job_items(self, mapping: dict[str, str]) -> None:
        job = self.jobs.get(self.job_id) or {}
        for item in job.get("items", []):
            self.jobs.set_item(
                self.job_id,
                int(item["index"]),
                str(item["label"]),
                str(item["status"]),
                output_path=self.rewrite(item.get("output_path"), mapping),
                message=self.rewrite(item.get("message"), mapping),
            )

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
