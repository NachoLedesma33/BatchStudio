from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse, Response

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
RATE_WINDOW_SECONDS = 60.0
_RATE_HITS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_RATE_LOCK = threading.Lock()


def new_token() -> str:
    """Token por ejecución. Se entrega a la UI por el fragmento de la URL."""
    return secrets.token_urlsafe(32)


def _http_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": {"code": code, "message": message, "hint": None, "context": {}}},
    )


def _is_loopback_origin(origin: str) -> bool:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"}:
        return False
    return (parts.hostname or "").lower() in LOOPBACK_HOSTS


def _is_loopback_host(host_header: str) -> bool:
    if not host_header:
        return False
    host = host_header.strip()
    if host.startswith("["):
        # IPv6 literal: [::1]:8765
        host = host[1:].split("]", 1)[0]
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host.lower() in LOOPBACK_HOSTS


def _request_token(request: Request) -> str | None:
    token = request.headers.get("x-pdfbs-token")
    if token:
        return token.strip()
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("token")


def _is_allowed_origin(origin: str, allowed: tuple[str, ...]) -> bool:
    try:
        value = urlsplit(origin)
    except ValueError:
        return False
    if value.scheme not in {"http", "https"}:
        return False
    candidate = (value.hostname or "").lower()
    for item in allowed:
        expected = item.lower().rstrip("/")
        if "://" in expected:
            parts = urlsplit(expected)
            if parts.hostname and candidate == parts.hostname.lower() and parts.scheme == value.scheme:
                return True
            continue
        if candidate == expected or candidate.endswith("." + expected.lstrip(".")):
            return True
    return False


def _is_allowed_host(host_header: str, allowed: tuple[str, ...]) -> bool:
    host = host_header.strip().lower()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    for item in allowed:
        expected = item.lower().strip()
        if host == expected or host.endswith("." + expected.lstrip(".")):
            return True
    return False


def _rate_limited(key: tuple[str, str], limit: int) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        hits = _RATE_HITS[key]
        while hits and hits[0] <= now - RATE_WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= max(1, limit):
            return True
        hits.append(now)
        return False


def _harden(response: Response) -> Response:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def install_security_middleware(
    app,
    *,
    token: str,
    require_token: bool,
    strict_host: bool,
    mode: str = "local",
    token_repo=None,
    config=None,
) -> None:
    """Protege `/api` con token local o con token por usuario en cloud.

    - local: token único por proceso, loopback en Origin/Host.
    - cloud: token opaco por usuario, orígenes/hosts configurables,
      rate limit en rutas públicas y headers de seguridad.
    """

    is_cloud = mode == "cloud"
    limit = int(getattr(config, "rate_limit_per_min", 60) or 60)
    max_upload = int(getattr(config, "max_upload_mb", 25) or 25)

    @app.middleware("http")
    async def _security(request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)

        origin = request.headers.get("origin")
        if origin:
            if is_cloud:
                allowed = tuple(getattr(config, "cors_origins", ()) or ())
                if allowed and not _is_allowed_origin(origin, allowed):
                    return _harden(
                        _http_error(403, "ORIGIN_NOT_ALLOWED", "El origen de la petición no está permitido.")
                    )
            elif not _is_loopback_origin(origin):
                return _harden(
                    _http_error(403, "ORIGIN_NOT_ALLOWED", "El origen de la petición no está permitido.")
                )

        host = request.headers.get("host", "")
        if is_cloud:
            allowed_hosts = tuple(getattr(config, "allowed_hosts", ()) or ())
            if allowed_hosts and not _is_allowed_host(host, allowed_hosts):
                return _harden(
                    _http_error(403, "HOST_NOT_ALLOWED", "El host de la petición no está permitido.")
                )
        elif strict_host and not _is_loopback_host(host):
            return _harden(
                _http_error(403, "HOST_NOT_ALLOWED", "El host de la petición no está permitido.")
            )

        path = request.url.path
        if path.startswith("/api"):
            if path in {"/api/health", "/api/auth/claim"}:
                if is_cloud and path == "/api/auth/claim":
                    client = request.client.host if request.client else "unknown"
                    if _rate_limited((client, path), limit):
                        return _harden(
                            _http_error(429, "RATE_LIMITED", "Demasiadas solicitudes. Intentá de nuevo en un minuto.")
                        )
                response = await call_next(request)
                return _harden(response) if is_cloud else response

            if is_cloud:
                if path == "/api/files/upload":
                    client = request.client.host if request.client else "unknown"
                    if _rate_limited((client, path), limit):
                        return _harden(
                            _http_error(429, "RATE_LIMITED", "Demasiadas subidas. Intentá de nuevo en un minuto.")
                        )
                    raw_length = request.headers.get("content-length")
                    if raw_length:
                        try:
                            if int(raw_length) > max_upload * 1024 * 1024:
                                return _harden(
                                    _http_error(413, "UPLOAD_TOO_LARGE", "El archivo supera el tamaño máximo permitido.")
                                )
                        except ValueError:
                            pass
                if token_repo is None:
                    return _harden(
                        _http_error(401, "TOKEN_REQUIRED", "El modo cloud requiere un token de usuario.")
                    )
                resolved = token_repo.resolve(_request_token(request))
                if resolved is None:
                    return _harden(_http_error(401, "TOKEN_REQUIRED", "Falta un token válido."))
                request.state.owner_id, request.state.session_id = resolved
            elif require_token:
                supplied = _request_token(request)
                if not supplied or not hmac.compare_digest(supplied, token):
                    return _harden(
                        _http_error(
                            401,
                            "TOKEN_REQUIRED",
                            "Falta el token local o no es válido. Abrí la aplicación desde el acceso directo.",
                        )
                    )

        response = await call_next(request)
        return _harden(response) if is_cloud else response
