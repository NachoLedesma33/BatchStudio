from __future__ import annotations

from copy import deepcopy
from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import get_services
from app.services.container import Services

router = APIRouter(prefix="/api", tags=["capabilities"])

REDACTED = "redactado"


def _redact_cloud_details(data: dict[str, Any]) -> None:
    """Evita fingerprinting del servidor en despliegues multiusuario."""
    for key in data.get("platform", {}):
        data["platform"][key] = REDACTED
    data["pdf_engine"]["version"] = REDACTED
    for tool in data.get("tools", {}).values():
        tool.pop("path", None)
        if tool.get("version"):
            tool["version"] = REDACTED


@router.get("/capabilities")
def capabilities(
    refresh: bool = False,
    services: Services = Depends(get_services),
):
    data = deepcopy(services.capabilities.detect(force=refresh))
    if services.config.is_cloud:
        _redact_cloud_details(data)
    return data
