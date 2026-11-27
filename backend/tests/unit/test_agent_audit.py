from __future__ import annotations

import json

import pytest
from app.agent.audit import AgentAuditLog
from app.agent.policy import Decision

ALLOWED = Decision(True, "allowed", False, "agent:run")
DENIED = Decision(False, "missing_scope", False, "agent:run")
APPROVAL = Decision(True, "approval_required", True, "agent:write")


def fixed_log() -> AgentAuditLog:
    return AgentAuditLog(clock=lambda: "2026-11-27T00:00:00+00:00")


def test_events_are_append_only_with_monotonic_sequence() -> None:
    log = fixed_log()
    first = log.record("s1", "documents.list", ALLOWED, {}, "ok")
    second = log.record("s1", "documents.delete", APPROVAL, {}, "pending")

    assert (first.seq, second.seq) == (1, 2)
    assert first.at == "2026-11-27T00:00:00+00:00"
    assert log.events() == (first, second)
    assert log.count() == 2
    assert not hasattr(log, "clear")
    assert not hasattr(log, "delete")
    assert not hasattr(log, "update")


def test_denials_are_audited() -> None:
    log = fixed_log()
    log.record("s1", "operation.run.merge", DENIED, {"kind": "merge"}, "denied")

    event = log.events()[0]
    assert event.allowed is False
    assert event.reason == "missing_scope"
    assert event.outcome == "denied"
    assert event.scope == "agent:run"


def test_sensitive_arguments_are_redacted_even_when_nested() -> None:
    log = fixed_log()
    log.record(
        "s1",
        "documents.upload",
        ALLOWED,
        {
            "name": "contrato.pdf",
            "token": "super-secreto",
            "nested": [{"api_key": "abc", "pages": "1-3"}],
        },
        "ok",
    )

    arguments = json.loads(log.events()[0].arguments_json)
    assert arguments["name"] == "contrato.pdf"
    assert arguments["token"] == "[REDACTED]"
    assert arguments["nested"][0]["api_key"] == "[REDACTED]"
    assert arguments["nested"][0]["pages"] == "1-3"
    assert "super-secreto" not in log.events()[0].arguments_json
    assert "abc" not in log.events()[0].arguments_json


def test_arguments_are_bounded_and_json_safe() -> None:
    log = fixed_log()
    log.record(
        "s1",
        "search.query",
        ALLOWED,
        {"text": "x" * 900, "score": float("nan"), "items": list(range(200))},
        "error",
        "y" * 900,
    )

    event = log.events()[0]
    arguments = json.loads(event.arguments_json)
    assert arguments["text"].endswith("[TRUNCATED]")
    assert len(arguments["text"]) == 512 + len("[TRUNCATED]")
    assert arguments["score"] == "[INVALID_NUMBER]"
    assert arguments["items"][-1] == "[TRUNCATED]"
    assert len(arguments["items"]) == 101
    assert len(event.error) == 512 + len("[TRUNCATED]")


def test_filter_by_session_and_limit() -> None:
    log = fixed_log()
    log.record("s1", "a", ALLOWED)
    log.record("s2", "b", ALLOWED)
    log.record("s1", "c", ALLOWED)

    assert [event.tool for event in log.events("s1")] == ["a", "c"]
    assert [event.tool for event in log.events(limit=2)] == ["b", "c"]
    assert [event.tool for event in log.events("s1", limit=1)] == ["c"]
    assert log.count("s2") == 1
    assert log.events(limit=0) == ()
    assert log.to_dicts("s1")[0]["arguments"] == "{}"


def test_invalid_inputs_fail_closed() -> None:
    log = fixed_log()

    with pytest.raises(ValueError):
        log.record("", "a", ALLOWED)
    with pytest.raises(ValueError):
        log.record("s1", "", ALLOWED)
    with pytest.raises(ValueError):
        log.record("s1", "a", ALLOWED, outcome="maybe")
    with pytest.raises(ValueError):
        log.events(limit=-1)

    assert log.events() == ()
