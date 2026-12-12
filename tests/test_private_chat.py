"""Private text chat uses only one local authenticated HTTP request."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes import chat
from app.container import AppContainer
from app.main import create_app


@pytest.fixture
def private_client(tmp_path, project_root, monkeypatch):
    monkeypatch.setenv("JARVIS_PRIVATE_CHAT_ENABLED", "1")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    token = ctr.auth.setup_admin("owner", "test-only-password")
    with TestClient(create_app(ctr)) as client:
        yield client, ctr, {"Authorization": f"Bearer {token}"}


def use_transport(monkeypatch, handler):
    original = httpx.AsyncClient

    def isolated_client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return original(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(chat.httpx, "AsyncClient", isolated_client)


def test_private_prompt_has_no_normal_history_or_tools(private_client, monkeypatch):
    client, ctr, auth = private_client
    sid = ctr.sessions.create_session(brain="Brain Default", title="Normal history").id
    ctr.sessions.add_message(sid, "user", "normal prior message")
    captured = []

    def ollama(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={
            "model": "deepseek-r1:1.5b", "done": True,
            "message": {"content": "synthetic private answer"},
        })

    use_transport(monkeypatch, ollama)
    r = client.post("/api/chat/private", headers=auth, json={"content": "synthetic private text"})
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "no-store"
    assert r.json()["answer"] == "synthetic private answer"
    assert captured == [{
        "model": "deepseek-r1:1.5b", "stream": False,
        "messages": [{"role": "user", "content": "synthetic private text"}],
        "options": {"num_predict": 768},
    }]
    assert [m.content for m in ctr.sessions.list_messages(sid)] == ["normal prior message"]


@pytest.mark.parametrize("failure", ["offline", "redirect", "wrong-model", "tool-call"])
def test_private_failure_has_no_fallback_or_detail_leak(private_client, monkeypatch, failure):
    client, _, auth = private_client
    calls = []

    def ollama(request):
        calls.append(str(request.url))
        if failure == "offline":
            raise httpx.ConnectError("SECRET upstream body")
        if failure == "redirect":
            return httpx.Response(307, headers={"Location": "https://unapproved.example.invalid/"})
        return httpx.Response(200, json={
            "model": "remote" if failure == "wrong-model" else "deepseek-r1:1.5b", "done": True,
            "message": {"content": "SECRET upstream body", "tool_calls": [1] if failure == "tool-call" else []},
        })

    use_transport(monkeypatch, ollama)
    r = client.post("/api/chat/private", headers=auth, json={"content": "SECRET input"})
    assert r.status_code == 503
    assert r.headers["Cache-Control"] == "no-store"
    assert "SECRET" not in r.text
    assert calls == ["http://127.0.0.1:11434/api/chat"]


def test_private_endpoint_requires_login_and_explicit_enable(private_client, monkeypatch):
    client, _, auth = private_client

    def forbidden(_request):
        raise AssertionError("must reject before calling Ollama")

    use_transport(monkeypatch, forbidden)
    target = "/api/chat/private"
    assert client.post(target, json={"content": "synthetic"}).status_code == 401
    assert client.post(target, headers=auth, json={"content": "synthetic", "provider": "cloud"}).status_code == 400
    assert client.post(target, headers=auth, json={"content": "x" * 70_000}).status_code == 413
    monkeypatch.delenv("JARVIS_PRIVATE_CHAT_ENABLED")
    assert client.post(target, headers=auth, json={"content": "synthetic"}).status_code == 503
