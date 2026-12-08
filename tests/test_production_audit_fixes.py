"""Regression tests for confirmed Critical & High findings from the Production Readiness Audit."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.hub.builtin_tools import build_builtin_tools
from app.hub.shaper import ToolResultStore
from app.main import create_app


def test_nested_integration_client_secret_encrypted_and_scrubbed(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    secret_val = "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"
    with TestClient(app) as client:
        r_save = client.post(
            "/api/integrations/config/google",
            json={"client_id": "cid-123", "client_secret": secret_val},
        )
        assert r_save.status_code == 200

        r_pub = client.get("/api/settings")
        assert r_pub.status_code == 200
        pub_data = r_pub.json()
        assert secret_val not in json.dumps(pub_data)
        google_pub = pub_data["integrations"]["google"]
        assert "client_secret" not in google_pub
        assert google_pub["has_secret"] is True

    raw_on_disk = (tmp_path / "state" / "settings.json").read_text(encoding="utf-8")
    assert secret_val not in raw_on_disk
    assert "enc:" in raw_on_disk
    assert ctr.settings.load()["integrations"]["google"]["client_secret"] == secret_val


def test_oauth_callbacks_escape_xss_payloads(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    xss_payload = "<script>alert('xss')</script>"
    with TestClient(app) as client:
        r1 = client.get(
            "/api/integrations/oauth/callback/google",
            params={"error": xss_payload},
        )
        assert r1.status_code == 400
        assert "<script>alert" not in r1.text
        assert "&lt;script&gt;" in r1.text

        r2 = client.get(
            "/api/hub/agensi/callback",
            params={"error": xss_payload},
        )
        assert r2.status_code == 400
        assert "<script>alert" not in r2.text
        assert "&lt;script&gt;" in r2.text


@pytest.mark.asyncio
async def test_web_fetch_blocks_redirect_to_loopback_before_connect(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    requested_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:7777/internal-secret"})

    tools = build_builtin_tools(
        vaults=ctr.vaults,
        result_store=ToolResultStore(tmp_path / "results.sqlite3", ctr.secrets),
        list_connections_fn=lambda: [],
        http_transport=httpx.MockTransport(_handler),
    )
    web_fetch = next(t for t in tools if t.name == "web_fetch")

    res = await web_fetch.handler({"url": "https://93.184.216.34/start"}, "Brain Default")
    assert res.startswith("ERROR: Redirect blocked:")
    assert requested_urls == ["https://93.184.216.34/start"]


def test_configure_git_remote_blocks_unsafe_schemes_and_options(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    for bad_url in (
        "ext::sh -c touch/tmp/pwned",
        "file:///etc/passwd",
        "--upload-pack=evil",
    ):
        with pytest.raises(ValueError, match="Unsupported or unsafe Git remote URL"):
            ctr.vaults.configure_git_remote("Brain Default", bad_url)

    status = ctr.vaults.configure_git_remote("Brain Default", "https://github.com/example/vault.git")
    assert status["configured"] is True


def test_webhook_and_stt_payload_limits_return_413(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        hk = ctr.webhooks.create_hook(name="test-hook", brain="Brain Default")
        oversized_webhook = b"x" * (270 * 1024)
        r_hook = client.post(
            f"/hooks/{hk['id']}",
            content=oversized_webhook,
            headers={"X-Webhook-Token": hk["token"]},
        )
        assert r_hook.status_code == 413

        r_integ_hook = client.post(
            "/api/integrations/webhooks/slack",
            content=oversized_webhook,
        )
        assert r_integ_hook.status_code == 413

        oversized_b64 = "A" * (36 * 1024 * 1024)
        r_stt = client.post(
            "/api/voice/stt-base64",
            json={"audio_base64": oversized_b64, "filename": "big.m4a"},
        )
        assert r_stt.status_code == 413


def test_api_ready_exempt_and_login_rate_limit_uses_trusted_proxy_xff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_ENV", "production")
    monkeypatch.setenv("JARVIS_TRUSTED_PROXIES", "testclient,127.0.0.1")
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    ctr.auth.setup_admin("owner", "StrongPass123!")
    app = create_app(ctr, enable_scheduler=False)

    with TestClient(app) as client:
        assert client.get("/api/ready").status_code == 200

        # Exhaust rate limit from attacker IP
        for _ in range(8):
            r_bad = client.post(
                "/api/auth/login",
                json={"username": "owner", "password": "wrong-password"},
                headers={"X-Forwarded-For": "203.0.113.50"},
            )
            assert r_bad.status_code == 401

        r_locked = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "StrongPass123!"},
            headers={"X-Forwarded-For": "203.0.113.50"},
        )
        assert r_locked.status_code == 401
        assert "Too many failed login attempts" in r_locked.json()["detail"]

        # Legitimate owner from a different IP behind the same reverse proxy is NOT locked out
        r_ok = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "StrongPass123!"},
            headers={"X-Forwarded-For": "198.51.100.10"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["ok"] is True
