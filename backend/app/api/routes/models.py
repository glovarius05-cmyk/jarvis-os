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


@router.get("/providers")
async def list_providers(catalog: bool = False, container: AppContainer = Depends(get_container)) -> dict:
    providers = await container.engine_router.list_providers_status()
    settings = container.settings.load_public()
    browser_cfg = settings.get("browser") if isinstance(settings.get("browser"), dict) else {}
    engine_pref = str(browser_cfg.get("engine") or "auto")
    return {
        "providers": providers if catalog else [p for p in providers if p["ready"] and p["models"]],
        "model": settings["model"],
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
