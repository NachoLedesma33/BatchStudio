from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any

from app.agent.registry import AgentToolRegistry

DEFAULT_SCOPES: frozenset[str] = frozenset({"agent:read", "agent:plan"})


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    approval_required: bool
    scope: str

    def to_dict(self) -> dict[str, bool | str]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "approval_required": self.approval_required,
            "scope": self.scope,
        }


def _denied(reason: str, scope: str = "") -> Decision:
    return Decision(allowed=False, reason=reason, approval_required=False, scope=scope)


def _invalid_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return not isfinite(value)
    if isinstance(value, dict):
        return any(_invalid_number(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_invalid_number(item) for item in value)
    return False


class AgentPolicy:
    def __init__(self, registry: AgentToolRegistry, scopes: Iterable[str] = DEFAULT_SCOPES) -> None:
        self._registry = registry
        self._scopes = frozenset(scopes)

    def authorize(self, name: str, arguments: Mapping[str, Any] | None = None) -> Decision:
        tool = self._registry.get(name)
        if tool is None:
            return _denied("unknown_tool")

        if tool.scope not in self._scopes:
            return _denied("missing_scope", tool.scope)

        if arguments is None or not isinstance(arguments, Mapping):
            return _denied("invalid_arguments", tool.scope)
        if _invalid_number(arguments):
            return _denied("invalid_arguments", tool.scope)

        if tool.level == "L2":
            return Decision(
                allowed=True,
                reason="approval_required",
                approval_required=True,
                scope=tool.scope,
            )

        return Decision(
            allowed=True,
            reason="allowed",
            approval_required=False,
            scope=tool.scope,
        )
