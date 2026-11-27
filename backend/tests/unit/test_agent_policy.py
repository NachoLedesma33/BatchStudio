from __future__ import annotations

from app.agent.policy import AgentPolicy
from app.agent.registry import AgentToolRegistry


def policy_with_all_scopes() -> AgentPolicy:
    return AgentPolicy(
        AgentToolRegistry(["merge"]),
        ["agent:read", "agent:plan", "agent:run", "agent:write"],
    )


def test_default_scopes_allow_only_read_and_plan() -> None:
    policy = AgentPolicy(AgentToolRegistry(["merge"]))

    assert policy.authorize("documents.list", {}).allowed is True
    assert policy.authorize("operation.preview.merge", {}).allowed is True
    assert policy.authorize("operation.run.merge", {}).reason == "missing_scope"
    assert policy.authorize("documents.delete", {}).reason == "missing_scope"


def test_l1_runs_without_approval_when_scope_granted() -> None:
    decision = policy_with_all_scopes().authorize("operation.run.merge", {})

    assert decision.allowed is True
    assert decision.approval_required is False
    assert decision.scope == "agent:run"


def test_l2_always_requires_approval() -> None:
    decision = policy_with_all_scopes().authorize("documents.delete", {})

    assert decision.allowed is True
    assert decision.approval_required is True
    assert decision.reason == "approval_required"


def test_unknown_tool_is_denied() -> None:
    decision = policy_with_all_scopes().authorize("shell", {})

    assert decision.allowed is False
    assert decision.reason == "unknown_tool"


def test_malformed_arguments_fail_closed() -> None:
    policy = policy_with_all_scopes()

    for arguments in (None, [], "{}", {"n": float("nan")}, {"items": [float("inf")]}):
        decision = policy.authorize("documents.list", arguments)
        assert decision.allowed is False
        assert decision.reason == "invalid_arguments"


def test_decision_serializes() -> None:
    decision = policy_with_all_scopes().authorize("documents.delete", {})

    assert decision.to_dict() == {
        "allowed": True,
        "reason": "approval_required",
        "approval_required": True,
        "scope": "agent:write",
    }
