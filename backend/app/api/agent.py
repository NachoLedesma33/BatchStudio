from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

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
        "tools": [tool.to_dict() for tool in executor.registry.all()],
        "scopes": sorted(services.config.agent_scopes),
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
