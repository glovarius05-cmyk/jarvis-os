"""Contract & security checks for PR-14: Mobile Stability (cleartext disabled by default, SecureStore, no hardcoded IP)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_mobile_cleartext_disabled_by_default() -> None:
    plugin = (ROOT / "mobile" / "plugins" / "withCleartextTraffic.js").read_text(encoding="utf-8")
    assert 'process.env.JARVIS_ALLOW_CLEARTEXT === "1"' in plugin
    assert 'allowCleartext ? "true" : "false"' in plugin


def test_mobile_uses_secure_store_and_no_hardcoded_public_ip() -> None:
    creds = (ROOT / "mobile" / "src" / "storage" / "credentials.ts").read_text(encoding="utf-8")
    assert "expo-secure-store" in creds
    setup = (ROOT / "mobile" / "src" / "screens" / "ServerSetupScreen.tsx").read_text(encoding="utf-8")
    assert "202.71.13.37" not in setup
    client = (ROOT / "mobile" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "onUnauthorized" in client
    assert "isCleartextRemoteUrl" in client
