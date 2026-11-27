from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pymupdf
import pytest
from fastapi.testclient import TestClient

import app.services.container as container_module
from app.core.config import AppConfig
from app.db.connection import Database
from app.main import create_app
from app.services.container import Services, build_services
from app.storage.base import StorageBackend

SESSION_ID = "sess-cloud-worker"
TOKEN = "token-cloud-worker"
BUCKET = "batchstudio-test"


class MemoryS3(StorageBackend):
    """S3 mínimo en memoria: materializa desde bytes y firma URLs falsas."""

    scheme = "s3"

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def uri(self, key: str) -> str:
        return f"s3://{BUCKET}/{quote(key.lstrip('/'), safe='/')}"

    def _key(self, uri: str) -> str:
        prefix = f"s3://{BUCKET}/"
        if not uri.startswith(prefix):
            raise ValueError(f"URI ajena: {uri}")
        return uri[len(prefix) :]

    def key(self, uri: str) -> str:
        return self._key(uri)

    def save(self, local_path: Path | str, key: str) -> str:
        self.objects[key.lstrip("/")] = Path(local_path).read_bytes()
        return self.uri(key)

    def materialize(self, uri: str, dest: Path | str) -> Path:
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.objects[self._key(uri)])
        return target

    def delete(self, uri: str) -> bool:
        self.objects.pop(self._key(uri), None)
        return True

    def url(self, uri: str, *, expires_in: int = 300) -> str | None:
        return f"https://signed.example/{quote(self._key(uri), safe='/')}?exp={expires_in}"


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Services, MemoryS3]]:
    db_path = tmp_path / "cloud.db"
    config = AppConfig(
        mode="cloud",
        storage="s3",
        db_url=f"sqlite:///{db_path.as_posix()}",
        data_dir=tmp_path / "data",
    )
    storage = MemoryS3()
    monkeypatch.setattr(container_module, "PostgresDatabase", lambda url: Database(db_path))
    monkeypatch.setattr(container_module, "build_storage", lambda cfg: storage)
    services = build_services(config=config, db_path=db_path)
    services.sessions.create("Sesión cloud", SESSION_ID, owner_id="owner-cloud")
    services.api_tokens.create(SESSION_ID, TOKEN)
    app = create_app(
        services=services,
        require_token=False,
        strict_host=False,
        start_worker=False,
    )
    try:
        with TestClient(app) as client:
            yield client, services, storage
    finally:
        services.close()


def _make_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "CLOUD WORKER")
    doc.save(path)
    doc.close()


def test_cloud_worker_materializes_inputs_and_publishes_outputs(
    cloud: tuple[TestClient, Services, MemoryS3], tmp_path: Path
) -> None:
    client, services, storage = cloud
    headers = {"X-PDFBS-Token": TOKEN}
    source = tmp_path / "origen.pdf"
    _make_pdf(source)

    with source.open("rb") as handle:
        uploaded = client.post(
            "/api/files/upload",
            files={"files": (source.name, handle, "application/pdf")},
            headers=headers,
        )
    assert uploaded.status_code == 200, uploaded.text
    doc = uploaded.json()["documents"][0]
    assert doc["path"].startswith(f"s3://{BUCKET}/"), doc["path"]

    job = services.jobs.create(kind="merge", session_id=SESSION_ID, params={})
    job_id = job["id"]
    assert services.worker.run_once() is True

    finished = services.jobs.get(job_id)
    assert finished["status"] == "completed", finished
    output = finished["output"] or {}
    assert output["output_path"].startswith(f"s3://{BUCKET}/"), output
    output_key = storage.key(output["output_path"])
    assert output_key in storage.objects
    assert storage.objects[output_key].startswith(b"%PDF")

    raw = str(output)
    assert services.config.temp_dir.as_posix() not in raw.replace("\\", "/")
    for item in finished["items"]:
        assert str(item.get("output_path") or "").startswith(f"s3://{BUCKET}/")

    history = services.history.list_for_session(SESSION_ID)
    assert history
    assert f"s3://{BUCKET}/" in str(history[0]["outputs"])

    download = client.get(
        "/api/artifacts/download",
        params={"job_id": job_id, "uri": output["output_path"]},
        headers=headers,
        follow_redirects=False,
    )
    assert download.status_code == 307
    assert download.headers["location"].startswith("https://signed.example/")

    foreign_session = services.sessions.create("Otro", "otra-sesion", owner_id="otro-owner")
    foreign_token = services.api_tokens.create(foreign_session["id"], "token-otro")
    denied = client.get(
        "/api/artifacts/download",
        params={"job_id": job_id, "uri": output["output_path"]},
        headers={"X-PDFBS-Token": foreign_token},
        follow_redirects=False,
    )
    assert denied.status_code == 404
