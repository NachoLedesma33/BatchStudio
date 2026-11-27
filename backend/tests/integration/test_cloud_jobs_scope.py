from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.services.container as container_module
from app.core.config import AppConfig
from app.db.connection import Database
from app.main import create_app
from app.services.container import Services, build_services
from app.storage.local import LocalStorage

SESSION_A = "sess-a-cloud"
SESSION_B = "sess-b-cloud"
TOKEN_A = "token-a-cloud"
TOKEN_B = "token-b-cloud"


@pytest.fixture
def cloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Services, str, str]]:
    """Servicios `cloud` sobre SQLite: sin Postgres ni S3, con tokens reales en DB."""
    db_path = tmp_path / "cloud.db"
    config = AppConfig(
        mode="cloud",
        storage="local",
        db_url=f"sqlite:///{db_path.as_posix()}",
        data_dir=tmp_path / "data",
    )
    monkeypatch.setattr(container_module, "PostgresDatabase", lambda url: Database(db_path))
    monkeypatch.setattr(
        container_module, "build_storage", lambda cfg: LocalStorage(cfg.imports_dir)
    )
    services = build_services(config=config, db_path=db_path)
    services.sessions.create("Sesión A", SESSION_A, owner_id="owner-a")
    services.sessions.create("Sesión B", SESSION_B, owner_id="owner-b")
    services.api_tokens.create(SESSION_A, TOKEN_A)
    services.api_tokens.create(SESSION_B, TOKEN_B)
    app = create_app(
        services=services,
        require_token=False,
        strict_host=False,
        start_worker=False,
    )
    try:
        with TestClient(app) as client:
            yield client, services, TOKEN_A, TOKEN_B
    finally:
        services.close()


def _auth(token: str) -> dict[str, str]:
    return {"X-PDFBS-Token": token}


def _assert_job_404(response: Any) -> None:
    assert response.status_code == 404, response.text
    assert response.json()["detail"]["code"] == "JOB_NOT_FOUND"


def test_cloud_job_endpoints_are_scoped_by_session(cloud) -> None:
    client, services, token_a, token_b = cloud
    job_a = services.jobs.create(kind="merge", session_id=SESSION_A, params={}, total_items=0)
    job_b = services.jobs.create(kind="merge", session_id=SESSION_B, params={}, total_items=0)
    id_a, id_b = job_a["id"], job_b["id"]
    services.jobs.finish(id_a, status="completed")
    services.jobs.finish(id_b, status="completed")

    listed_a = client.get("/api/jobs", headers=_auth(token_a))
    listed_b = client.get("/api/jobs", headers=_auth(token_b))
    assert listed_a.status_code == 200, listed_a.text
    assert [job["id"] for job in listed_a.json()["jobs"]] == [id_a]
    assert [job["id"] for job in listed_b.json()["jobs"]] == [id_b]

    assert client.get(f"/api/jobs/{id_a}", headers=_auth(token_a)).status_code == 200
    assert client.get(f"/api/jobs/{id_b}", headers=_auth(token_b)).status_code == 200

    for path in (
        f"/api/jobs/{id_b}",
        f"/api/jobs/{id_b}/events",
        f"/api/jobs/{id_b}/report",
        f"/api/jobs/{id_b}/report/export?format=csv",
    ):
        _assert_job_404(client.get(path, headers=_auth(token_a)))
    for path in (f"/api/jobs/{id_b}/cancel", f"/api/jobs/{id_b}/retry"):
        _assert_job_404(client.post(path, headers=_auth(token_a)))

    # El token A tampoco puede elegir explícitamente la sesión del usuario B.
    assert (
        client.get(
            f"/api/jobs/{id_b}", params={"session_id": SESSION_B}, headers=_auth(token_a)
        ).status_code
        == 404
    )

    with client.stream("GET", f"/api/jobs/{id_a}/events", headers=_auth(token_a)) as stream:
        body = "".join(stream.iter_text())
    assert '"type": "done"' in body


def test_cloud_history_is_scoped_by_session(cloud) -> None:
    client, services, token_a, token_b = cloud
    job_a = services.jobs.create(kind="merge", session_id=SESSION_A, params={}, total_items=0)
    job_b = services.jobs.create(kind="merge", session_id=SESSION_B, params={}, total_items=0)
    services.history.add(
        job_id=job_a["id"], kind="merge", summary="solo A", inputs={}, outputs={}
    )
    services.history.add(
        job_id=job_b["id"], kind="merge", summary="solo B", inputs={}, outputs={}
    )

    history_a = client.get("/api/history", headers=_auth(token_a))
    history_b = client.get("/api/history", headers=_auth(token_b))
    assert [item["summary"] for item in history_a.json()["history"]] == ["solo A"]
    assert [item["summary"] for item in history_b.json()["history"]] == ["solo B"]

    exported = client.get("/api/history/export?format=csv", headers=_auth(token_a))
    assert exported.status_code == 200, exported.text
    content = exported.json()["content"]
    assert "solo A" in content
    assert "solo B" not in content


def test_cloud_legacy_merge_endpoints_are_scoped(cloud) -> None:
    client, services, token_a, token_b = cloud
    job_a = services.jobs.create(kind="merge", session_id=SESSION_A, params={}, total_items=0)
    job_b = services.jobs.create(kind="merge", session_id=SESSION_B, params={}, total_items=0)
    id_a, id_b = job_a["id"], job_b["id"]
    services.jobs.finish(id_a, status="completed")
    services.jobs.finish(id_b, status="completed")

    assert client.get(f"/api/merge-jobs/{id_a}", headers=_auth(token_a)).status_code == 200
    assert client.get(f"/api/merge-jobs/{id_b}", headers=_auth(token_b)).status_code == 200

    for path in (
        f"/api/merge-jobs/{id_b}",
        f"/api/merge-jobs/{id_b}/events",
        f"/api/merge-jobs/{id_b}/report",
    ):
        _assert_job_404(client.get(path, headers=_auth(token_a)))
    _assert_job_404(client.post(f"/api/merge-jobs/{id_b}/cancel", headers=_auth(token_a)))


def test_cloud_native_dialogs_are_blocked(cloud) -> None:
    client, _, token_a, _ = cloud
    cases: list[tuple[str, dict[str, Any] | None]] = [
        ("/api/system/pick-folder", None),
        ("/api/system/pick-save-path", {"initial_dir": "C:\\"}),
        ("/api/system/pick-files", {"initial_dir": "C:\\"}),
        ("/api/system/reveal", {"path": "C:\\"}),
    ]
    for path, body in cases:
        response = (
            client.post(path, headers=_auth(token_a))
            if body is None
            else client.post(path, json=body, headers=_auth(token_a))
        )
        assert response.status_code == 404, response.text
        assert response.json()["detail"]["code"] == "NOT_AVAILABLE"


def test_local_jobs_keep_working_without_token(client: TestClient, services: Services) -> None:
    job = services.jobs.create(kind="merge", session_id="local", params={}, total_items=0)
    listed = client.get("/api/jobs")
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["jobs"]] == [job["id"]]
    assert client.get(f"/api/jobs/{job['id']}").status_code == 200
    assert client.get(f"/api/jobs/{job['id']}/report").status_code == 200
    assert client.get("/api/history").status_code == 200

    services.sessions.create("Otra sesión local", "otra-local")
    other = services.jobs.create(kind="merge", session_id="otra-local", params={}, total_items=0)
    own = client.get("/api/jobs", params={"session_id": "local"})
    assert [item["id"] for item in own.json()["jobs"]] == [job["id"]]
    scoped = client.get("/api/jobs", params={"session_id": "otra-local"})
    assert [item["id"] for item in scoped.json()["jobs"]] == [other["id"]]
    _assert_job_404(client.get(f"/api/jobs/{job['id']}", params={"session_id": "otra-local"}))
