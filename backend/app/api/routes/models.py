"""Provider discovery and local Llama probing endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_container
from app.container import AppContainer
from app.engines.router import OPENROUTER_QWEN_FLASH
from app.hub.browser_agent import detect_browser_backend, get_browser_capabilities

router = APIRouter(prefix="/api/models", tags=["models"])


class TestLocalPayload(BaseModel):
    base_url: str = "http://127.0.0.1:11434/v1"


NEMOTRON_FREE = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
)

OPENROUTER_PICKER_MODELS = (*NEMOTRON_FREE, OPENROUTER_QWEN_FLASH)


@router.get("/providers")
async def list_providers(catalog: bool = False, container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings.load_public()
    model_cfg = settings["model"]
    limited = model_cfg.get("nemotron_picker_only") is True
    providers = await container.engine_router.list_providers_status()
    if limited:
        providers = [
            {
                **p,
                "models": list(OPENROUTER_PICKER_MODELS),
                "default_model": (
                    model_cfg.get("main_model")
                    if model_cfg.get("main_provider") == "openrouter" and model_cfg.get("main_model") in OPENROUTER_PICKER_MODELS
                    else NEMOTRON_FREE[0]
                ),
            } if p["id"] == "openrouter" else p
            for p in providers
        ]
    models = providers if catalog else [p for p in providers if p["ready"] and p["models"]]
    browser_cfg = settings.get("browser") if isinstance(settings.get("browser"), dict) else {}
    engine_pref = str(browser_cfg.get("engine") or "auto")
    return {
        "providers": models,
        "openrouter_nemotron_only": limited,
        "model": model_cfg,
        "local_llama": settings["local_llama"],
        "secrets_configured": settings["secrets_configured"],
        "browser": {
            "engine": engine_pref,
            "active": detect_browser_backend(engine_pref),
            "available": get_browser_capabilities(),
        },
    }


@router.post("/test-local")
async def test_local_llama(
    payload: TestLocalPayload,
    container: AppContainer = Depends(get_container),
) -> dict:
    ok, models, error = await container.engine_router.discover_local_models(payload.base_url)
    return {
        "ok": ok,
        "base_url": payload.base_url,
        "models": models,
        "error": error,
    }
