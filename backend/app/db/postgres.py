from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from typing import Any, Iterator
from urllib.parse import parse_qsl, unquote, urlsplit


def _to_pg_sql(sql: str) -> str:
    """Traduce las dos construcciones SQLite que PostgreSQL no entiende."""
    statement = sql.strip()
    if "INSERT OR IGNORE INTO " in statement:
        statement = statement.replace("INSERT OR IGNORE INTO ", "INSERT INTO ", 1)
        statement = statement.rstrip("; \t\r\n") + " ON CONFLICT DO NOTHING"
    elif "INSERT OR REPLACE INTO watch_state" in statement:
        statement = statement.replace("INSERT OR REPLACE INTO watch_state", "INSERT INTO watch_state", 1)
        statement = (
            statement.rstrip("; \t\r\n")
            + " ON CONFLICT (folder_id, file_path) DO UPDATE SET processed_at = EXCLUDED.processed_at"
        )
    return statement.replace("?", "%s")


class _PgConnection:
    """Proxy con la interfaz que ya usan los repositorios (`execute`/`executemany`)."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def execute(self, sql: str, params: Any = None) -> Any:
        return self._conn.execute(_to_pg_sql(sql), params)

    def executemany(self, sql: str, params: Any) -> Any:
        return self._conn.executemany(_to_pg_sql(sql), params)

    def close(self) -> None:
        self._conn.close()


class PostgresDatabase:
    """DB cloud con la misma interfaz que `Database` (SQLite).

    Los repositorios siguen escribiendo SQL con `?` y leyendo filas por nombre
    de columna; la traducción y el row factory viven acá.
    """

    is_postgres = True

    def __init__(self, url: str) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:  # pragma: no cover - dependencia opcional
            raise RuntimeError("Modo cloud requiere psycopg[binary]>=3.1") from exc

        parts = urlsplit(url)
        if parts.scheme not in {"postgres", "postgresql"} or not parts.hostname:
            raise RuntimeError("PDFBS_DB_URL inválida: esperaba postgresql://...")

        pieces = [
            f"host={parts.hostname}",
            f"port={parts.port or 5432}",
            f"dbname={unquote(parts.path.lstrip('/'))}",
            f"user={unquote(parts.username or '')}",
            f"password={unquote(parts.password or '')}",
        ]
        for key, value in parse_qsl(parts.query):
            if re.fullmatch(r"[a-z_]+", key):
                pieces.append(f"{key}={value}")
        conninfo = " ".join(pieces)

        self._psycopg = psycopg
        self._row_factory = dict_row
        self._conninfo = conninfo
        self._local = threading.local()
        bootstrap = self.connect()
        bootstrap.execute(
            "CREATE TABLE IF NOT EXISTS schema_versions"
            " (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )

    def connect(self) -> _PgConnection:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        raw = self._psycopg.connect(self._conninfo, row_factory=self._row_factory, autocommit=True)
        conn = _PgConnection(raw)
        self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[_PgConnection]:
        conn = self.connect()
        conn.execute("BEGIN")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")

    def user_version(self) -> int:
        row = self.connect().execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_versions").fetchone()
        return int(row["version"]) if row else 0

    def set_user_version(self, version: int) -> None:
        from app.db.repositories._common import now_iso

        self.connect().execute(
            "INSERT INTO schema_versions (version, applied_at) VALUES (%s, %s)"
            " ON CONFLICT (version) DO NOTHING",
            (version, now_iso()),
        )

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None
