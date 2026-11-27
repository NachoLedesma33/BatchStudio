from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from app.api.deps import get_services, get_session_id
from app.core.errors import ApiError
from app.db.repositories.sessions import DEFAULT_SESSION_ID
from app.models.document import PdfDocument, PdfStatus
from app.schemas.api import (
    CreateSessionRequest,
    LoadSessionRequest,
    UpdateSessionRequest,
)
from app.services.container import Services

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _owner_id(request: Request) -> str:
    owner_id = getattr(request.state, "owner_id", None)
    if not owner_id:
        raise ApiError("TOKEN_REQUIRED", "Falta un token de usuario.", status_code=401)
    return owner_id


def _visible_session(session_id: str, request: Request, services: Services) -> dict[str, Any]:
    if services.config.is_cloud:
        session = services.sessions.get_for_owner(session_id, _owner_id(request))
    else:
        session = services.sessions.get(session_id)
    if session is None:
        raise ApiError("SESSION_NOT_FOUND", "La sesión no existe.", status_code=404)
    return session


def _settings_scope(session_id: str, services: Services) -> str:
    return session_id if services.config.is_cloud else ""


@router.get("")
def list_sessions(request: Request, services: Services = Depends(get_services)):
    sessions = services.sessions.list()
    if services.config.is_cloud:
        owner_id = _owner_id(request)
        sessions = [item for item in sessions if item.get("owner_id") == owner_id]
    return {"sessions": sessions}


@router.post("")
def create_session(
    req: CreateSessionRequest,
    request: Request,
    services: Services = Depends(get_services),
):
    owner_id = _owner_id(request) if services.config.is_cloud else "local"
    session = services.sessions.create(req.name or "Sesión sin nombre", owner_id=owner_id)
    return session


@router.post("/save")
def save_session_export(
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    path = services.config.session_dir / f"session_{uuid.uuid4().hex[:8]}.json"
    data = {
        "version": 1,
        "session_id": session_id,
        "documents": [doc.to_dict() for doc in services.documents.list(session_id)],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"path": str(path)}


@router.post("/load")
def load_session_export(
    req: LoadSessionRequest,
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    path = Path(req.path).expanduser()
    if not path.is_file():
        raise ApiError("SESSION_FILE_NOT_FOUND", "El archivo de sesión no existe.", status_code=404)
    if len(str(path)) > services.config.max_path_length:
        raise ApiError("PATH_TOO_LONG", "La ruta del archivo de sesión es demasiado larga.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ApiError(
            "SESSION_FILE_INVALID", "El archivo de sesión no es válido.", context={"detail": str(exc)}
        ) from exc

    documents = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(documents, list):
        raise ApiError("SESSION_FILE_INVALID", "El archivo no contiene una lista de documentos.")

    services.documents.clear(session_id)
    for raw in documents:
        if not isinstance(raw, dict):
            continue
        fields = {k: v for k, v in raw.items() if k in PdfDocument.__dataclass_fields__}
        doc = PdfDocument(**fields)
        try:
            doc.status = PdfStatus(raw.get("status", "pending"))
        except ValueError:
            doc.status = PdfStatus.PENDING
        services.documents.upsert(session_id, doc)
    services.sessions.touch(session_id)
    return {"documents": [doc.to_dict() for doc in services.documents.list(session_id)]}


@router.post("/autosave")
def autosave_session(
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    path = services.config.session_dir / "autosave.json"
    data = {
        "version": 1,
        "session_id": session_id,
        "documents": [doc.to_dict() for doc in services.documents.list(session_id)],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    services.settings.set("last_session_path", str(path), scope=_settings_scope(session_id, services))
    return {"path": str(path)}


@router.post("/autorestore")
def autorestore_session(
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
):
    path_raw = services.settings.get("last_session_path", scope=_settings_scope(session_id, services))
    if not path_raw:
        return {"restored": False, "documents": []}
    path = Path(str(path_raw)).expanduser()
    if not path.is_file():
        return {"restored": False, "documents": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"restored": False, "documents": []}
    documents = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(documents, list):
        return {"restored": False, "documents": []}
    services.documents.clear(session_id)
    for raw in documents:
        if not isinstance(raw, dict):
            continue
        fields = {k: v for k, v in raw.items() if k in PdfDocument.__dataclass_fields__}
        doc = PdfDocument(**fields)
        try:
            doc.status = PdfStatus(raw.get("status", "pending"))
        except ValueError:
            doc.status = PdfStatus.PENDING
        services.documents.upsert(session_id, doc)
    services.sessions.touch(session_id)
    return {"restored": True, "documents": [doc.to_dict() for doc in services.documents.list(session_id)]}
@router.get("/{session_id}")
def get_session(
    session_id: str,
    request: Request,
    services: Services = Depends(get_services),
):
    session = _visible_session(session_id, request, services)
    session["documents"] = [doc.to_dict() for doc in services.documents.list(session_id)]
    return session


@router.patch("/{session_id}")
def update_session(
    session_id: str,
    req: UpdateSessionRequest,
    request: Request,
    services: Services = Depends(get_services),
):
    _visible_session(session_id, request, services)
    if req.name is not None:
        services.sessions.rename(session_id, req.name)
    if req.state is not None:
        services.sessions.update_state(session_id, req.state)
    return services.sessions.get(session_id)


@router.put("/{session_id}/state")
def update_session_state(
    session_id: str,
    req: dict[str, Any] | None = Body(default=None),
    request: Request = None,  # type: ignore[assignment]
    services: Services = Depends(get_services),
):
    _visible_session(session_id, request, services)  # type: ignore[arg-type]
    state = req.get("state", req) if isinstance(req, dict) else {}
    if not isinstance(state, dict):
        raise ApiError("INVALID_STATE", "El estado de la sesión debe ser un objeto.", status_code=400)
    services.sessions.update_state(session_id, state)
    return services.sessions.get(session_id)


@router.delete("/{session_id}")
def delete_session(
    session_id: str,
    request: Request,
    services: Services = Depends(get_services),
):
    _visible_session(session_id, request, services)
    if session_id == DEFAULT_SESSION_ID:
        raise ApiError(
            "DEFAULT_SESSION",
            "La sesión local no se puede eliminar.",
            status_code=400,
        )
    if not services.sessions.delete(session_id):
        raise ApiError("SESSION_NOT_FOUND", "La sesión no existe.", status_code=404)
    return {"ok": True}
