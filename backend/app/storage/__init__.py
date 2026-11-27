from __future__ import annotations

from app.core.config import AppConfig
from app.storage.base import StorageBackend
from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage


def build_storage(config: AppConfig) -> StorageBackend:
    if config.is_cloud:
        if config.storage != "s3":
            raise RuntimeError(f"Storage cloud no soportado: {config.storage!r}")
        return S3Storage(
            bucket=config.s3_bucket,
            endpoint_url=config.s3_endpoint,
            region_name=config.s3_region,
            access_key=config.s3_access_key,
            secret_key=config.s3_secret_key,
        )
    return LocalStorage(config.imports_dir)


__all__ = ["StorageBackend", "LocalStorage", "S3Storage", "build_storage"]
