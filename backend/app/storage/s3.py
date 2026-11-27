from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, unquote

from app.storage.base import StorageBackend


class S3Storage(StorageBackend):
    """Storage S3-compatible (Cloudflare R2, MinIO, AWS S3)."""

    scheme = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str = "",
        region_name: str = "auto",
        access_key: str = "",
        secret_key: str = "",
    ) -> None:
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover - dependencia opcional
            raise RuntimeError("Modo cloud con S3 requiere boto3>=1.34") from exc
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            region_name=region_name,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
        )

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{quote(key.lstrip('/'), safe='/')}"

    def _key(self, uri: str) -> str:
        prefix = f"s3://{self.bucket}/"
        if not uri.startswith(prefix):
            raise ValueError(f"URI no pertenece al bucket: {uri}")
        return unquote(uri[len(prefix) :])

    def key(self, uri: str) -> str:
        return self._key(uri)

    def save(self, local_path: Path | str, key: str) -> str:
        self.client.upload_file(str(local_path), self.bucket, key.lstrip("/"))
        return self.uri(key)

    def materialize(self, uri: str, dest: Path | str) -> Path:
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, self._key(uri), str(target))
        return target

    def delete(self, uri: str) -> bool:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(uri))
        return True

    def url(self, uri: str, *, expires_in: int = 300) -> str | None:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": self._key(uri)},
            ExpiresIn=expires_in,
        )
