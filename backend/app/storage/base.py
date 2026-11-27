from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class StorageBackend(ABC):
    """Contrato mínimo para archivos de entrada y salida."""

    scheme: str = "local"

    @abstractmethod
    def save(self, local_path: Path | str, key: str) -> str:
        """Guarda un archivo local y devuelve la URI persistente."""

    @abstractmethod
    def materialize(self, uri: str, dest: Path | str) -> Path:
        """Copia la URI a un archivo local temporal y devuelve ese path."""

    @abstractmethod
    def delete(self, uri: str) -> bool:
        """Borra el objeto. En local nunca borra el original del usuario."""

    @abstractmethod
    def url(self, uri: str, *, expires_in: int = 300) -> str | None:
        """URL temporal para descarga; `None` si el archivo es local."""

    def key(self, uri: str) -> str:
        """Clave lógica del objeto; cada backend valida el prefijo."""
        prefix = f"{self.scheme}://"
        return uri[len(prefix) :] if uri.startswith(prefix) else uri

    @classmethod
    def is_ours(cls, uri: str | None) -> bool:
        return bool(uri and uri.startswith(f"{cls.scheme}://"))
