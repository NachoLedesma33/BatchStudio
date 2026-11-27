from __future__ import annotations

import copy
import logging
import threading
from pathlib import Path
from typing import Any

from app.core.config import AppConfig
from app.core.errors import ApiError
from app.db.repositories.history import HistoryRepository
from app.db.repositories.jobs import JobRepository
from app.operations.base import JobContext, OperationPlan
from app.operations.registry import OperationRegistry
from app.services.cloud_artifacts import CloudArtifacts
from app.services.event_bus import EventBus
from app.storage.base import StorageBackend

logger = logging.getLogger(__name__)

FINAL_ITEM_STATUSES = {"completed", "failed", "cancelled", "skipped"}


class JobWorker:
    """Cola persistente con un único worker.

    El estado vive en SQLite; el thread solo ejecuta. Al iniciar, los jobs que
    quedaron `running` pasan a `interrupted` y los `queued` se retoman solos.
    En cloud, los insumos `s3://` se materializan en temporales y las salidas
    se publican de vuelta a storage; la DB nunca guarda rutas del servidor.
    """

    def __init__(
        self,
        *,
        jobs: JobRepository,
        history: HistoryRepository,
        registry: OperationRegistry,
        tmp_root: Path,
        bus: EventBus | None = None,
        poll_interval: float = 0.15,
        storage: StorageBackend | None = None,
        config: AppConfig | None = None,
        sessions: Any | None = None,
    ) -> None:
        self.jobs = jobs
        self.history = history
        self.registry = registry
        self.tmp_root = Path(tmp_root)
        self.bus = bus or EventBus()
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.poll_interval = poll_interval
        self.storage = storage
        self.config = config
        self.sessions = sessions
        self.is_cloud = bool(config and config.is_cloud and storage)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            interrupted = self.jobs.recover_interrupted()
            if interrupted:
                logger.warning("Jobs interrumpidos marcados para reintento: %s", interrupted)
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="pdfbs-job-worker", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._thread = None

    def run_once(self) -> bool:
        """Procesa como máximo un job. Útil para tests deterministas."""
        job = self.jobs.claim_next()
        if job is None:
            return False
        self._run(job)
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job = self.jobs.claim_next()
            except Exception:  # noqa: BLE001
                logger.exception("No se pudo consultar la cola de trabajos.")
                self._stop.wait(1.0)
                continue
            if job is None:
                self._stop.wait(self.poll_interval)
                continue
            try:
                self._run(job)
            except Exception:  # noqa: BLE001
                logger.exception("El worker falló ejecutando el job %s", job.get("id"))

    def _owner_id(self, session_id: str) -> str:
        if self.sessions is None:
            return session_id
        try:
            session = self.sessions.get(session_id)
        except Exception:  # noqa: BLE001
            return session_id
        if not session:
            return session_id
        return str(session.get("owner_id") or session_id)

    def _run(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        kind = job["kind"]
        params = job.get("params") or {}
        session_id = self.jobs.session_id(job_id) or "local"
        tmp_dir = self.tmp_root / job_id
        artifacts: CloudArtifacts | None = None
        prepared = params
        before: dict[str, int] = {}

        if self.is_cloud:
            artifacts = CloudArtifacts(
                storage=self.storage,
                tmp_root=tmp_dir,
                job_id=job_id,
                session_id=session_id,
                owner_id=self._owner_id(session_id),
                jobs=self.jobs,
            )

        try:
            if job.get("cancel_requested"):
                self.jobs.finish(job_id, status="cancelled", progress=0)
                self._emit_done(job_id, "cancelled")
                return

            operation = self.registry.get(kind)
            if operation is None:
                self.jobs.finish(
                    job_id,
                    status="failed",
                    errors=[{"code": "UNKNOWN_OPERATION", "message": f"Operación desconocida: {kind}"}],
                )
                self._emit_done(job_id, "failed")
                return

            if artifacts is not None:
                # Copia por job: el registry lo comparten los endpoints de preview.
                operation = copy.copy(operation)
                operation.documents = artifacts.wrap_documents(operation.documents)
                prepared = artifacts.prepare_params(params)
                before = artifacts.snapshot()

            self.bus.publish(job_id, {"type": "status", "status": "running"})

            item_statuses: dict[int, str] = {}

            def on_progress(
                stage: str,
                percent: float,
                current: str | None,
                done: int | None,
                total: int | None,
            ) -> None:
                self.jobs.set_progress(
                    job_id,
                    progress=percent,
                    stage=stage,
                    done_items=sum(
                        1 for status in item_statuses.values() if status in FINAL_ITEM_STATUSES
                    ),
                    total_items=total,
                )
                self.bus.publish(
                    job_id,
                    {
                        "type": "progress",
                        "stage": stage,
                        "progress": percent,
                        "percent": percent,
                        "file": current,
                        "current": current,
                        "index": done,
                        "done": done,
                        "total": total,
                    },
                )

            def on_item(
                index: int,
                label: str,
                status: str,
                output_path: str | None,
                message: str | None,
            ) -> None:
                item_statuses[index] = status
                self.jobs.set_item(
                    job_id, index, label, status, output_path=output_path, message=message
                )
                self.jobs.set_progress(
                    job_id,
                    progress=max(0.0, min(100.0, (index / max(1, len(plan.items))) * 100.0))
                    if status != "processing" else 0.0,
                    done_items=sum(
                        1 for value in item_statuses.values() if value in FINAL_ITEM_STATUSES
                    ),
                )
                # El evento público nunca expone la ruta temporal del servidor.
                reported = artifacts.rewrite(output_path, {}) if artifacts else output_path
                self.bus.publish(
                    job_id,
                    {
                        "type": "item",
                        "index": index,
                        "label": label,
                        "status": status,
                        "output_path": reported,
                        "message": artifacts.rewrite(message, {}) if artifacts else message,
                    },
                )

            try:
                plan = operation.plan(session_id, prepared)
                if plan.errors:
                    mapping = artifacts.publish(before) if artifacts else {}
                    if artifacts:
                        self._rewrite_plan(plan, artifacts, mapping)
                        prepared = artifacts.rewrite(prepared, mapping)
                    errors = [message.to_dict() for message in plan.errors]
                    self.jobs.replace_items(job_id, [])
                    self.jobs.update(job_id, stage="failed", total_items=0)
                    self.jobs.finish(job_id, status="failed", errors=errors, progress=0)
                    self._record_history(
                        job_id, kind, plan, prepared, status="failed", outputs=[], errors=errors
                    )
                    self._emit_done(job_id, "failed")
                    return

                self.jobs.update(
                    job_id,
                    total_items=len(plan.items),
                    stage="preparing",
                )
                self.jobs.replace_items(
                    job_id,
                    [
                        {
                            "index": item.index,
                            "label": item.label,
                            "status": "pending",
                            "output_path": None,
                            "message": None,
                        }
                        for item in plan.items
                    ],
                )

                ctx = JobContext(
                    job_id=job_id,
                    session_id=session_id,
                    tmp_dir=tmp_dir,
                    progress=on_progress,
                    item=on_item,
                    cancel_requested=lambda: self.jobs.is_cancel_requested(job_id),
                )
                try:
                    result = operation.execute(plan, ctx, prepared)
                finally:
                    if artifacts is None:
                        ctx.cleanup()

                mapping = artifacts.publish(before) if artifacts else {}
                if artifacts:
                    self._rewrite_plan(plan, artifacts, mapping)
                    prepared = artifacts.rewrite(prepared, mapping)
                    result.output = artifacts.rewrite(result.output, mapping)
                    result.errors = artifacts.rewrite(result.errors, mapping)
                    for item in result.items:
                        item.output_path = artifacts.rewrite(item.output_path, mapping)
                        item.message = artifacts.rewrite(item.message, mapping)
                    artifacts.rewrite_job_items(mapping)

                status = result.status
                if status not in {
                    "completed",
                    "completed_with_errors",
                    "failed",
                    "cancelled",
                }:
                    status = "failed"
                progress = 100.0 if status.startswith("completed") else None
                self.jobs.finish(
                    job_id,
                    status=status,
                    output=result.output,
                    errors=result.errors,
                    progress=progress,
                    error_count=len(result.errors),
                )
                self._record_history(
                    job_id,
                    kind,
                    plan,
                    prepared,
                    status=status,
                    outputs=[result.output],
                    errors=result.errors,
                )
                self._emit_done(job_id, status, result.output)
            except ApiError as exc:
                if artifacts:
                    prepared = artifacts.rewrite(prepared, {})
                self.jobs.finish(
                    job_id,
                    status="failed",
                    errors=[{"code": exc.code, "message": exc.message, "hint": exc.hint}],
                )
                self._emit_done(job_id, "failed")
            except Exception as exc:  # noqa: BLE001
                logger.exception("Job %s falló", job_id)
                if artifacts:
                    prepared = artifacts.rewrite(prepared, {})
                self.jobs.finish(
                    job_id,
                    status="failed",
                    errors=[{"code": "JOB_FAILED", "message": "El trabajo falló.", "detail": str(exc)}],
                )
                self._emit_done(job_id, "failed")
        finally:
            if artifacts is not None:
                artifacts.cleanup()

    @staticmethod
    def _rewrite_plan(
        plan: OperationPlan, artifacts: CloudArtifacts, mapping: dict[str, str]
    ) -> None:
        plan.summary = artifacts.rewrite(plan.summary, mapping)
        for item in plan.items:
            item.source_path = artifacts.rewrite(item.source_path, mapping)
            item.output_path = artifacts.rewrite(item.output_path, mapping)
        for message in [*plan.warnings, *plan.errors]:
            message.message = artifacts.rewrite(message.message, mapping)

    def _emit_done(
        self, job_id: str, status: str, output: dict[str, Any] | None = None
    ) -> None:
        if output is not None:
            self.bus.publish(job_id, {"type": "result", "result": output})
        self.bus.publish(job_id, {"type": "done", "status": status})

    def _record_history(
        self,
        job_id: str,
        kind: str,
        plan: OperationPlan,
        params: dict[str, Any],
        *,
        status: str,
        outputs: list[Any],
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        summary = f"{kind}: {status}"
        if plan.summary.get("total_files") is not None:
            summary += f" ({plan.summary['total_files']} archivo(s))"
        try:
            self.history.add(
                job_id=job_id,
                kind=kind,
                summary=summary,
                inputs={"params": params, "summary": plan.summary},
                outputs={"outputs": outputs, "errors": errors or []},
            )
        except Exception:  # noqa: BLE001
            logger.exception("No se pudo registrar el historial del job %s", job_id)
