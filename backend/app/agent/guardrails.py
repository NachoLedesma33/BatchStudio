from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any

from app.agent.registry import AgentTool

_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_WINDOWS_PATH = re.compile(r"^[A-Za-z]:")
_DENIED_ENDPOINTS = (
    "/system/pick-",
    "/system/reveal",
    "/files/import",
    "/folders/import",
    "/rules",
    "/watched",
)
_DENIED_CHARS = frozenset(";|&$`\r\n\t")


class GuardError(ValueError):
    pass


@dataclass(frozen=True)
class GuardResult:
    allowed: bool
    reason: str
    arguments: dict[str, Any]


def _clean_string(value: str, max_string: int) -> str:
    if len(value) > max_string:
        raise GuardError("argument_too_long")
    if ".." in value or "\\" in value:
        raise GuardError("path_traversal")
    if value.startswith("/") or _WINDOWS_PATH.match(value):
        raise GuardError("absolute_path")
    if _URL.match(value):
        raise GuardError("url_not_allowed")
    if any(char in _DENIED_CHARS or ord(char) < 32 for char in value):
        raise GuardError("unsafe_characters")
    return value


def _clean(value: Any, depth: int, max_depth: int, max_string: int, max_items: int) -> Any:
    if depth > max_depth:
        raise GuardError("too_deep")
    if isinstance(value, str):
        return _clean_string(value, max_string)
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise GuardError("invalid_number")
        return value
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not _KEY.match(key):
                raise GuardError("invalid_key")
            result[key] = _clean(item, depth + 1, max_depth, max_string, max_items)
        return result
    if isinstance(value, (list, tuple)):
        if len(value) > max_items:
            raise GuardError("too_many_items")
        return [_clean(item, depth + 1, max_depth, max_string, max_items) for item in value]
    raise GuardError("unsupported_argument_type")


class Guardrails:
    def __init__(
        self,
        *,
        max_bytes: int = 65_536,
        max_depth: int = 8,
        max_string: int = 4_096,
        max_items: int = 1_000,
    ) -> None:
        self.max_bytes = max_bytes
        self.max_depth = max_depth
        self.max_string = max_string
        self.max_items = max_items

    def check(self, tool: AgentTool, arguments: Mapping[str, Any] | None) -> GuardResult:
        if any(fragment in tool.endpoint.lower() for fragment in _DENIED_ENDPOINTS):
            return GuardResult(False, "denied_endpoint", {})
        if tool.method.upper() not in {"GET", "POST", "PATCH", "PUT", "DELETE"}:
            return GuardResult(False, "denied_method", {})
        if arguments is None or not isinstance(arguments, Mapping):
            return GuardResult(False, "invalid_arguments", {})

        try:
            cleaned = _clean(arguments, 0, self.max_depth, self.max_string, self.max_items)
        except GuardError as error:
            return GuardResult(False, str(error), {})

        raw = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode("utf-8")) > self.max_bytes:
            return GuardResult(False, "payload_too_large", {})

        return GuardResult(True, "allowed", cleaned)
