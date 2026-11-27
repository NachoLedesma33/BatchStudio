from __future__ import annotations

import pytest
from app.agent.registry import AgentToolRegistry


def test_allowlist_is_explicit() -> None:
    registry = AgentToolRegistry(["merge"])

    assert registry.get("documents.list") is not None
    assert registry.get("operation.preview.merge") is not None
    assert registry.get("operation.run.merge") is not None
    assert registry.get("jobs.create") is None


def test_operation_tools_follow_registry_kinds() -> None:
    registry = AgentToolRegistry(["merge", "auto-rotate"])

    assert "operation.preview.auto-rotate" in registry.names()
    assert "operation.run.auto-rotate" in registry.names()
    assert "operation.preview.unknown" not in registry.names()


def test_denied_tools_are_absent() -> None:
    registry = AgentToolRegistry(["merge"])

    for name in (
        "shell",
        "http_request",
        "system.reveal",
        "files.import",
        "folders.import",
        "auth.claim",
        "rules.write",
        "settings.install",
    ):
        assert registry.get(name) is None


def test_invalid_operation_kinds_are_skipped() -> None:
    registry = AgentToolRegistry(["merge", "../evil", "bad kind", ""])

    names = registry.names()
    assert not any(name.endswith("../evil") for name in names)
    assert not any(name.endswith("bad kind") for name in names)
    assert not any(name.endswith(".") for name in names)


def test_levels_and_scopes_are_stable() -> None:
    registry = AgentToolRegistry(["merge"])

    preview = registry.require("operation.preview.merge")
    run = registry.require("operation.run.merge")
    delete = registry.require("documents.delete")

    assert (preview.level, preview.scope) == ("L0", "agent:plan")
    assert (run.level, run.scope) == ("L1", "agent:run")
    assert (delete.level, delete.scope) == ("L2", "agent:write")
    assert "method" in preview.to_dict()


def test_require_raises_for_unknown_tool() -> None:
    registry = AgentToolRegistry([])

    with pytest.raises(KeyError):
        registry.require("shell")
