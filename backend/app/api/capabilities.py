from __future__ import annotations

from copy import deepcopy

from fastapi import APIRouter, Depends

from app.api.deps import get_services
from app.services.container import Services

router = APIRouter(prefix="/api", tags=["capabilities"])


@router.get("/capabilities")
def capabilities(
    refresh: bool = False,
    services: Services = Depends(get_services),
):
    data = deepcopy(services.capabilities.detect(force=refresh))
    if services.config.is_cloud:
        # No filtrar rutas absolutas del servidor.
        for tool in data.get("tools", {}).values():
            tool.pop("path", None)
    return data
