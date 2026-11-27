from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from app.models.document import PdfDocument, PdfStatus
from app.operations import auto_rotate, compare, crop, extract_annotations, pdfa, unlock, visual_signature
from app.operations.base import JobContext
from app.services.container import DEFAULT_SESSION_ID


def _ctx(tmp_path: Path) -> JobContext:
    return JobContext(
        job_id="f7-test",
        session_id=None,
        tmp_dir=tmp_path / "ctx",
        progress=lambda *args, **kwargs: None,
        item=lambda *args, **kwargs: None,
        cancel_requested=lambda: False,
    )


def _add(services, path: Path, pages: int = 1) -> PdfDocument:
    doc = PdfDocument(
        path=str(path),
        name=path.name,
        page_count=pages,
        size_bytes=path.stat().st_size,
        sha256="f7",
        status=PdfStatus.READY,
        included=True,
    )
    return services.documents.upsert(DEFAULT_SESSION_ID, doc)


@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "salida"
    out.mkdir()
    for module in (
        unlock,
        visual_signature,
        compare,
        crop,
        auto_rotate,
        extract_annotations,
        pdfa,
    ):
        monkeypatch.setattr(module, "_downloads", lambda: out)
    return out


def _encrypted(tmp_path: Path) -> Path:
    path = tmp_path / "protegido.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "SECRETO")
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="clave")
    doc.close()
    return path


def _signature(tmp_path: Path) -> Path:
    path = tmp_path / "firma.png"
    pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20)).save(path)
    return path


def _first_dir(path: Path) -> tuple[float, float] | None:
    with pymupdf.open(path) as doc:
        for block in doc[0].get_text("dict").get("blocks", []):
            for line in block.get("lines", []):
                return tuple(round(value, 3) for value in line["dir"])
    return None


def test_unlock_removes_password_and_hides_secret_in_plan(services, sample_pdf, tmp_path, out_dir) -> None:
    source = _encrypted(tmp_path)
    doc = _add(services, source)
    operation = unlock.UnlockOperation(services.documents)
    plan = operation.plan(DEFAULT_SESSION_ID, {"document_id": doc.id, "password": "clave"})
    assert not plan.errors
    assert "password" not in plan.summary

    result = operation.execute(plan, _ctx(tmp_path), {"password": "clave"})
    assert result.status == "completed", result.errors
    target = Path(result.output["outputs"][0])
    with pymupdf.open(target) as opened:
        assert not opened.needs_pass
        assert "SECRETO" in opened[0].get_text()


def test_unlock_wrong_password_fails_clearly(services, tmp_path, out_dir) -> None:
    doc = _add(services, _encrypted(tmp_path))
    operation = unlock.UnlockOperation(services.documents)
    plan = operation.plan(DEFAULT_SESSION_ID, {"document_id": doc.id, "password": "clave"})
    result = operation.execute(plan, _ctx(tmp_path), {"password": "incorrecta"})
    assert result.status == "failed"
    assert "Contraseña incorrecta" in result.errors[0]["message"]


def test_visual_signature_signs_only_selected_pages(services, three_pdfs, tmp_path, out_dir) -> None:
    # doc1 tiene 2 páginas; firma solo la primera.
    doc = _add(services, three_pdfs[1], pages=2)
    operation = visual_signature.VisualSignatureOperation(services.documents)
    plan = operation.plan(
        DEFAULT_SESSION_ID,
        {"document_id": doc.id, "image_path": str(_signature(tmp_path)), "pages": "1"},
    )
    assert not plan.errors
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    with pymupdf.open(Path(result.output["outputs"][0])) as signed:
        assert len(signed[0].get_images(full=True)) >= 1
        assert not signed[1].get_images(full=True)
        assert "doc1 page0" in signed[0].get_text()


def test_visual_signature_rejects_invalid_scale(services, sample_pdf, tmp_path, out_dir) -> None:
    doc = _add(services, sample_pdf)
    operation = visual_signature.VisualSignatureOperation(services.documents)
    plan = operation.plan(
        DEFAULT_SESSION_ID,
        {"document_id": doc.id, "image_path": str(_signature(tmp_path)), "scale": 0},
    )
    assert [error.code for error in plan.errors] == ["INVALID_SCALE"]


def test_compare_produces_text_diff_and_render_summary(services, three_pdfs, tmp_path, out_dir) -> None:
    doc_a = _add(services, three_pdfs[0], pages=1)
    doc_b = _add(services, three_pdfs[1], pages=2)
    operation = compare.CompareOperation(services.documents)
    plan = operation.plan(
        DEFAULT_SESSION_ID,
        {"document_id_a": doc_a.id, "document_id_b": doc_b.id},
    )
    assert not plan.errors
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    text = Path(result.output["outputs"][0]).read_text(encoding="utf-8")
    assert "doc0 page0" in text
    assert "doc1 page0" in text
    assert result.output["page_counts"] == {"a": 1, "b": 2}
    assert 2 in result.output["render_diff_pages"]


def test_compare_rejects_same_document(services, sample_pdf, tmp_path, out_dir) -> None:
    doc = _add(services, sample_pdf)
    plan = compare.CompareOperation(services.documents).plan(
        DEFAULT_SESSION_ID, {"document_id_a": doc.id, "document_id_b": doc.id}
    )
    assert [error.code for error in plan.errors] == ["SAME_DOCUMENT"]


def test_crop_reduces_page_and_keeps_text(services, sample_pdf, tmp_path, out_dir) -> None:
    doc = _add(services, sample_pdf)
    operation = crop.CropOperation(services.documents)
    plan = operation.plan(
        DEFAULT_SESSION_ID,
        {"document_id": doc.id, "top": 10, "right": 20, "bottom": 30, "left": 40},
    )
    assert not plan.errors
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    with pymupdf.open(Path(result.output["outputs"][0])) as cropped:
        assert cropped.page_count == 1
        assert cropped[0].rect.width == pytest.approx(595 - 60, abs=0.1)
        assert cropped[0].rect.height == pytest.approx(842 - 40, abs=0.1)
        assert "Hola mundo" in cropped[0].get_text()


def test_crop_rejects_negative_margins(services, sample_pdf, tmp_path, out_dir) -> None:
    doc = _add(services, sample_pdf)
    plan = crop.CropOperation(services.documents).plan(
        DEFAULT_SESSION_ID, {"document_id": doc.id, "top": -1}
    )
    assert [error.code for error in plan.errors] == ["INVALID_MARGINS"]


def test_auto_rotate_keeps_upright_page_unchanged(services, sample_pdf, tmp_path, out_dir) -> None:
    doc = _add(services, sample_pdf)
    operation = auto_rotate.AutoRotateOperation(services.documents)
    plan = operation.plan(DEFAULT_SESSION_ID, {"document_id": doc.id})
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    target = Path(result.output["outputs"][0])
    with pymupdf.open(target) as rotated:
        assert rotated[0].rect.width == pytest.approx(595, abs=0.1)
        assert rotated[0].rect.height == pytest.approx(842, abs=0.1)
    assert _first_dir(target) == (1.0, 0.0)
    assert result.output["rotations"][str(target)] == {"1": 0}


def test_auto_rotate_fixes_sideways_text(services, tmp_path, out_dir) -> None:
    source = tmp_path / "lateral.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842).insert_text((200, 400), "LATERAL", rotate=90)
    doc.save(source)
    doc.close()
    entry = _add(services, source)
    operation = auto_rotate.AutoRotateOperation(services.documents)
    plan = operation.plan(DEFAULT_SESSION_ID, {"document_id": entry.id})
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    target = Path(result.output["outputs"][0])
    with pymupdf.open(target) as rotated:
        assert rotated[0].rect.width == pytest.approx(842, abs=0.1)
        assert rotated[0].rect.height == pytest.approx(595, abs=0.1)
    assert _first_dir(target) == (1.0, 0.0)
    assert result.output["rotations"][str(target)] == {"1": 270}


def test_extract_annotations_reads_comment(services, tmp_path, out_dir) -> None:
    source = tmp_path / "anotado.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "TEXTO")
    annot = page.add_text_annot((80, 100), "Comentario de prueba", icon="Note")
    annot.set_info(title="Revisión", content="Comentario de prueba")
    doc.save(source)
    doc.close()
    entry = _add(services, source)
    operation = extract_annotations.ExtractAnnotationsOperation(services.documents)
    plan = operation.plan(DEFAULT_SESSION_ID, {"document_id": entry.id})
    result = operation.execute(plan, _ctx(tmp_path), {})
    assert result.status == "completed", result.errors
    report = Path(result.output["outputs"][0]).read_text(encoding="utf-8")
    assert "Comentario de prueba" in report
    assert "Text" in report
    assert result.output["total_annotations"] == 1


def test_pdfa_degrades_without_validator(services, sample_pdf, tmp_path, out_dir, monkeypatch) -> None:
    monkeypatch.setattr(pdfa, "_pdfa_backend", lambda: None)
    doc = _add(services, sample_pdf)
    plan = pdfa.PdfaOperation(services.documents).plan(DEFAULT_SESSION_ID, {"document_id": doc.id})
    assert [error.code for error in plan.errors] == ["PDFA_UNAVAILABLE"]
    assert "no se puede garantizar" in plan.errors[0].message
    assert not plan.items


def test_blank_pages_endpoint_detects_empty_page(services, client, tmp_path) -> None:
    source = tmp_path / "mixto.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Contenido")
    doc.new_page()
    doc.save(source)
    doc.close()
    entry = _add(services, source, pages=2)
    response = client.get(f"/api/documents/{entry.id}/blank-pages")
    assert response.status_code == 200
    assert response.json()["blank_pages"] == [2]
