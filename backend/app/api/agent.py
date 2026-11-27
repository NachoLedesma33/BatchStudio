from __future__ import annotations

import json
import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.agent.audit import AgentAuditLog
from app.agent.executor import AgentExecutor
from app.agent.guardrails import Guardrails
from app.agent.policy import AgentPolicy
from app.agent.registry import AgentToolRegistry
from app.api.deps import get_services, get_session_id
from app.services.container import Services

router = APIRouter(prefix="/api/agent", tags=["agent"])


class ExecuteRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_token: str | None = Field(default=None, max_length=256)


class AskRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2_000)


_LLM_SAFE_TOOLS = frozenset(
    {
        "capabilities.get",
        "documents.blank_pages",
        "documents.get",
        "documents.list",
        "documents.pages",
        "documents.search",
        "history.list",
        "jobs.get",
        "jobs.list",
        "jobs.report",
        "operations.list",
        "search.query",
        "search.status",
        "sessions.list",
        "settings.get",
    }
)


@dataclass(frozen=True)
class _LlmSettings:
    enabled: bool
    mode: str
    model: str
    url: str
    timeout: float

    def to_dict(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "mode": self.mode, "model": self.model if self.enabled else None}


@dataclass(frozen=True)
class _CallContext:
    app: Any
    base_url: str
    headers: dict[str, str]


_CALL_CONTEXT: ContextVar[_CallContext | None] = ContextVar("agent_call_context", default=None)


def _dispatch(method: str, endpoint: str, arguments: dict[str, Any]) -> Any:
    """Reutiliza la API interna con el token de la petición original.

    El agente nunca recibe un cliente HTTP arbitrario: solo puede invocar
    herramientas declaradas y la misma autorización de la sesión.
    """
    context = _CALL_CONTEXT.get()
    if context is None:
        raise RuntimeError("contexto de agente ausente")

    client = TestClient(context.app, base_url=context.base_url, raise_server_exceptions=False)
    try:
        response = client.request(method, endpoint, json=arguments, headers=context.headers)
    finally:
        client.close()
    if response.status_code >= 400:
        raise RuntimeError("la operación solicitada fue rechazada")
    return response.json()


def _llm_settings(services: Services) -> _LlmSettings:
    flag = os.environ.get("PDFBS_LLM_ENABLED", "0").strip().lower()
    enabled = flag in {"1", "true", "yes", "on"} and not services.config.is_cloud
    model = os.environ.get("PDFBS_OLLAMA_MODEL", "qwen3:4b").strip() or "qwen3:4b"
    url = os.environ.get("PDFBS_OLLAMA_URL", "http://127.0.0.1:11434").strip().rstrip("/")
    try:
        timeout = float(os.environ.get("PDFBS_OLLAMA_TIMEOUT", "180"))
    except ValueError:
        timeout = 180.0
    return _LlmSettings(
        enabled=enabled,
        mode="ollama-local" if enabled else "off",
        model=model,
        url=url or "http://127.0.0.1:11434",
        timeout=timeout if timeout > 0 else 180.0,
    )


def _llm_tool_name(name: str) -> str:
    return "bs__" + name.replace(".", "__")


def _tool_name_from_llm(name: str) -> str:
    return name[4:].replace("__", ".") if name.startswith("bs__") else name


def _require_enabled(request: Request) -> Services:
    services: Services = get_services(request)
    if not services.config.agent_enabled:
        raise HTTPException(status_code=404, detail="El asistente está deshabilitado.")
    return services


def _runtime(request: Request, services: Services) -> AgentExecutor:
    existing = getattr(request.app.state, "agent_executor", None)
    if existing is not None:
        return existing

    config = services.config
    registry = AgentToolRegistry(services.registry.kinds())
    executor = AgentExecutor(
        registry=registry,
        policy=AgentPolicy(registry, config.agent_scopes),
        guardrails=Guardrails(max_bytes=config.agent_max_payload_kb * 1024),
        audit=AgentAuditLog(),
        dispatch=_dispatch,
        max_calls_per_session=config.agent_max_calls,
        approval_ttl_seconds=config.agent_approval_ttl,
    )
    request.app.state.agent_executor = executor
    return executor


def _headers(request: Request) -> dict[str, str]:
    forwarded: dict[str, str] = {"accept": "application/json", "content-type": "application/json"}
    for name in ("x-pdfbs-token", "authorization", "x-session-id"):
        value = request.headers.get(name)
        if value:
            forwarded[name] = value
    return forwarded


@router.get("/tools")
def tools(request: Request) -> dict[str, Any]:
    services = _require_enabled(request)
    executor = _runtime(request, services)
    return {
        "llm": _llm_settings(services).to_dict(),
        "tools": [tool.to_dict() for tool in executor.registry.all()],
        "scopes": sorted(services.config.agent_scopes),
    }


@router.post("/ask")
async def ask(
    body: AskRequest,
    request: Request,
) -> dict[str, Any]:
    services = _require_enabled(request)
    settings = _llm_settings(services)
    if not settings.enabled:
        raise HTTPException(status_code=404, detail="El modelo local está deshabilitado.")

    executor = _runtime(request, services)
    tools = [
        {
            "type": "function",
            "function": {
                "name": _llm_tool_name(tool.name),
                "description": tool.description,
                "parameters": {"type": "object", "properties": {}, "additionalProperties": True},
            },
        }
        for tool in executor.registry.all()
        if tool.name in _LLM_SAFE_TOOLS or tool.name.startswith("operation.preview.")
    ]
    payload = {
        "model": settings.model,
        "stream": False,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Respondé siempre en español, de forma breve y concreta. "
                    "Si la solicitud requiere una acción, usá una sola tool call de la lista. "
                    "Nunca inventes herramientas ni ejecutes acciones vos mismo."
                ),
            },
            {"role": "user", "content": body.prompt},
        ],
        "tools": tools,
        "think": False,
        "options": {"temperature": 0.1},
    }

    def call_model() -> dict[str, Any]:
        with httpx.Client(timeout=settings.timeout) as client:
            response = client.post(f"{settings.url}/api/chat", json=payload)
            response.raise_for_status()
            return response.json()

    try:
        data = await run_in_threadpool(call_model)
    except (httpx.HTTPError, ValueError):
        raise HTTPException(status_code=503, detail="El modelo local no está disponible.") from None

    message = data.get("message") if isinstance(data, dict) else {}
    message = message if isinstance(message, dict) else {}
    text = str(message.get("content") or "").strip()
    text = text.split("</think>")[-1].strip()
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list) or not calls:
        return {
            "status": "ok",
            "text": text or "No encontré una acción para esa solicitud.",
            "tool": None,
            "arguments": {},
            "approval_required": False,
        }

    call = calls[0]
    function = call.get("function") if isinstance(call, dict) else None
    function = function if isinstance(function, dict) else {}
    name = _tool_name_from_llm(str(function.get("name") or ""))
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            arguments = None
    if not isinstance(arguments, dict):
        return {
            "status": "ok",
            "text": "La acción propuesta no es válida. Probá con otra solicitud.",
            "tool": None,
            "arguments": {},
            "approval_required": False,
        }

    decision = executor.policy.authorize(name, arguments)
    tool = executor.registry.get(name)
    guarded = executor.guardrails.check(tool, arguments) if tool is not None else None
    if not decision.allowed or guarded is None or not guarded.allowed:
        return {
            "status": "ok",
            "text": "La acción propuesta no está permitida. Elegí una opción del asistente guiado.",
            "tool": None,
            "arguments": {},
            "approval_required": False,
        }

    return {
        "status": "ok",
        "text": "Propuse una acción. Revisala antes de ejecutarla.",
        "tool": name,
        "arguments": guarded.arguments,
        "approval_required": decision.approval_required,
    }


@router.post("/execute")
async def execute(
    body: ExecuteRequest,
    request: Request,
    session_id: str = Depends(get_session_id),
) -> dict[str, Any]:
    services = _require_enabled(request)
    executor = _runtime(request, services)
    token = _CALL_CONTEXT.set(
        _CallContext(request.app, str(request.base_url), _headers(request))
    )
    try:
        result = await run_in_threadpool(
            executor.execute,
            session_id,
            body.tool,
            body.arguments,
            body.approval_token,
        )
    finally:
        _CALL_CONTEXT.reset(token)
    return result.to_dict()


@router.get("/audit")
def audit(
    request: Request,
    session_id: str = Depends(get_session_id),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    services = _require_enabled(request)
    executor = _runtime(request, services)
    return {"events": executor.audit.to_dicts(session_id, limit)}


@router.post("/cancel")
def cancel(
    request: Request,
    session_id: str = Depends(get_session_id),
) -> dict[str, Any]:
    services = _require_enabled(request)
    executor = _runtime(request, services)
    return {"cancelled": executor.cancel_pending(session_id)}
