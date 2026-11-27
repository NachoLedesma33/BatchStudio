from __future__ import annotations

import hashlib
import secrets
from typing import Any

from app.db.connection import Database
from app.db.repositories._common import now_iso


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


class ApiTokenRepository:
    """Tokens opacos para modo cloud. Nunca se guarda el token en claro."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, session_id: str, token: str | None = None) -> str:
        value = token or new_token()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO api_tokens (token_hash, session_id, created_at, revoked_at)"
                " VALUES (?, ?, ?, NULL)",
                (hash_token(value), session_id, now_iso()),
            )
        return value

    def resolve(self, token: str | None) -> tuple[str, str] | None:
        if not token:
            return None
        row = self.db.connect().execute(
            "SELECT s.owner_id, t.session_id FROM api_tokens t"
            " JOIN sessions s ON s.id = t.session_id"
            " WHERE t.token_hash = ? AND t.revoked_at IS NULL",
            (hash_token(token),),
        ).fetchone()
        if not row:
            return None
        return row["owner_id"], row["session_id"]

    def revoke(self, token: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE api_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (now_iso(), hash_token(token)),
            )
        return cur.rowcount > 0

    def count(self) -> int:
        row = self.db.connect().execute("SELECT COUNT(*) AS total FROM api_tokens").fetchone()
        return int(row["total"])

    def _row(self, row: Any) -> dict[str, Any]:
        return dict(row)
