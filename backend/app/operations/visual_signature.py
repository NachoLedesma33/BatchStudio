from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import pymupdf

from app.operations.base import (
    ExecutedItem,
    JobContext,
    Operation,
    OperationPlan,
    OperationResult,
    PlanItem,
    PlanMessage,
)
from app.operations.split import (
    COLLISION_POLICIES,
    DEFAULT_COLLISION_POLICY,
    SplitSpecError,
    _close_source,
    _is_taken,
    _open_source,
    _read_error,
    _verify_pdf,
    parse_ranges,
    unique_output_path,
)


def _selected_pages(value: Any, page_count: int) -> list[int] | None:
    """Resuelve `pages` en números 1-based; `None` significa «todas»."""
    if value in (None, "", [], ()):
        return None
    pages: list[int] = []
    try:
        if isinstance(value, str):
            for item in parse_ranges(value, page_count):
                pages.extend(item.pages)
        elif isinstance(value, (list, tuple)):
            for raw in value:
                page = int(raw)
                if page < 1 or page > page_count:
                    raise SplitSpecError("PAGE_OUT_OF_RANGE", f"La página {page} no existe.")
                pages.append(page)
        else:
            raise SplitSpecError("INVALID_PAGES", "Formato de páginas inválido.")
    except (SplitSpecError, TypeError, ValueError) as exc:
        raise SplitSpecError("INVALID_PAGES", str(exc)) from exc
    return sorted(set(pages))


def _downloads() -> Path:
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    return downloads


def _stem(doc) -> str:
    metadata = getattr(doc, "metadata", None) or {}
    raw = ""
    if isinstance(metadata, dict):
        raw = str(metadata.get("original_name") or "")
    raw = raw or getattr(doc, "name", "") or Path(getattr(doc, "path", "")).name
    base = Path(raw.replace("\\", "/")).name
    stem = base[:-4] if base.lower().endswith(".pdf") else base
    return stem or "documento"


class VisualSignatureOperation(Operation):
    kind = "visual-signature"

    def __init__(self, documents, config=None):
        super().__init__(documents)
        self.config = config

    def _selected_documents(self, session_id, params):
        docs = self.documents.included(session_id)
        requested = params.get("document_ids") or params.get("document_id")
        if requested:
            if isinstance(requested, str):
                requested = [requested]
            wanted = [str(x) for x in requested]
            by_id = {d.id: d for d in docs}
            docs = [by_id[x] for x in wanted if x in by_id]
        return docs

    def plan(self, session_id, params):
        docs = self._selected_documents(session_id, params)
        plan = OperationPlan(kind=self.kind)
        if not docs:
            plan.errors.append(PlanMessage("NO_DOCUMENTS", "No hay documentos incluidos en el lote."))
            return plan

        image_path = str(params.get("image_path") or "").strip()
        if not image_path or not Path(image_path).is_file():
            plan.errors.append(PlanMessage("IMAGE_NOT_FOUND", "Indicá una imagen de firma válida."))
            return plan

        collision_policy = str(params.get("collision_policy") or DEFAULT_COLLISION_POLICY).lower()
        if collision_policy not in COLLISION_POLICIES:
            plan.errors.append(PlanMessage("INVALID_COLLISION_POLICY", f"La política «{collision_policy}» no existe."))
            return plan

        try:
            scale = float(params.get("scale", 0.2))
        except (TypeError, ValueError):
            plan.errors.append(PlanMessage("INVALID_SCALE", "La escala de la firma debe ser un número."))
            return plan
        if not 0 < scale <= 5:
            plan.errors.append(PlanMessage("INVALID_SCALE", "La escala de la firma debe estar entre 0 y 5."))
            return plan
        position = str(params.get("position", "bottom-right"))

        page_selection: dict[str, list[int]] = {}
        for doc in docs:
            try:
                selected = _selected_pages(params.get("pages"), doc.page_count or 0)
            except SplitSpecError as exc:
                plan.errors.append(PlanMessage(exc.code, f"{doc.name}: {exc.message}"))
                return plan
            if selected is not None:
                if not selected:
                    plan.warnings.append(PlanMessage("NO_PAGES", f"{doc.name}: la selección de páginas está vacía."))
                page_selection[str(doc.path)] = selected

        for doc in docs:
            page_count = doc.page_count or 0
            if page_count < 1:
                plan.warnings.append(PlanMessage("NO_PAGES", f"{doc.name}: sin páginas."))
                continue
            target = _downloads() / f"{_stem(doc)}_firmado.pdf"
            if collision_policy == "suffix":
                target = unique_output_path(target, set())
            elif collision_policy == "fail" and _is_taken(target, set()):
                plan.errors.append(PlanMessage("OUTPUT_EXISTS", f"Ya existe un archivo: {target}."))
                continue
            plan.items.append(
                PlanItem(
                    index=len(plan.items) + 1,
                    label=target.name,
                    pages=list(range(1, page_count + 1)),
                    exists=target.exists(),
                    output_path=str(target),
                    source_path=doc.path,
                )
            )

        plan.summary = {
            "total_files": len(plan.items),
            "total_pages": sum(len(item.pages or []) for item in plan.items),
            "collision_policy": collision_policy,
            "image_path": image_path,
            "scale": scale,
            "position": position,
            "pages": params.get("pages"),
            "page_selection": page_selection,
        }
        if not plan.items and not plan.errors:
            plan.errors.append(PlanMessage("NO_OUTPUTS", "La configuración no genera ningún archivo."))
        return plan

    def execute(self, plan, ctx, params):
        executed = []
        errors = []
        total = len(plan.items)
        processed = 0
        published = 0
        cancelled = False
        policy = str(plan.summary.get("collision_policy", DEFAULT_COLLISION_POLICY))
        image_path = str(plan.summary.get("image_path", ""))
        scale = float(plan.summary.get("scale", 0.2))
        position = str(plan.summary.get("position", "bottom-right"))
        page_selection = plan.summary.get("page_selection") or {}

        by_source = {}
        for item in plan.items:
            by_source.setdefault(item.source_path or "", []).append(item)

        for source_path, items in by_source.items():
            if cancelled:
                break
            try:
                source = _open_source(source_path)
            except Exception as exc:  # noqa: BLE001
                message = _read_error(exc)
                for item in items:
                    processed += 1
                    ctx.item(item.index, item.label, "failed", message=message)
                    executed.append(ExecutedItem(item.index, item.label, "failed", None, message))
                    errors.append({"path": source_path, "output_path": item.output_path, "message": message})
                continue
            try:
                for item in items:
                    if ctx.cancelled:
                        cancelled = True
                        ctx.item(item.index, item.label, "cancelled", message="Cancelado por el usuario.")
                        executed.append(ExecutedItem(item.index, item.label, "cancelled", None, "Cancelado por el usuario."))
                        break
                    processed += 1
                    ctx.item(item.index, item.label, "processing")
                    target = Path(item.output_path or "")
                    tmp = None
                    try:
                        target = _reserve_target(target, policy)
                        tmp = target.with_name(f".{uuid.uuid4().hex}.pdf")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        pix = pymupdf.Pixmap(image_path)
                        img_w = pix.width * scale
                        img_h = pix.height * scale
                        pages_to_sign = page_selection.get(source_path) or item.pages or []
                        for page_no in pages_to_sign:
                            page = source[page_no - 1]
                            rect = page.rect
                            margin = 20
                            available_w = rect.width - 2 * margin
                            available_h = rect.height - 2 * margin
                            if available_w <= 0 or available_h <= 0:
                                raise ValueError("La página es demasiado pequeña para colocar la firma.")
                            # Nunca dejar coords negativas: achicar la firma si no entra.
                            factor = min(1.0, available_w / img_w, available_h / img_h)
                            width, height = img_w * factor, img_h * factor
                            if "bottom" in position:
                                y = rect.height - height - margin
                            else:
                                y = margin
                            if "right" in position:
                                x = rect.width - width - margin
                            elif "center" in position:
                                x = (rect.width - width) / 2
                            else:
                                x = margin
                            page.insert_image(pymupdf.Rect(x, y, x + width, y + height), filename=image_path)
                        source.save(tmp, garbage=4, deflate=True)
                        os.replace(tmp, target)
                        _verify_pdf(target, len(item.pages or []))
                        published += 1
                        ctx.item(item.index, item.label, "completed", output_path=str(target))
                        executed.append(ExecutedItem(item.index, item.label, "completed", str(target)))
                    except Exception as exc:  # noqa: BLE001
                        message = _read_error(exc)
                        ctx.item(item.index, item.label, "failed", message=message)
                        executed.append(ExecutedItem(item.index, item.label, "failed", None, message))
                        errors.append({"path": source_path, "output_path": str(target), "message": message})
                    finally:
                        if tmp is not None:
                            tmp.unlink(missing_ok=True)
                    ctx.progress("signing", 100.0 * processed / max(1, total), current=item.label, done=processed, total=total)
            finally:
                _close_source(source)

        if cancelled:
            status = "cancelled"
        elif errors and published == 0:
            status = "failed"
        elif errors:
            status = "completed_with_errors"
        else:
            status = "completed"

        published_count = sum(1 for e in executed if e.status == "completed")
        output_dirs = sorted({str(Path(item.output_path).parent) for item in plan.items if item.output_path})
        output = {
            "status": status,
            "total_files": published_count,
            "total_pages": sum(len(item.pages or []) for item in plan.items),
            "output_dirs": output_dirs,
            "output_path": output_dirs[0] if len(output_dirs) == 1 else None,
            "outputs": [item.output_path for item in executed if item.status == "completed" and item.output_path],
            "errors": errors,
            "cancelled": cancelled,
        }
        return OperationResult(status=status, output=output, items=executed, errors=errors, total_items=total, total_pages=sum(len(item.pages or []) for item in plan.items))


def _reserve_target(target, policy):
    from app.operations.split import _reserve_target as _split_reserve

    return _split_reserve(target, policy)
