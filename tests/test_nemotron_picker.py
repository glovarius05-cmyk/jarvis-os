import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.routes import models


def context(limited, ready):
    settings = {
        "model": {
            "nemotron_picker_only": limited, "main_provider": "openrouter",
            "main_model": models.NEMOTRON_FREE[1], "aux_provider": "codex-cli",
        },
        "local_llama": {},
        "secrets_configured": {"openrouter_api_key": ready},
    }
    providers = [
        {"id": "openrouter", "ready": ready, "models": ["legacy:free", *models.NEMOTRON_FREE], "default_model": "legacy:free"},
        {"id": "openai", "ready": True, "models": ["gpt"]},
        {"id": "codex-cli", "ready": True, "models": ["gpt-6-luna"]},
        {"id": "gemini-api", "ready": False, "models": ["gemini"]},
    ]
    return SimpleNamespace(
        settings=SimpleNamespace(load_public=lambda: settings),
        engine_router=SimpleNamespace(list_providers_status=AsyncMock(return_value=providers)),
    ), providers


@pytest.fixture(autouse=True)
def browser_stubs(monkeypatch):
    monkeypatch.setattr(models, "detect_browser_backend", lambda _: "http")
    monkeypatch.setattr(models, "get_browser_capabilities", lambda: {})


@pytest.mark.parametrize("catalog", [True, False])
def test_restricted_picker_filters_only_openrouter_and_preserves_other_providers(catalog):
    app, original = context(True, True)
    data = asyncio.run(models.list_providers(catalog, app))
    assert data["openrouter_nemotron_only"]
    assert data["providers"][0]["id"] == "openrouter"
    assert data["providers"][0]["default_model"] == models.NEMOTRON_FREE[1]
    assert tuple(data["providers"][0]["models"]) == (*models.NEMOTRON_FREE, "qwen/qwen3.8-flash")
    assert data["providers"][1:] == (original[1:] if catalog else original[1:3])
    assert original[0]["default_model"] == "legacy:free"
    assert data["model"]["aux_provider"] == "codex-cli"


def test_restricted_picker_does_not_hide_other_connected_providers_if_openrouter_is_offline():
    app, _ = context(True, False)
    data = asyncio.run(models.list_providers(False, app))
    assert [p["id"] for p in data["providers"]] == ["openai", "codex-cli"]
    assert not asyncio.run(models.list_providers(True, app))["providers"][0]["ready"]


def test_restriction_is_opt_in_for_other_installations():
    app, original = context(False, True)
    data = asyncio.run(models.list_providers(True, app))
    assert not data["openrouter_nemotron_only"]
    assert data["providers"] == original


def test_paid_qwen_can_be_selected_without_changing_the_free_list():
    app, _ = context(True, True)
    app.settings.load_public()["model"]["main_model"] = "qwen/qwen3.8-flash"
    provider = asyncio.run(models.list_providers(False, app))["providers"][0]
    assert provider["default_model"] == "qwen/qwen3.8-flash"
    assert tuple(m for m in provider["models"] if m.endswith(":free")) == models.NEMOTRON_FREE
