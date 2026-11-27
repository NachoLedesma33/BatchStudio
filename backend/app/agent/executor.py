from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.agent.audit import AgentAuditLog
from app.agent.guardrails import Guardrails
from app.agent.policy import AgentPolicy, Decision
from app.agent.registry import AgentToolRegistry

Dispatch = Callable[[str, str, dict[str, Any]], Any]

_DENIED = Decision(False, "denied", False, "")


@dataclass(frozen=True)
class ExecutionResult:
    status: str
    tool: str
    data: Any = None
    error: str = ""
    approval_token: str = ""
    audit_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "tool": self.tool,
            "data": self.data,
            "error": self.error,
            "approval_token": self.approval_token,
            "audit_seq": self.audit_seq,
        }


@dataclass
class _PendingApproval:
    session_id: str
    tool: str
    fingerprint: str
    expires_at: float


@dataclass
class AgentExecutor:
    registry: AgentToolRegistry
    policy: AgentPolicy
    guardrails: Guardrails
    audit: AgentAuditLog
    dispatch: Dispatch
    max_calls_per_session: int = 32
    approval_ttl_seconds: float = 300.0
    clock: Callable[[], float] = field(default=time.monotonic)
    _calls: dict[str, int] = field(default_factory=dict)
    _pending: dict[str, _PendingApproval] = field(default_factory=dict)

    def _fingerprint(self, tool: str, arguments: Mapping[str, Any]) -> str:
        raw = json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return f"{tool}:{raw}"

    def _result(
        self,
        status: str,
        tool: str,
        *,
        data: Any = None,
        error: str = "",
        approval_token: str = "",
        session_id: str = "",
        decision: Decision = _DENIED,
        arguments: Mapping[str, Any] | None = None,
        outcome: str = "",
    ) -> ExecutionResult:
        event = self.audit.record(session_id or "unknown", tool, decision, arguments, outcome or status, error)
        return ExecutionResult(status, tool, data, error, approval_token, event.seq)

    def execute(
        self,
        session_id: str,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
        approval_token: str | None = None,
    ) -> ExecutionResult:
        tool = self.registry.get(tool_name)
        if tool is None:
            return self._result("denied", tool_name, error="unknown_tool", session_id=session_id)

        decision = self.policy.authorize(tool_name, arguments)
        if not decision.allowed:
            return self._result(
                "denied",
                tool_name,
                error=decision.reason,
                session_id=session_id,
                decision=decision,
                arguments=arguments,
            )

        guarded = self.guardrails.check(tool, arguments)
        if not guarded.allowed:
            return self._result(
                "denied",
                tool_name,
                error=guarded.reason,
                session_id=session_id,
                decision=decision,
                arguments=arguments,
            )

        calls = self._calls.get(session_id, 0)
        if calls >= self.max_calls_per_session:
            return self._result(
                "denied",
                tool_name,
                error="call_limit_exceeded",
                session_id=session_id,
                decision=decision,
                arguments=guarded.arguments,
            )

        if decision.approval_required:
            fingerprint = self._fingerprint(tool_name, guarded.arguments)
            if not approval_token:
                token = secrets.token_urlsafe(24)
                self._pending[token] = _PendingApproval(
                    session_id, tool_name, fingerprint, self.clock() + self.approval_ttl_seconds
                )
                return self._result(
                    "approval_required",
                    tool_name,
                    approval_token=token,
                    session_id=session_id,
                    decision=decision,
                    arguments=guarded.arguments,
                    outcome="pending",
                )

            pending = self._pending.pop(approval_token, None)
            if (
                pending is None
                or pending.session_id != session_id
                or pending.tool != tool_name
                or pending.fingerprint != fingerprint
                or pending.expires_at < self.clock()
            ):
                return self._result(
                    "denied",
                    tool_name,
                    error="invalid_approval",
                    session_id=session_id,
                    decision=decision,
                    arguments=guarded.arguments,
                )

        self._calls[session_id] = calls + 1
        try:
            data = self.dispatch(tool.method, tool.endpoint, guarded.arguments)
        except Exception:  # noqa: BLE001 - fallo cerrado: nunca filtrar detalle interno al agente
            return self._result(
                "error",
                tool_name,
                error="dispatch_failed",
                session_id=session_id,
                decision=decision,
                arguments=guarded.arguments,
            )
        return self._result(
            "ok",
            tool_name,
            data=data,
            session_id=session_id,
            decision=decision,
            arguments=guarded.arguments,
        )

    def cancel_pending(self, session_id: str) -> int:
        tokens = [token for token, item in self._pending.items() if item.session_id == session_id]
        for token in tokens:
            self._pending.pop(token, None)
        return len(tokens)
