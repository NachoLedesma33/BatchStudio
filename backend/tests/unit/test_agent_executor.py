from __future__ import annotations

from app.agent.audit import AgentAuditLog
from app.agent.executor import AgentExecutor
from app.agent.guardrails import Guardrails
from app.agent.policy import AgentPolicy
from app.agent.registry import AgentToolRegistry

ALL_SCOPES = ["agent:read", "agent:plan", "agent:run", "agent:write"]


def build_executor(dispatch=None) -> tuple[AgentExecutor, list[tuple[str, str, dict]]]:
    calls: list[tuple[str, str, dict]] = []

    def default_dispatch(method: str, endpoint: str, arguments: dict) -> str:
        calls.append((method, endpoint, arguments))
        return "ok"

    executor = AgentExecutor(
        registry=AgentToolRegistry(["merge"]),
        policy=AgentPolicy(AgentToolRegistry(["merge"]), ALL_SCOPES),
        guardrails=Guardrails(),
        audit=AgentAuditLog(clock=lambda: "2026-11-27T00:00:00+00:00"),
        dispatch=dispatch or default_dispatch,
    )
    return executor, calls


def test_allowed_call_reaches_dispatch_with_sanitized_arguments() -> None:
    executor, calls = build_executor()
    result = executor.execute("s1", "documents.list", {"name": "a.pdf", "extra": 1})

    assert result.status == "ok"
    assert result.data == "ok"
    assert calls == [("GET", "/api/documents", {"name": "a.pdf", "extra": 1})]
    assert executor.audit.events()[0].outcome == "ok"
    assert result.to_dict()["audit_seq"] == 1


def test_unknown_tool_and_missing_scope_are_denied() -> None:
    executor, calls = build_executor()

    assert executor.execute("s1", "shell", {}).error == "unknown_tool"
    restricted = AgentExecutor(
        AgentToolRegistry(["merge"]),
        AgentPolicy(AgentToolRegistry(["merge"])),
        Guardrails(),
        AgentAuditLog(),
        executor.dispatch,
    )
    assert restricted.execute("s1", "operation.run.merge", {}).error == "missing_scope"
    assert calls == []
    assert [event.outcome for event in executor.audit.events()] == ["denied"]


def test_guardrail_denial_never_dispatches() -> None:
    executor, calls = build_executor()
    result = executor.execute("s1", "documents.list", {"path": "../secreto.pdf"})

    assert result.status == "denied"
    assert result.error == "path_traversal"
    assert calls == []


def test_l2_requires_one_time_approval_bound_to_arguments() -> None:
    executor, calls = build_executor()
    first = executor.execute("s1", "documents.delete", {"ids": ["a", "b"]})

    assert first.status == "approval_required"
    assert first.approval_token
    assert calls == []

    second = executor.execute("s1", "documents.delete", {"ids": ["a", "b"]}, first.approval_token)
    assert second.status == "ok"
    assert len(calls) == 1

    third = executor.execute("s1", "documents.delete", {"ids": ["a", "b"]}, first.approval_token)
    assert third.status == "denied"
    assert third.error == "invalid_approval"

    again = executor.execute("s1", "documents.delete", {"ids": ["a", "b"]})
    tampered = executor.execute("s1", "documents.delete", {"ids": ["otro"]}, again.approval_token)
    assert tampered.error == "invalid_approval"
    assert len(calls) == 1


def test_call_limit_and_cancel_pending() -> None:
    executor, calls = build_executor()
    executor.max_calls_per_session = 1

    assert executor.execute("s1", "documents.list", {}).status == "ok"
    assert executor.execute("s1", "documents.list", {}).error == "call_limit_exceeded"
    assert executor.execute("s2", "documents.list", {}).status == "ok"
    assert len(calls) == 2

    executor.execute("s3", "documents.delete", {})
    assert executor.cancel_pending("s3") == 1
    assert executor.cancel_pending("s3") == 0


def test_dispatch_failure_is_reported_without_leaking_details() -> None:
    def broken(method: str, endpoint: str, arguments: dict) -> str:
        raise RuntimeError("conn string: postgres://user:secret@host")

    executor, _ = build_executor(broken)
    result = executor.execute("s1", "documents.list", {})

    assert result.status == "error"
    assert result.error == "dispatch_failed"
    assert "secret" not in str(result.to_dict())


def test_expired_approval_is_rejected() -> None:
    executor, calls = build_executor()
    executor.clock = lambda: 0.0
    executor.approval_ttl_seconds = 1
    pending = executor.execute("s1", "documents.delete", {})

    executor.clock = lambda: 10.0
    result = executor.execute("s1", "documents.delete", {}, pending.approval_token)
    assert result.error == "invalid_approval"
    assert calls == []
