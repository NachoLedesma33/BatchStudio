from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from typing import Any

from app.agent.policy import Decision

_MAX_STRING = 512
_MAX_DEPTH = 6
_MAX_ITEMS = 100
_REDACTED = "[REDACTED]"
_TRUNCATED = "[TRUNCATED]"
_SENSITIVE = (
    "password",
    "secret",
    "token",
    "credential",
    "authorization",
    "api_key",
    "apikey",
    "private_key",
    "cookie",
    "path",
    "filepath",
    "url",
)
_OUTCOMES = frozenset({"pending", "ok", "denied", "rejected", "error"})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _truncate(value: str) -> str:
    if len(value) <= _MAX_STRING:
        return value
    return value[:_MAX_STRING] + _TRUNCATED


def _clean(value: Any, depth: int = 0) -> Any:
    if depth >= _MAX_DEPTH:
        return _TRUNCATED
    if isinstance(value, str):
        return _truncate(value)
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else "[INVALID_NUMBER]"
    if isinstance(value, Mapping):
        return {
            str(key): _REDACTED if any(word in str(key).lower() for word in _SENSITIVE) else _clean(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        cleaned = [_clean(item, depth + 1) for item in items[:_MAX_ITEMS]]
        if len(items) > _MAX_ITEMS:
            cleaned.append(_TRUNCATED)
        return cleaned
    return _truncate(str(value))


def redact_arguments(arguments: Mapping[str, Any] | None) -> str:
    cleaned = _clean(dict(arguments or {}))
    return json.dumps(cleaned, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


@dataclass(frozen=True)
class AuditEvent:
    seq: int
    at: str
    session_id: str
    tool: str
    scope: str
    allowed: bool
    reason: str
    approval_required: bool
    arguments_json: str
    outcome: str
    error: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at,
            "session_id": self.session_id,
            "tool": self.tool,
            "scope": self.scope,
            "allowed": self.allowed,
            "reason": self.reason,
            "approval_required": self.approval_required,
            "arguments": self.arguments_json,
            "outcome": self.outcome,
            "error": self.error,
        }


class AgentAuditLog:
    def __init__(self, clock: Callable[[], str] | None = None) -> None:
        self._clock = clock or _utc_now
        self._events: list[AuditEvent] = []
        self._lock = threading.Lock()

    def record(
        self,
        session_id: str,
        tool: str,
        decision: Decision,
        arguments: Mapping[str, Any] | None = None,
        outcome: str = "pending",
        error: str = "",
    ) -> AuditEvent:
        session = session_id.strip()[:_MAX_STRING]
        name = tool.strip()[:_MAX_STRING]
        if not session or not name:
            raise ValueError("session_id y tool son obligatorios")
        if outcome not in _OUTCOMES:
            raise ValueError(f"outcome desconocido: {outcome}")

        arguments_json = redact_arguments(arguments)
        with self._lock:
            event = AuditEvent(
                seq=len(self._events) + 1,
                at=self._clock(),
                session_id=session,
                tool=name,
                scope=decision.scope,
                allowed=decision.allowed,
                reason=decision.reason,
                approval_required=decision.approval_required,
                arguments_json=arguments_json,
                outcome=outcome,
                error=_truncate(error),
            )
            self._events.append(event)
        return event

    def events(self, session_id: str | None = None, limit: int | None = None) -> tuple[AuditEvent, ...]:
        with self._lock:
            found = [event for event in self._events if session_id is None or event.session_id == session_id]
        if limit is not None:
            if limit < 0:
                raise ValueError("limit debe ser >= 0")
            found = found[-limit:] if limit else []
        return tuple(found)

    def to_dicts(self, session_id: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        return [event.to_dict() for event in self.events(session_id, limit)]

    def count(self, session_id: str | None = None) -> int:
        return len(self.events(session_id))
