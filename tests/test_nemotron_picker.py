import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.routes import models


def context(limited, ready):
    settings = {
        "model": {"nemotron_picker_only": limited, "main_model": models.NEMOTRON_FREE[1], "aux_provider": "codex-cli"},
        "local_llama": {},
        "secrets_configured": {"openrouter_api_key": ready},
    }
    return SimpleNamespace(
        settings=SimpleNamespace(load_public=lambda: settings),
        engine_router=SimpleNamespace(list_providers_status=AsyncMock(return_value=[
            {"id": "openai", "ready": True, "models": ["gpt"]},
            {"id": "gemini", "ready": False, "models": ["gemini"]},
        ])),
    )


@pytest.mark.parametrize("catalog", [True, False])
def test_restricted_picker_exposes_exact_free_models_without_changing_background_settings(monkeypatch, catalog):
    monkeypatch.setattr(models, "detect_browser_backend", lambda _: "http")
    monkeypatch.setattr(models, "get_browser_capabilities", lambda: {})
    app = context(True, True)
    data = asyncio.run(models.list_providers(catalog, app))
    assert data["nemotron_picker_only"]
    assert len(data["providers"]) == 1
    assert data["providers"][0]["id"] == "openrouter"
    assert data["providers"][0]["default_model"] == models.NEMOTRON_FREE[1]
    assert tuple(data["providers"][0]["models"]) == models.NEMOTRON_FREE
    assert data["model"]["aux_provider"] == "codex-cli"
    app.engine_router.list_providers_status.assert_not_called()


def test_restricted_picker_keeps_key_setup_available_and_never_uses_other_providers(monkeypatch):
    monkeypatch.setattr(models, "detect_browser_backend", lambda _: "http")
    monkeypatch.setattr(models, "get_browser_capabilities", lambda: {})
    app = context(True, False)
    assert asyncio.run(models.list_providers(False, app))["providers"] == []
    assert not asyncio.run(models.list_providers(True, app))["providers"][0]["ready"]


def test_restriction_is_opt_in_for_other_installations(monkeypatch):
    monkeypatch.setattr(models, "detect_browser_backend", lambda _: "http")
    monkeypatch.setattr(models, "get_browser_capabilities", lambda: {})
    app = context(False, True)
    assert [x["id"] for x in asyncio.run(models.list_providers(True, app))["providers"]] == ["openai", "gemini"]
    assert [x["id"] for x in asyncio.run(models.list_providers(False, app))["providers"]] == ["openai"]
