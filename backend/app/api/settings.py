from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_services, get_session_id
from app.services.container import Services

router = APIRouter(prefix="/api", tags=["settings"])


class SettingValue(BaseModel):
    value: Any


def _scope(services: Services, session_id: str) -> str:
    return session_id if services.config.is_cloud else ""


@router.get("/settings")
def get_settings(
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    # Devuelve todas las claves conocidas? El repo no lista; guardamos un índice.
    scope = _scope(services, session_id)
    keys = services.settings.get("__keys__", [], scope=scope)
    result = {}
    for key in keys:
        result[key] = services.settings.get(key, scope=scope)
    return {"settings": result}


@router.get("/settings/{key}")
def get_setting(
    key: str,
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    return {"key": key, "value": services.settings.get(key, scope=_scope(services, session_id))}


@router.put("/settings/{key}")
def put_setting(
    key: str,
    req: SettingValue,
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    scope = _scope(services, session_id)
    services.settings.set(key, req.value, scope=scope)
    keys = services.settings.get("__keys__", [], scope=scope)
    if key not in keys:
        keys = [*keys, key]
        services.settings.set("__keys__", keys, scope=scope)
    return {"key": key, "value": req.value}


@router.delete("/settings/{key}")
def delete_setting(
    key: str,
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    scope = _scope(services, session_id)
    ok = services.settings.delete(key, scope=scope)
    keys = [k for k in services.settings.get("__keys__", [], scope=scope) if k != key]
    services.settings.set("__keys__", keys, scope=scope)
    return {"key": key, "deleted": ok}
