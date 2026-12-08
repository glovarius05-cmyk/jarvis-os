"""Provider discovery and local Llama probing endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_container
from app.container import AppContainer
from app.hub.browser_agent import detect_browser_backend, get_browser_capabilities

router = APIRouter(prefix="/api/models", tags=["models"])


class TestLocalPayload(BaseModel):
    base_url: str = "http://127.0.0.1:11434/v1"


NEMOTRON_FREE = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
)


@router.get("/providers")
async def list_providers(catalog: bool = False, container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings.load_public()
    model_cfg = settings["model"]
    limited = model_cfg.get("nemotron_picker_only") is True
    if limited:
        ready = bool(settings["secrets_configured"].get("openrouter_api_key"))
        preferred = model_cfg.get("main_model")
        models = [{
            "id": "openrouter",
            "label": "OpenRouter (Free models)",
            "kind": "api",
            "ready": ready,
            "detail": "API key configured" if ready else "API key missing",
            "default_model": preferred if preferred in NEMOTRON_FREE else NEMOTRON_FREE[0],
            "models": list(NEMOTRON_FREE),
            "phase2_cli": False,
        }] if ready or catalog else []
    else:
        providers = await container.engine_router.list_providers_status()
        models = providers if catalog else [p for p in providers if p["ready"] and p["models"]]
    browser_cfg = settings.get("browser") if isinstance(settings.get("browser"), dict) else {}
    engine_pref = str(browser_cfg.get("engine") or "auto")
    return {
        "providers": models,
        "nemotron_picker_only": limited,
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
