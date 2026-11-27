from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DATA_DIR = Path.home() / ".pdf-batch-studio"
DEFAULT_CLOUD_DATA_DIR = Path("/tmp/pdf-batch-studio")


def _mode() -> str:
    return os.environ.get("PDFBS_MODE", "local").strip().lower() or "local"


def _env_csv(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw).expanduser() if raw else default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class AppConfig:
    """Rutas y límites reales que usa la aplicación.

    `PDFBS_DATA_DIR` es la única raíz de datos: base de datos, caché,
    importaciones administradas y temporales viven debajo de ella.
    """

    host: str = "127.0.0.1"
    port: int = 8765
    mode: str = field(default_factory=_mode)
    data_dir: Path = field(
        default_factory=lambda: _env_path(
            "PDFBS_DATA_DIR", DEFAULT_CLOUD_DATA_DIR if _mode() == "cloud" else DEFAULT_DATA_DIR
        )
    )
    db_name: str = "app.db"
    db_url: str = field(default_factory=lambda: os.environ.get("PDFBS_DB_URL", "").strip())
    storage: str = field(
        default_factory=lambda: os.environ.get("PDFBS_STORAGE", "s3" if _mode() == "cloud" else "local").strip().lower()
    )
    s3_bucket: str = field(default_factory=lambda: os.environ.get("PDFBS_S3_BUCKET", "").strip())
    s3_endpoint: str = field(default_factory=lambda: os.environ.get("PDFBS_S3_ENDPOINT", "").strip())
    s3_region: str = field(default_factory=lambda: os.environ.get("PDFBS_S3_REGION", "auto").strip())
    s3_access_key: str = field(default_factory=lambda: os.environ.get("PDFBS_S3_ACCESS_KEY", "").strip())
    s3_secret_key: str = field(default_factory=lambda: os.environ.get("PDFBS_S3_SECRET_KEY", "").strip())
    cors_origins: tuple[str, ...] = field(default_factory=lambda: _env_csv("PDFBS_CORS_ORIGINS"))
    allowed_hosts: tuple[str, ...] = field(default_factory=lambda: _env_csv("PDFBS_ALLOWED_HOSTS"))
    max_upload_mb: int = field(default_factory=lambda: _env_int("PDFBS_MAX_UPLOAD_MB", 25))
    rate_limit_per_min: int = field(default_factory=lambda: _env_int("PDFBS_RATE_LIMIT_PER_MIN", 60))
    worker_count: int = field(default_factory=lambda: max(1, _env_int("PDFBS_WORKER_COUNT", 1)))
    max_files: int = field(default_factory=lambda: _env_int("PDFBS_MAX_FILES", 10000))
    max_path_length: int = field(default_factory=lambda: _env_int("PDFBS_MAX_PATH_LENGTH", 4096))
    thumb_cache_mb: int = field(default_factory=lambda: _env_int("PDFBS_THUMB_CACHE_MB", 512))
    capabilities_ttl_seconds: float = 60.0
    dev_no_token: bool = field(default_factory=lambda: os.environ.get("PDFBS_DEV_NO_TOKEN") == "1")
    agent_enabled: bool = field(default_factory=lambda: os.environ.get("PDFBS_AGENT_ENABLED", "1") == "1")
    agent_scopes: tuple[str, ...] = field(
        default_factory=lambda: _env_csv("PDFBS_AGENT_SCOPES") or ("agent:read", "agent:plan")
    )
    agent_max_calls: int = field(default_factory=lambda: max(1, _env_int("PDFBS_AGENT_MAX_CALLS", 32)))
    agent_approval_ttl: float = field(
        default_factory=lambda: max(1.0, _env_float("PDFBS_AGENT_APPROVAL_TTL", 300.0))
    )
    agent_max_payload_kb: int = field(
        default_factory=lambda: max(1, _env_int("PDFBS_AGENT_MAX_PAYLOAD_KB", 64))
    )

    @property
    def is_cloud(self) -> bool:
        return self.mode == "cloud"

    # Rutas derivadas -------------------------------------------------------
    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def db_path(self) -> Path:
        return self.db_dir / self.db_name

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def thumbnail_cache(self) -> Path:
        return self.cache_dir / "thumbs"

    @property
    def imports_dir(self) -> Path:
        return self.data_dir / "imports"

    @property
    def temp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def session_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def migrations_dir(self) -> Path:
        return Path(__file__).resolve().parents[1] / "db" / "migrations"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.db_dir,
            self.cache_dir,
            self.thumbnail_cache,
            self.imports_dir,
            self.temp_dir,
            self.session_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


def build_config() -> AppConfig:
    config = AppConfig()
    if config.mode not in {"local", "cloud"}:
        raise RuntimeError(f"PDFBS_MODE inválido: {config.mode!r} (usá 'local' o 'cloud')")
    if config.is_cloud and not config.db_url:
        raise RuntimeError("PDFBS_DB_URL es obligatorio en modo cloud")
    if config.is_cloud and config.storage == "s3" and not config.s3_bucket:
        raise RuntimeError("PDFBS_S3_BUCKET es obligatorio con PDFBS_STORAGE=s3")
    if config.is_cloud and not config.cors_origins:
        raise RuntimeError("PDFBS_CORS_ORIGINS es obligatorio en modo cloud")
    if config.is_cloud and not config.allowed_hosts:
        raise RuntimeError("PDFBS_ALLOWED_HOSTS es obligatorio en modo cloud")
    valid_scopes = {"agent:read", "agent:plan", "agent:run", "agent:write"}
    invalid_scopes = set(config.agent_scopes) - valid_scopes
    if invalid_scopes:
        raise RuntimeError(f"PDFBS_AGENT_SCOPES contiene scopes inválidos: {sorted(invalid_scopes)}")
    config.ensure_dirs()
    return config


CONFIG = build_config()
