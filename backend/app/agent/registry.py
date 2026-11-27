from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class AgentTool:
    name: str
    method: str
    endpoint: str
    level: str
    scope: str
    description: str

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "method": self.method,
            "endpoint": self.endpoint,
            "level": self.level,
            "scope": self.scope,
            "description": self.description,
        }


STATIC_TOOLS: tuple[AgentTool, ...] = (
    AgentTool(
        "capabilities.get",
        "GET",
        "/api/capabilities",
        "L0",
        "agent:read",
        "Herramientas detectadas por el backend.",
    ),
    AgentTool(
        "operations.list",
        "GET",
        "/api/operations/kinds",
        "L0",
        "agent:read",
        "Operaciones disponibles.",
    ),
    AgentTool(
        "documents.list",
        "GET",
        "/api/documents",
        "L0",
        "agent:read",
        "Documentos del lote de la sesión.",
    ),
    AgentTool(
        "documents.get",
        "GET",
        "/api/documents/{document_id}",
        "L0",
        "agent:read",
        "Detalle de un documento.",
    ),
    AgentTool(
        "documents.pages",
        "GET",
        "/api/documents/{document_id}/pages",
        "L0",
        "agent:read",
        "Páginas de un documento.",
    ),
    AgentTool(
        "documents.blank_pages",
        "GET",
        "/api/documents/{document_id}/blank-pages",
        "L0",
        "agent:read",
        "Páginas en blanco detectadas.",
    ),
    AgentTool(
        "documents.preview",
        "GET",
        "/api/documents/{document_id}/preview/{page}",
        "L0",
        "agent:read",
        "Vista previa de una página.",
    ),
    AgentTool(
        "documents.search",
        "GET",
        "/api/documents/{document_id}/search",
        "L0",
        "agent:read",
        "Texto indexado de un documento.",
    ),
    AgentTool(
        "search.query",
        "POST",
        "/api/search",
        "L0",
        "agent:read",
        "Búsqueda en el lote.",
    ),
    AgentTool(
        "search.status",
        "GET",
        "/api/search/status",
        "L0",
        "agent:read",
        "Estado del índice de búsqueda.",
    ),
    AgentTool(
        "jobs.list",
        "GET",
        "/api/jobs",
        "L0",
        "agent:read",
        "Trabajos de la sesión.",
    ),
    AgentTool(
        "jobs.get",
        "GET",
        "/api/jobs/{job_id}",
        "L0",
        "agent:read",
        "Estado de un trabajo.",
    ),
    AgentTool(
        "jobs.report",
        "GET",
        "/api/jobs/{job_id}/report",
        "L0",
        "agent:read",
        "Informe de un trabajo.",
    ),
    AgentTool(
        "history.list",
        "GET",
        "/api/history",
        "L0",
        "agent:read",
        "Historial de la sesión.",
    ),
    AgentTool(
        "sessions.list",
        "GET",
        "/api/sessions",
        "L0",
        "agent:read",
        "Sesiones guardadas.",
    ),
    AgentTool(
        "settings.get",
        "GET",
        "/api/settings",
        "L0",
        "agent:read",
        "Ajustes no sensibles.",
    ),
    AgentTool(
        "artifacts.download",
        "GET",
        "/api/artifacts/download",
        "L0",
        "agent:read",
        "Descarga firmada de un artefacto propio.",
    ),
    AgentTool(
        "rename.preview",
        "POST",
        "/api/rename/preview",
        "L0",
        "agent:plan",
        "Vista previa de renombrado.",
    ),
    AgentTool(
        "documents.upload",
        "POST",
        "/api/files/upload",
        "L1",
        "agent:write",
        "Sube un archivo al lote.",
    ),
    AgentTool(
        "documents.reorder",
        "PATCH",
        "/api/documents/order",
        "L1",
        "agent:write",
        "Reordena documentos del lote.",
    ),
    AgentTool(
        "documents.patch",
        "PATCH",
        "/api/documents/{doc_id}",
        "L1",
        "agent:write",
        "Actualiza metadatos de un documento.",
    ),
    AgentTool(
        "search.index",
        "POST",
        "/api/search/index",
        "L1",
        "agent:write",
        "Indexa el lote para búsqueda.",
    ),
    AgentTool(
        "jobs.cancel",
        "POST",
        "/api/jobs/{job_id}/cancel",
        "L1",
        "agent:run",
        "Cancela un trabajo propio.",
    ),
    AgentTool(
        "sessions.save",
        "POST",
        "/api/sessions/save",
        "L1",
        "agent:write",
        "Guarda el estado de la sesión.",
    ),
    AgentTool(
        "sessions.autosave",
        "POST",
        "/api/sessions/autosave",
        "L1",
        "agent:write",
        "Guarda el estado automático de la sesión.",
    ),
    AgentTool(
        "documents.delete",
        "DELETE",
        "/api/documents",
        "L2",
        "agent:write",
        "Elimina documentos del lote.",
    ),
    AgentTool(
        "documents.delete_one",
        "DELETE",
        "/api/documents/{doc_id}",
        "L2",
        "agent:write",
        "Elimina un documento del lote.",
    ),
    AgentTool(
        "rename.apply",
        "POST",
        "/api/rename/apply",
        "L2",
        "agent:write",
        "Aplica renombrado a archivos.",
    ),
    AgentTool(
        "sessions.load",
        "POST",
        "/api/sessions/load",
        "L2",
        "agent:write",
        "Restaura una sesión guardada.",
    ),
    AgentTool(
        "sessions.autorestore",
        "POST",
        "/api/sessions/autorestore",
        "L2",
        "agent:write",
        "Restaura la sesión automática.",
    ),
    AgentTool(
        "jobs.retry",
        "POST",
        "/api/jobs/{job_id}/retry",
        "L2",
        "agent:run",
        "Repite un trabajo propio.",
    ),
    AgentTool(
        "settings.put",
        "PUT",
        "/api/settings/{key}",
        "L2",
        "agent:write",
        "Modifica un ajuste.",
    ),
    AgentTool(
        "settings.delete",
        "DELETE",
        "/api/settings/{key}",
        "L2",
        "agent:write",
        "Elimina un ajuste.",
    ),
    AgentTool(
        "sessions.delete",
        "DELETE",
        "/api/sessions/{session_id}",
        "L2",
        "agent:write",
        "Elimina una sesión guardada.",
    ),
    AgentTool(
        "search.index.delete",
        "DELETE",
        "/api/search/index",
        "L2",
        "agent:write",
        "Elimina el índice de búsqueda.",
    ),
)

_KIND_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-_")


def _valid_kind(kind: str) -> bool:
    return bool(kind) and all(char in _KIND_CHARS for char in kind)


class AgentToolRegistry:
    def __init__(self, operation_kinds: Iterable[str] = ()) -> None:
        tools = list(STATIC_TOOLS)
        for kind in operation_kinds:
            if not _valid_kind(kind):
                continue
            tools.append(
                AgentTool(
                    f"operation.preview.{kind}",
                    "POST",
                    "/api/operations/preview",
                    "L0",
                    "agent:plan",
                    f"Planea «{kind}» sin ejecutar.",
                )
            )
            tools.append(
                AgentTool(
                    f"operation.run.{kind}",
                    "POST",
                    "/api/jobs",
                    "L1",
                    "agent:run",
                    f"Ejecuta «{kind}» como job.",
                )
            )
        self._tools = {tool.name: tool for tool in tools}

    def names(self) -> list[str]:
        return sorted(self._tools)

    def all(self) -> list[AgentTool]:
        return [self._tools[name] for name in self.names()]

    def get(self, name: str) -> AgentTool | None:
        return self._tools.get(name)

    def require(self, name: str) -> AgentTool:
        tool = self.get(name)
        if tool is None:
            raise KeyError(f"Herramienta de agente desconocida: {name}")
        return tool

    def for_level(self, level: str) -> list[AgentTool]:
        return [tool for tool in self.all() if tool.level == level]
