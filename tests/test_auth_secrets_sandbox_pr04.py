"""Tests for PR-04: Auth, Secret Management, Redaction, WebSocket Origin, and Production Sandbox."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.brain.vault import VaultPathError, safe_resolve
from app.container import AppContainer
from app.main import create_app
from app.security.auth import AuthManager
from app.security.redaction import redact_payload, redact_text
from app.security.secrets import SecretStore


def test_session_tokens_stored_hashed_and_revokable(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    auth = AuthManager(state_dir, force_login=True)
    token = auth.setup_admin("admin", "StrongPass123!")

    raw_sessions = json.loads((state_dir / ".sessions.json").read_text(encoding="utf-8"))
    assert token not in raw_sessions
    assert any(k.startswith("sha256:") for k in raw_sessions)
    assert auth.validate_session(token) == "admin"

    assert auth.revoke_all_sessions() == 1
    assert auth.validate_session(token) is None


def test_production_profile_enforces_login_and_blocks_unisolated_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_ENV", "production")
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
    )
    assert ctr.auth.login_required() is True

    token = ctr.auth.setup_admin("owner", "ProdSecret99!")
    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        # Unauthenticated request to /api/terminal/exec must fail with 401
        r_unauth = client.post("/api/terminal/exec", json={"command": "echo hi"})
        assert r_unauth.status_code == 401

        # Authenticated request in production without Docker sandbox must fail with 403
        r_exec = client.post(
            "/api/terminal/exec",
            json={"command": "echo hi"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_exec.status_code == 403
        assert "production" in r_exec.json()["detail"].lower()


def test_secret_store_key_rotation_and_reencrypt(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "state")
    enc1 = store.encrypt("super-secret-api-key")
    assert store.decrypt(enc1) == "super-secret-api-key"

    store.rotate_key()
    # Old ciphertext still decrypts via .secret_key.prev
    assert store.decrypt(enc1) == "super-secret-api-key"

    enc2 = store.reencrypt(enc1)
    assert enc2 != enc1
    assert store.decrypt(enc2) == "super-secret-api-key"


def test_centralized_redaction_nested_and_urls() -> None:
    payload = {
        "user": "alice",
        "auth": {"raw": "secret"},
        "metadata": {
            "access_token": "tok_1234567890",
            "refresh_token": "ref_0987654321",
            "nested": [{"api_key": "secret-val"}, {"note": "Bearer abcdefghijklmnop"}],
        },
        "url": "https://user:myPass@example.com/hook?token=xyz123&ok=1",
    }
    redacted = redact_payload(payload)
    assert redacted["user"] == "alice"
    assert redacted["auth"] == "[REDACTED]"
    assert redacted["metadata"]["access_token"] == "[REDACTED]"
    assert redacted["metadata"]["refresh_token"] == "[REDACTED]"
    assert redacted["metadata"]["nested"][0]["api_key"] == "[REDACTED]"
    assert redacted["metadata"]["nested"][1]["note"] == "[REDACTED]"
    assert "myPass" not in redacted["url"]
    assert "xyz123" not in redacted["url"]
    assert "ok=1" in redacted["url"]
    assert "[REDACTED]" in redact_text("sk-or-abcdef1234567890abcdef")


def test_websocket_origin_validation_blocks_cross_origin(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(
                "/ws/chat",
                headers={"Origin": "https://evil-attacker.example"},
            ):
                pass
        assert exc_info.value.code == 4403


def test_safe_resolve_blocks_symlink_escape(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("top secret", encoding="utf-8")
    link = vault / "leak.md"
    link.symlink_to(outside)

    with pytest.raises(VaultPathError):
        safe_resolve(vault, "leak.md")


def test_secret_store_edge_cases_and_dict_fields(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    store = SecretStore(state_dir)

    assert store.encrypt("") == ""
    assert store.decrypt("") == ""
    assert store.encrypt("enc:already-encrypted") == "enc:already-encrypted"
    assert store.decrypt("plaintext-legacy") == "plaintext-legacy"

    # Re-encrypting plaintext/empty encrypts it
    enc_plain = store.reencrypt("from-plain")
    assert enc_plain.startswith("enc:")
    assert store.decrypt(enc_plain) == "from-plain"

    # Invalid ciphertext raises ValueError
    with pytest.raises(ValueError, match="Failed to decrypt"):
        store.decrypt("enc:not-a-valid-fernet-token")
    with pytest.raises(ValueError, match="Failed to rotate"):
        store.reencrypt("enc:not-a-valid-fernet-token")

    # Dict field helpers preserve non-secret fields and empty values
    cfg = {"api_key": "my-api-key", "empty": "", "count": 3}
    enc_cfg = store.encrypt_dict_fields(cfg, {"api_key", "empty", "missing"})
    assert enc_cfg["api_key"].startswith("enc:")
    assert enc_cfg["empty"] == ""
    assert enc_cfg["count"] == 3
    dec_cfg = store.decrypt_dict_fields(enc_cfg, {"api_key", "empty", "missing"})
    assert dec_cfg == cfg

    # Fresh SecretStore reloads .secret_key and .secret_key.prev from disk
    store.rotate_key()
    reloaded = SecretStore(state_dir)
    assert reloaded.decrypt(enc_plain) == "from-plain"


def test_redaction_extra_secrets_tuples_primitives_and_depth() -> None:
    text = redact_text("token=my-custom-secret-val and short=abc", extra_secrets=["my-custom-secret-val", "abc"])
    assert "my-custom-secret-val" not in text
    assert "[REDACTED]" in text
    assert "short=abc" in text

    assert redact_payload(("Bearer abcdefghijklmnop", 42, None)) == ("[REDACTED]", 42, None)

    deep: dict[str, object] = {"leaf": "ok"}
    for _ in range(14):
        deep = {"nest": deep}
    redacted_deep = redact_payload(deep)
    cur: object = redacted_deep
    for _ in range(13):
        assert isinstance(cur, dict)
        cur = cur["nest"]
    assert cur == "[REDACTED_DEPTH]"

