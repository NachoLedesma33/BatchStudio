from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_services
from app.core.errors import ApiError
from app.db.repositories.api_tokens import hash_token, new_token
from app.services.container import Services

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/claim")
def claim_token(services: Services = Depends(get_services)) -> dict:
    """Crea un par sesión/token anónimo. Solo existe en modo cloud."""
    if not services.config.is_cloud:
        raise ApiError("NOT_AVAILABLE", "El claim de tokens solo está disponible en modo cloud.", status_code=404)

    token = new_token()
    owner_id = hash_token(token)
    session = services.sessions.create(name="Sesión cloud", owner_id=owner_id)
    services.api_tokens.create(session["id"], token)
    return {"token": token, "session_id": session["id"], "mode": "cloud"}
