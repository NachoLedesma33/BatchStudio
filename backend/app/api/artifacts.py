from __future__ import annotations

from typing import Any, Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from app.api.deps import get_services, get_session_id
from app.core.errors import ApiError
from app.services.container import Services

router = APIRouter(prefix="/api", tags=["artifacts"])


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


@router.get("/artifacts/download")
def download_artifact(
    job_id: str,
    uri: str,
    session_id: str = Depends(get_session_id),
    services: Services = Depends(get_services),
) -> RedirectResponse:
    """Entrega un artifact del job usando una URL firmada del storage."""
    if not services.config.is_cloud:
        raise ApiError(
            "NOT_AVAILABLE", "La descarga remota solo está disponible en modo cloud.", status_code=404
        )

    job = services.jobs.get_for_session(job_id, session_id)
    if job is None:
        raise ApiError("JOB_NOT_FOUND", "El trabajo no existe.", status_code=404)

    allowed = set(_strings(job.get("output")))
    allowed.update(_strings(job.get("items")))
    if uri not in allowed or not services.storage.is_ours(uri):
        raise ApiError("ARTIFACT_NOT_FOUND", "El artifact no pertenece al trabajo.", status_code=404)

    url = services.storage.url(uri)
    if not url:
        raise ApiError(
            "ARTIFACT_NOT_FOUND", "El storage no generó una URL de descarga.", status_code=404
        )
    return RedirectResponse(url=url, status_code=307)
