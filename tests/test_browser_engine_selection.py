"""Tests for browser automation engine selection in Settings, Models API, and browser_agent."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.container import AppContainer
from app.hub import browser_agent
from app.main import create_app


def test_models_providers_exposes_browser_engine_and_settings_validation(tmp_path: Path) -> None:
    ctr = AppContainer.build(
        state_dir=tmp_path / "state",
        brains_dir=tmp_path / "brains",
        force_login=False,
    )
    app = create_app(ctr, enable_scheduler=False)

    with TestClient(app) as client:
        r_init = client.get("/api/models/providers")
        assert r_init.status_code == 200
        browser_info = r_init.json()["browser"]
        assert browser_info["engine"] == "auto"
        assert browser_info["available"]["http"] is True

        r_bad = client.patch("/api/settings", json={"updates": {"browser": {"engine": "unknown_engine"}}})
        assert r_bad.status_code == 400

        r_ok = client.patch("/api/settings", json={"updates": {"browser": {"engine": "playwright"}}})
        assert r_ok.status_code == 200
        assert r_ok.json()["browser"]["engine"] == "playwright"

        r_after = client.get("/api/models/providers")
        assert r_after.status_code == 200
        assert r_after.json()["browser"]["engine"] == "playwright"


@pytest.mark.asyncio
async def test_run_browser_task_respects_selected_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        browser_agent,
        "get_browser_capabilities",
        lambda: {"browser_use": True, "playwright": False, "http": True},
    )

    # Explicitly selecting Playwright when missing returns a clear install error
    res_missing = await browser_agent.run_browser_task(
        task="Check page",
        url="https://93.184.216.34/",
        settings={"browser": {"engine": "playwright"}},
    )
    assert res_missing["ok"] is False
    assert res_missing["backend"] == "playwright"
    assert "not installed" in res_missing["error"].lower()

    # Explicitly selecting HTTP bypasses browser_use even when available
    class _FakePage:
        url = "https://93.184.216.34/"
        title = "Example"
        content_markdown = "Hello"

    async def _fake_fetch(_url: str):
        return _FakePage()

    monkeypatch.setattr(browser_agent, "fetch_and_extract_webpage", _fake_fetch)
    res_http = await browser_agent.run_browser_task(
        task="Read page",
        url="https://93.184.216.34/",
        settings={"browser": {"engine": "http"}},
    )
    assert res_http["ok"] is True
    assert res_http["backend"] == "http"
