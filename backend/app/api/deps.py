from __future__ import annotations

from fastapi import Header, Query, Request

from app.core.errors import ApiError
from app.db.repositories.sessions import DEFAULT_SESSION_ID
from app.services.container import Services


def get_services(request: Request) -> Services:
    return request.app.state.services


def get_session_id(
    request: Request,
    session_id: str | None = Query(default=None),
    x_session_id: str | None = Header(default=None),
) -> str:
    services: Services = request.app.state.services
    candidate = session_id or x_session_id or DEFAULT_SESSION_ID

    if services.config.is_cloud:
        owner_id = getattr(request.state, "owner_id", None)
        if not owner_id:
            raise ApiError("TOKEN_REQUIRED", "Falta un token de usuario.", status_code=401)
        token_session = getattr(request.state, "session_id", None)
        explicit = session_id or x_session_id
        if explicit:
            session = services.sessions.get_for_owner(explicit, owner_id)
            if session is None:
                raise ApiError("SESSION_NOT_FOUND", "La sesión no existe.", status_code=404)
            return explicit
        if token_session and services.sessions.get_for_owner(token_session, owner_id):
            return token_session
        session = services.sessions.first_for_owner(owner_id)
        if session is None:
            raise ApiError("SESSION_NOT_FOUND", "La sesión no existe.", status_code=404)
        return session["id"]

    if services.sessions.get(candidate) is None:
        raise ApiError("SESSION_NOT_FOUND", "La sesión no existe.", status_code=404)
    return candidate
