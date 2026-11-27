from __future__ import annotations

import pytest
from app.agent.guardrails import Guardrails
from app.agent.registry import AgentTool

TOOL = AgentTool("documents.list", "GET", "/api/documents", "L0", "agent:read", "Lista")
RUN = AgentTool("operation.run.merge", "POST", "/api/jobs", "L1", "agent:run", "Ejecuta")


def deny_reason(arguments: dict[str, object], tool: AgentTool = TOOL) -> str:
    result = Guardrails().check(tool, arguments)
    assert result.allowed is False
    assert result.arguments == {}
    return result.reason


def test_clean_arguments_pass_and_are_copied() -> None:
    original = {"name": "contrato.pdf", "pages": [1, 3], "nested": {"enabled": True}}
    result = Guardrails().check(RUN, original)

    assert result.allowed is True
    assert result.reason == "allowed"
    assert result.arguments == original
    assert result.arguments is not original
    result.arguments["name"] = "otro.pdf"
    assert original["name"] == "contrato.pdf"


@pytest.mark.parametrize(
    "endpoint",
    ["/api/system/pick-files", "/api/files/import", "/api/folders/import", "/api/rules", "/api/watched"],
)
def test_denied_endpoints_never_reach_execution(endpoint: str) -> None:
    tool = AgentTool("bad", "POST", endpoint, "L0", "agent:read", "Mala")
    result = Guardrails().check(tool, {})

    assert result.allowed is False
    assert result.reason == "denied_endpoint"


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("../secreto.pdf", "path_traversal"),
        ("C:\\Users\\secreto.pdf", "path_traversal"),
        ("/etc/passwd", "absolute_path"),
        ("https://example.com/x", "url_not_allowed"),
        ("a; rm -rf /", "unsafe_characters"),
        ("linea\n DROP TABLE", "unsafe_characters"),
    ],
)
def test_unsafe_string_values_are_rejected(value: str, reason: str) -> None:
    assert deny_reason({"value": value}) == reason


def test_payload_limits_fail_closed() -> None:
    assert deny_reason({"text": "x" * 5000}) == "argument_too_long"
    assert deny_reason({"items": list(range(1001))}) == "too_many_items"
    assert deny_reason({f"k{i}": "x" * 400 for i in range(200)}) == "payload_too_large"
    assert Guardrails(max_depth=1).check(TOOL, {"a": {"b": {"c": 1}}}).reason == "too_deep"


def test_invalid_keys_and_numbers_are_rejected() -> None:
    assert deny_reason({"bad key": 1}) == "invalid_key"
    assert deny_reason({"1bad": 1}) == "invalid_key"
    assert deny_reason({"score": float("nan")}) == "invalid_number"
    assert deny_reason({"score": float("inf")}) == "invalid_number"
    assert deny_reason({"value": object()}) == "unsupported_argument_type"


def test_missing_arguments_and_bad_method_are_rejected() -> None:
    rails = Guardrails()
    assert rails.check(TOOL, None).reason == "invalid_arguments"
    bad_method = AgentTool("bad", "TRACE", "/api/documents", "L0", "agent:read", "Mala")
    assert rails.check(bad_method, {}).reason == "denied_method"
    assert rails.check(TOOL, []).reason == "invalid_arguments"
