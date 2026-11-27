from __future__ import annotations

from typing import Any

from app.db.connection import Database
from app.db.repositories._common import dumps, loads, now_iso


class SettingsRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def scoped_key(key: str, scope: str = "") -> str:
        """En cloud las claves llevan prefijo de sesión; en local no cambian."""
        return f"s:{scope}:{key}" if scope else key

    def get(self, key: str, default: Any = None, scope: str = "") -> Any:
        row = self.db.connect().execute(
            "SELECT value_json FROM settings WHERE key = ?", (self.scoped_key(key, scope),)
        ).fetchone()
        return loads(row["value_json"], default) if row else default

    def set(self, key: str, value: Any, scope: str = "") -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,"
                " updated_at = excluded.updated_at",
                (self.scoped_key(key, scope), dumps(value), now_iso()),
            )

    def delete(self, key: str, scope: str = "") -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM settings WHERE key = ?", (self.scoped_key(key, scope),))
        return cur.rowcount > 0
