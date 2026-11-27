from __future__ import annotations

import shutil
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.core.config import AppConfig
from app.db.connection import Database
from app.storage.local import LocalStorage


@pytest.fixture
def cloud(tmp_path: Path):
    """Servicios cloud sobre SQLite (para testear scopes sin Postgres real)."""
    from app.main import create_app
    from app.services import container as container_module

    cfg = AppConfig(
        mode="cloud",
        storage="local",
        db_url="postgresql://user:pass@localhost/batchstudio",
        data_dir=tmp_path / "data",
    )
    db_path = tmp_path / "cloud.db"
    with ExitStack() as stack:
        if hasattr(container_module, "PostgresDatabase"):
            stack.enter_context(
                patch.object(
                    container_module,
                    "PostgresDatabase",
                    side_effect=lambda url: Database(db_path),
                )
            )
        if hasattr(container_module, "build_storage"):
            stack.enter_context(
                patch.object(container_module, "build_storage", return_value=LocalStorage(cfg.imports_dir))
            )
        services = container_module.build_services(config=cfg, db_path=db_path)

    session_a = services.sessions.create("A", owner_id="owner-a")
    session_b = services.sessions.create("B", owner_id="owner-b")
    token_a = services.api_tokens.create(session_a["id"], "token-a")
    token_b = services.api_tokens.create(session_b["id"], "token-b")
    headers_a = {"X-PDFBS-Token": token_a}
    headers_b = {"X-PDFBS-Token": token_b}

    app = create_app(services=services, require_token=False, strict_host=False, start_worker=False)
    try:
        with TestClient(app) as client:
            yield {
                "services": services,
                "client": client,
                "session_a": session_a["id"],
                "session_b": session_b["id"],
                "headers_a": headers_a,
                "headers_b": headers_b,
            }
    finally:
        services.close()


def _make_pdf(path: Path, text: str) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(path)
    doc.close()


def _import(client: TestClient, path: Path, headers: dict[str, str]) -> str:
    with path.open("rb") as handle:
        response = client.post(
            "/api/files/upload",
            files={"files": (path.name, handle, "application/pdf")},
            headers=headers,
        )
    assert response.status_code == 200, response.text
    return response.json()["documents"][0]["id"]


def _error_code(response) -> str | None:
    payload = response.json()
    detail = payload.get("detail") if isinstance(payload, dict) else None
    return detail.get("code") if isinstance(detail, dict) else None


def test_cloud_documents_are_owner_scoped(cloud, tmp_path: Path) -> None:
    client: TestClient = cloud["client"]
    headers_a = cloud["headers_a"]
    headers_b = cloud["headers_b"]
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    _make_pdf(pdf_a, "ALPHAUNICO")
    _make_pdf(pdf_b, "BETAUNICO")
    doc_a = _import(client, pdf_a, headers_a)
    doc_b = _import(client, pdf_b, headers_b)

    listed_a = client.get("/api/documents", headers=headers_a)
    listed_b = client.get("/api/documents", headers=headers_b)
    assert [doc["id"] for doc in listed_a.json()["documents"]] == [doc_a]
    assert [doc["id"] for doc in listed_b.json()["documents"]] == [doc_b]

    # Sesión ajena explícita: 404 antes de tocar los documentos.
    foreign = client.get("/api/documents", params={"session_id": cloud["session_b"]}, headers=headers_a)
    assert foreign.status_code == 404
    assert _error_code(foreign) == "SESSION_NOT_FOUND"

    probes = [
        ("get", f"/api/documents/{doc_b}", None),
        ("delete", f"/api/documents/{doc_b}", None),
        ("patch", f"/api/documents/{doc_b}", {"name": "hackeado.pdf"}),
        ("get", f"/api/documents/{doc_b}/preview/1", None),
        ("get", f"/api/documents/{doc_b}/blank-pages", None),
        ("get", f"/api/documents/{doc_b}/pages", None),
        ("get", f"/api/documents/{doc_b}/search", None),
    ]
    for method, url, body in probes:
        kwargs = {"headers": headers_a}
        if method == "get" and url.endswith("/search"):
            kwargs["params"] = {"q": "BETAUNICO"}
        if body is not None:
            kwargs["json"] = body
        response = getattr(client, method)(url, **kwargs)
        assert response.status_code == 404, (url, response.text)
        assert _error_code(response) == "DOCUMENT_NOT_FOUND"

    owned = client.get(f"/api/documents/{doc_b}", headers=headers_b)
    assert owned.status_code == 200
    assert owned.json()["name"] == "b.pdf"


def test_cloud_settings_are_scoped_by_session(cloud) -> None:
    client: TestClient = cloud["client"]
    headers_a = cloud["headers_a"]
    headers_b = cloud["headers_b"]

    written = client.put("/api/settings/theme", json={"value": "dark"}, headers=headers_a)
    assert written.status_code == 200, written.text
    assert client.get("/api/settings/theme", headers=headers_a).json()["value"] == "dark"

    from_b = client.get("/api/settings/theme", headers=headers_b)
    assert from_b.status_code == 200
    assert from_b.json()["value"] is None
    assert "theme" not in client.get("/api/settings", headers=headers_b).json()["settings"]

    client.put("/api/settings/lang", json={"value": "en"}, headers=headers_b)
    assert "lang" not in client.get("/api/settings", headers=headers_a).json()["settings"]
    assert client.get("/api/settings/lang", headers=headers_b).json()["value"] == "en"

    services = cloud["services"]
    assert services.settings.get("__keys__", [], scope=cloud["session_a"]) == ["theme"]
    assert services.settings.get("__keys__", [], scope=cloud["session_b"]) == ["lang"]


def test_cloud_search_index_is_owner_scoped(cloud, tmp_path: Path) -> None:
    client: TestClient = cloud["client"]
    headers_a = cloud["headers_a"]
    headers_b = cloud["headers_b"]
    pdf_a = tmp_path / "search-a.pdf"
    pdf_b = tmp_path / "search-b.pdf"
    _make_pdf(pdf_a, "ALPHAUNICO")
    _make_pdf(pdf_b, "BETAUNICO")
    doc_b = _import(client, pdf_b, headers_b)
    _import(client, pdf_a, headers_a)

    indexed = client.post("/api/search/index", headers=headers_a)
    assert indexed.status_code == 200, indexed.text
    assert indexed.json()["indexed"] == 1

    from_a = client.post("/api/search", json={"query": "ALPHAUNICO"}, headers=headers_a)
    assert from_a.status_code == 200, from_a.text
    assert len(from_a.json()["results"]) >= 1

    from_b = client.post("/api/search", json={"query": "ALPHAUNICO"}, headers=headers_b)
    assert from_b.status_code == 200, from_b.text
    assert from_b.json()["results"] == []

    cross = client.get(f"/api/documents/{doc_b}/search", params={"q": "BETAUNICO"}, headers=headers_a)
    assert cross.status_code == 404


def test_cloud_sessions_are_owner_scoped(cloud) -> None:
    client: TestClient = cloud["client"]
    headers_a = cloud["headers_a"]
    headers_b = cloud["headers_b"]
    session_a = cloud["session_a"]
    session_b = cloud["session_b"]

    listed_a = client.get("/api/sessions", headers=headers_a).json()["sessions"]
    listed_b = client.get("/api/sessions", headers=headers_b).json()["sessions"]
    assert [item["id"] for item in listed_a] == [session_a]
    assert [item["id"] for item in listed_b] == [session_b]

    created = client.post("/api/sessions", json={"name": "Nueva A"}, headers=headers_a)
    assert created.status_code == 200, created.text
    assert created.json()["owner_id"] == "owner-a"
    new_id = created.json()["id"]
    assert new_id in [item["id"] for item in client.get("/api/sessions", headers=headers_a).json()["sessions"]]
    assert new_id not in [item["id"] for item in client.get("/api/sessions", headers=headers_b).json()["sessions"]]

    probes = [
        ("get", f"/api/sessions/{session_b}", None),
        ("patch", f"/api/sessions/{session_b}", {"name": "robado"}),
        ("put", f"/api/sessions/{session_b}/state", {"state": {"x": 1}}),
        ("patch", f"/api/sessions/{session_b}", {"state": {"x": 1}}),
        ("delete", f"/api/sessions/{session_b}", None),
    ]
    for method, url, body in probes:
        response = getattr(client, method)(url, headers=headers_a, **({"json": body} if body else {}))
        assert response.status_code == 404, (url, response.text)
        assert _error_code(response) == "SESSION_NOT_FOUND"

    untouched = client.get(f"/api/sessions/{session_b}", headers=headers_b)
    assert untouched.status_code == 200, untouched.text
    assert untouched.json()["name"] == "B"
    assert untouched.json()["state"] == {}

    own = client.put(f"/api/sessions/{session_a}/state", json={"step": 2}, headers=headers_a)
    assert own.status_code == 200, own.text
    assert own.json()["state"] == {"step": 2}


def test_cloud_rules_are_not_available(cloud) -> None:
    client: TestClient = cloud["client"]
    headers = cloud["headers_a"]
    calls = [
        ("get", "/api/rules", None),
        ("post", "/api/rules", {"name": "r", "kind": "rename"}),
        ("delete", "/api/rules/r1", None),
        ("get", "/api/profiles", None),
        ("post", "/api/profiles", {"name": "p"}),
        ("delete", "/api/profiles/p1", None),
        ("get", "/api/watched", None),
        ("post", "/api/watched", {"path": "/tmp"}),
        ("patch", "/api/watched/f1", {"active": True}),
        ("delete", "/api/watched/f1", None),
    ]
    for method, url, body in calls:
        response = getattr(client, method)(url, headers=headers, **({"json": body} if body else {}))
        assert response.status_code == 404, (url, response.text)
        assert _error_code(response) == "NOT_AVAILABLE"


def test_cloud_preview_redirects_remote_uri(cloud, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client: TestClient = cloud["client"]
    services = cloud["services"]
    headers = cloud["headers_a"]
    pdf = tmp_path / "remote.pdf"
    _make_pdf(pdf, "PDF remoto")
    doc_id = _import(client, pdf, headers)
    services.documents.update(doc_id, path="s3://bucket/remote.pdf")

    monkeypatch.setattr(services.storage, "url", lambda uri, **kwargs: "https://cdn.test/remote.pdf")
    redirected = client.get(f"/api/documents/{doc_id}/preview/1", headers=headers, follow_redirects=False)
    assert redirected.status_code == 307, (redirected.text, services.documents.get(doc_id).path)
    assert redirected.headers["location"] == "https://cdn.test/remote.pdf"

    monkeypatch.setattr(services.storage, "url", lambda uri, **kwargs: None)

    def _materialize(uri: str, dest: Path | str) -> Path:
        target = Path(dest)
        shutil.copyfile(pdf, target)
        return target

    monkeypatch.setattr(services.storage, "materialize", _materialize)
    rendered = client.get(f"/api/documents/{doc_id}/preview/1", headers=headers)
    assert rendered.status_code == 200, rendered.text
    assert rendered.headers["content-type"] == "image/png"
    assert rendered.content.startswith(b"\x89PNG")


def test_search_repository_uses_ilike_on_postgres() -> None:
    from app.db.repositories.search import SearchRepository

    class _Rows:
        def fetchall(self):
            return [{"doc_id": "d1", "page_no": 1, "name": "n", "snippet": "s"}]

    class _FakeDb:
        is_postgres = True

        def connect(self):
            return self

        def execute(self, sql: str, params=None):
            assert "ILIKE" in sql
            assert "MATCH" not in sql
            return _Rows()

    results = SearchRepository(_FakeDb()).search("session", "hola", 5)
    assert results == [{"doc_id": "d1", "page_no": 1, "name": "n", "snippet": "s"}]


def test_local_settings_keys_keep_their_names(client: TestClient, services) -> None:
    response = client.put("/api/settings/local-flag", json={"value": 7})
    assert response.status_code == 200, response.text
    assert services.settings.get("local-flag") == 7
    assert "s:" not in str(list(services.settings.get("__keys__", [])))


def test_claim_and_token_modes_do_not_mix(cloud, tmp_path: Path) -> None:
    from app.main import create_app as create_local_app
    from app.services.container import build_services as build_local_services

    cloud_client: TestClient = cloud["client"]
    claimed = cloud_client.post("/api/auth/claim")
    assert claimed.status_code == 200, claimed.text
    payload = claimed.json()
    assert payload["mode"] == "cloud"
    assert payload["token"] and payload["session_id"]

    rejected = cloud_client.get(
        "/api/documents", headers={"X-PDFBS-Token": "token-local-no-valido"}
    )
    assert rejected.status_code == 401
    assert _error_code(rejected) == "TOKEN_REQUIRED"

    local_config = AppConfig(mode="local", data_dir=tmp_path / "local-mode")
    local_services = build_local_services(config=local_config)
    local_app = create_local_app(
        services=local_services,
        token="token-local",
        require_token=True,
        strict_host=False,
        start_worker=False,
    )
    try:
        with TestClient(local_app) as local_client:
            assert local_client.get("/api/documents", headers={"X-PDFBS-Token": "token-local"}).status_code == 200
            foreign = local_client.get(
                "/api/documents", headers={"X-PDFBS-Token": payload["token"]}
            )
            assert foreign.status_code == 401
            assert _error_code(foreign) == "TOKEN_REQUIRED"
            assert local_client.post("/api/auth/claim").status_code == 404
    finally:
        local_services.close()
