from __future__ import annotations

import shutil
from pathlib import Path

from app.storage.base import StorageBackend


class LocalStorage(StorageBackend):
    """Modo local: la URI ES la ruta absoluta. No se copia nada."""

    scheme = "file"

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root else None

    def save(self, local_path: Path | str, key: str) -> str:
        return str(Path(local_path).resolve())

    def materialize(self, uri: str, dest: Path | str) -> Path:
        source = Path(uri)
        target = Path(dest)
        if source.resolve() == target.resolve():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        return target

    def delete(self, uri: str) -> bool:
        return False

    def url(self, uri: str, *, expires_in: int = 300) -> str | None:
        return None

    def key(self, uri: str) -> str:
        return str(Path(uri).resolve())
