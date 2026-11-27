from __future__ import annotations

import json
from typing import Self

from fastapi.testclient import TestClient


def tools(client: TestClient):
    return client.get('/api/agent/tools')


def execute(client: TestClient, tool: str, arguments: dict | None = None, token: str | None = None):
    return client.post(
        '/api/agent/execute',
        json={'tool': tool, 'arguments': arguments or {}, 'approval_token': token},
    )


def test_tools_are_allowlist_only_and_scopes_are_visible(client: TestClient) -> None:
    response = tools(client)

    assert response.status_code == 200
    assert response.json()['llm'] == {'enabled': False, 'mode': 'off', 'model': None}
    names = {item['name'] for item in response.json()['tools']}
    assert 'documents.list' in names
    assert 'operation.preview.merge' in names
    assert 'shell' not in names
    assert response.json()['scopes'] == ['agent:plan', 'agent:read']


def test_execute_uses_internal_api_and_writes_audit(client: TestClient) -> None:
    response = execute(client, 'documents.list', {'name': 'a.pdf', 'token': 'secreto'})

    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'ok'
    assert body['data'] == {'documents': []}

    audit = client.get('/api/agent/audit').json()['events']
    assert len(audit) == 1
    arguments = json.loads(audit[0]['arguments'])
    assert arguments['name'] == 'a.pdf'
    assert arguments['token'] == '[REDACTED]'
    assert 'secreto' not in audit[0]['arguments']


def test_unknown_tool_and_missing_scope_are_denied(client: TestClient) -> None:
    assert execute(client, 'shell').json()['error'] == 'unknown_tool'
    denied = execute(client, 'documents.delete')
    assert denied.json()['status'] == 'denied'
    assert denied.json()['error'] == 'missing_scope'


def test_guardrails_block_path_traversal_before_dispatch(client: TestClient) -> None:
    result = execute(client, 'documents.list', {'path': '../secreto.pdf'}).json()

    assert result['status'] == 'denied'
    assert result['error'] == 'path_traversal'


def test_l2_approval_is_one_time_and_bound_to_arguments(client: TestClient, monkeypatch) -> None:
    config = client.app.state.services.config
    monkeypatch.setattr(config, 'agent_scopes', ('agent:read', 'agent:plan', 'agent:write'))

    pending = execute(client, 'documents.delete').json()
    assert pending['status'] == 'approval_required'
    assert pending['approval_token']

    approved = execute(client, 'documents.delete', token=pending['approval_token']).json()
    assert approved['status'] == 'ok'

    reused = execute(client, 'documents.delete', token=pending['approval_token']).json()
    assert reused['status'] == 'denied'
    assert reused['error'] == 'invalid_approval'


def test_local_llm_is_off_by_default(client: TestClient) -> None:
    assert client.post('/api/agent/ask', json={'prompt': 'hola'}).status_code == 404


def test_local_llm_only_sees_safe_read_and_preview_tools(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv('PDFBS_LLM_ENABLED', '1')
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {'message': {'content': 'Listo.', 'tool_calls': []}}

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            return None

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url: str, json: dict) -> FakeResponse:
            captured['payload'] = json
            return FakeResponse()

    monkeypatch.setattr('app.api.agent.httpx.Client', FakeClient)

    response = client.post('/api/agent/ask', json={'prompt': 'listá los documentos'})

    assert response.status_code == 200
    names = {
        item['function']['name']
        for item in captured['payload']['tools']
    }
    assert 'bs__documents__list' in names
    assert 'bs__operation__preview__merge' in names
    assert not any(name.startswith('bs__operation__run') for name in names)
    assert not any('delete' in name or 'apply' in name for name in names)


def test_kill_switch_disables_all_agent_endpoints(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(client.app.state.services.config, 'agent_enabled', False)

    assert tools(client).status_code == 404
    assert execute(client, 'documents.list').status_code == 404
    assert client.get('/api/agent/audit').status_code == 404
    assert client.post('/api/agent/cancel').status_code == 404
