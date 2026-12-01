"""Health, version, and system status routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app import APP_VERSION
from app.api.deps import get_container
from app.container import AppContainer

router = APIRouter(tags=["health"])


def _check_readiness(container: AppContainer) -> tuple[bool, dict]:
    checks: dict[str, dict] = {}
    ready = True

    try:
        brains = container.vaults.list_brains()
        checks["vault"] = {"ok": True, "brains_count": len(brains)}
    except Exception as exc:  # noqa: BLE001
        checks["vault"] = {"ok": False, "error": str(exc)}
        ready = False

    try:
        _ = container.sessions.list_sessions(brain="Brain Default")
        checks["database"] = {"ok": True, "fts_enabled": container.sessions.fts_enabled}
    except Exception as exc:  # noqa: BLE001
        checks["database"] = {"ok": False, "error": str(exc)}
        ready = False

    checks["triggers"] = {"ok": True, "running": bool(getattr(container.integrations.triggers, "_running", False))}
    return ready, checks


@router.get("/health")
@router.get("/api/health")
def health(container: AppContainer = Depends(get_container)) -> dict:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "fts_enabled": container.sessions.fts_enabled,
    }


@router.get("/ready")
@router.get("/api/ready")
def ready(response: Response, container: AppContainer = Depends(get_container)) -> dict:
    is_ready, checks = _check_readiness(container)
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if is_ready else "degraded",
        "version": APP_VERSION,
        "checks": checks,
    }


@router.get("/api/version")
def version() -> dict:
    return {"version": APP_VERSION}


@router.get("/api/system/status")
def system_status(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings.load_public()
    brains = container.vaults.list_brains()
    is_ready, checks = _check_readiness(container)
    return {
        "version": APP_VERSION,
        "ready": is_ready,
        "checks": checks,
        "active_brain": settings["active_brain"],
        "brains_count": len(brains),
        "fts_enabled": container.sessions.fts_enabled,
        "model": settings["model"],
        "local_llama": settings["local_llama"],
        "cli_providers": settings["cli_providers"],
        "secrets_configured": settings["secrets_configured"],
    }
