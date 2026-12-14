"""Operator-controlled team launch URL; no workspace credentials or network calls."""

import pytest
from fastapi.testclient import TestClient

from app.api.routes.health import _team_workspace
from app.container import AppContainer
from app.main import create_app

ENV = "JARVIS_TEAM_WORKSPACE_URL"
STATUS = "/api/system/status"
ORIGIN = "https://team.example.com"


@pytest.mark.parametrize(
    "unsafe",
    [
        "", " ", "http://team.example.com", "//team.example.com", "javascript:alert(1)",
        "https://user:secret@team.example.com", "https://team.example.com:443",
        "https://team.example.com/invite/secret", "https://team.example.com//",
        "https://team.example.com?", "https://team.example.com#",
        "https://team.example.com/?token=secret", "https://team.example.com/#secret",
        "https://team.example.com\\@other.example.com", "https://team.example.com\n",
        " https://team.example.com", "https://team%2eexample.com",
        "https://127.0.0.1", "https://[::1]", "https://localhost", "https://team.localhost",
        "https://workspace", "https://TEAM.example.com", "https://команда.example.com",
        "https://xn--e1afmkfd.example.com", "https://team..example.com",
        "https://team.example.com.", "https://-team.example.com", "https://team-.example.com",
        "https://my_team.example.com", "https://team.example.42",
        f"https://{'x' * 64}.example.com", "https://" + ".".join(["a" * 63] * 4),
    ],
)
def test_workspace_rejects_noncanonical_or_sensitive_urls(monkeypatch, unsafe: str) -> None:
    monkeypatch.setenv(ENV, unsafe)
    assert _team_workspace(set()) == {}


def test_workspace_must_be_separate_from_personal_hosts(monkeypatch) -> None:
    monkeypatch.setenv(ENV, ORIGIN)
    assert _team_workspace({"team.example.com"}) == {}
    assert _team_workspace({"team.example.com:7777"}) == {}


def test_team_status_is_opt_in_and_authenticated(container: AppContainer, monkeypatch) -> None:
    monkeypatch.delenv(ENV, raising=False)
    token = container.auth.setup_admin("pilot", "isolated-test-only")
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(container, enable_scheduler=False)) as client:
        baseline = client.get(STATUS, headers=headers)
        assert baseline.status_code == 200
        assert "team" not in baseline.json()

        monkeypatch.setenv(ENV, ORIGIN + "/")
        assert client.get(STATUS).status_code == 401
        for path in ("/api/health", "/api/ready", "/api/version"):
            assert ORIGIN not in client.get(path).text

        # A caller cannot replace the configured origin with a query or header.
        response = client.get(
            STATUS,
            params={"workspace_url": "https://other.example.com"},
            headers={**headers, "X-Forwarded-Host": "other.example.com"},
        )
        assert response.status_code == 200
        assert response.json() == {**baseline.json(), "team": {"workspace_url": ORIGIN}}

        monkeypatch.setenv(ENV, ORIGIN + "/?token=secret")
        assert client.get(STATUS, headers=headers).json() == baseline.json()
