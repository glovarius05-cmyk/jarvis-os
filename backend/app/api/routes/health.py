"""Health, version, and system status routes."""

from __future__ import annotations

import os
import re

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from app import APP_VERSION
from app.api.deps import get_container
from app.container import AppContainer
from app.runtime.telemetry import get_correlation_context

router = APIRouter(tags=["health"])


def _check_readiness(container: AppContainer, *, include_details: bool = False) -> tuple[bool, dict]:
    checks: dict[str, dict] = {}
    ready = True

    try:
        brains = container.vaults.list_brains()
        checks["vault"] = {"ok": True, "brains_count": len(brains)} if include_details else {"ok": True}
    except Exception:  # noqa: BLE001
        checks["vault"] = {"ok": False, "error": "unavailable"}
        ready = False

    try:
        _ = container.sessions.list_sessions(brain="Brain Default")
        checks["database"] = {"ok": True, "fts_enabled": container.sessions.fts_enabled} if include_details else {"ok": True}
    except Exception:  # noqa: BLE001
        checks["database"] = {"ok": False, "error": "unavailable"}
        ready = False

    try:
        _ = container.approvals.list_pending()
        checks["approvals"] = {"ok": True}
    except Exception:  # noqa: BLE001
        checks["approvals"] = {"ok": False, "error": "unavailable"}
        ready = False

    try:
        _ = container.event_bus.list_dlq(limit=1)
        checks["event_bus"] = {"ok": True}
    except Exception:  # noqa: BLE001
        checks["event_bus"] = {"ok": False, "error": "unavailable"}
        ready = False

    try:
        _ = container.kanban.list_tasks(limit=1)
        checks["kanban"] = {"ok": True}
    except Exception:  # noqa: BLE001
        checks["kanban"] = {"ok": False, "error": "unavailable"}
        ready = False

    if include_details:
        checks["triggers"] = {"ok": True, "running": bool(getattr(container.integrations.triggers, "_running", False))}
    return ready, checks


def _release_identity() -> dict[str, str]:
    revision = os.environ.get("JARVIS_RELEASE_SHA", "").strip()
    return {"revision": revision} if re.fullmatch(r"[0-9a-f]{40}", revision) else {}


def _team_workspace(allowed_hosts: set[str]) -> dict[str, dict[str, str]]:
    """Advertise only the operator's canonical HTTPS origin, never an invite or token."""
    origin = os.getenv("JARVIS_TEAM_WORKSPACE_URL", "").removesuffix("/")
    if not origin.startswith("https://"):
        return {}
    host = origin[len("https://"):]
    if len(host) > 253 or host.endswith(".localhost"):
        return {}
    labels = host.split(".")
    if len(labels) < 2 or not re.fullmatch(r"[a-z]{2,63}", labels[-1]):
        return {}
    if any(
        label.startswith("xn--") or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in labels[:-1]
    ):
        return {}
    # A workspace is a separate origin, not another route on a personal Jarvis.
    if any(host == name.partition(":")[0] for name in allowed_hosts):
        return {}
    return {"team": {"workspace_url": origin}}


@router.get("/health")
@router.get("/api/health")
def health(container: AppContainer = Depends(get_container)) -> dict:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "fts_enabled": container.sessions.fts_enabled,
        **_release_identity(),
    }


@router.get("/ready")
@router.get("/api/ready")
def ready(response: Response, container: AppContainer = Depends(get_container)) -> dict:
    is_ready, checks = _check_readiness(container, include_details=False)
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if is_ready else "degraded",
        "version": APP_VERSION,
        "checks": checks,
    }


@router.get("/api/version")
def version() -> dict:
    return {"version": APP_VERSION, **_release_identity()}


@router.get("/api/system/status")
def system_status(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings.load_public()
    brains = container.vaults.list_brains()
    is_ready, checks = _check_readiness(container, include_details=True)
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
        **_team_workspace(container.allowed_hosts),
    }


@router.get("/api/system/diagnostics")
def system_diagnostics(container: AppContainer = Depends(get_container)) -> dict:
    """Authenticated deep observability metrics across queues, events, models, budget, and backups."""
    import time

    is_ready, checks = _check_readiness(container, include_details=True)
    tasks = container.kanban.list_tasks(limit=200)
    ready_tasks = [t for t in tasks if t.status == "ready"]
    running_tasks = [t for t in tasks if t.status == "running"]
    now = time.time()
    queue_latency_ms = round(
        max((now - t.created_at) * 1000.0 for t in ready_tasks), 2
    ) if ready_tasks else 0.0

    dlq_items = container.event_bus.list_dlq(limit=100)
    recent_events = container.event_bus.list_events(limit=200)
    event_counts = {
        "total_recent": len(recent_events),
        "delivered": sum(1 for e in recent_events if e.get("status") == "delivered"),
        "pending": sum(1 for e in recent_events if e.get("status") == "pending"),
        "failed": sum(1 for e in recent_events if e.get("status") == "failed"),
        "dlq": len(dlq_items),
    }

    obs = container.telemetry.get_observability_metrics()
    usage_summary = container.usage.summary(days=1)
    spend = container.usage.get_spend()
    limits = container.usage.get_extended_budget_limits()
    backups = container.backup.list_backups()

    return {
        "ok": is_ready,
        "version": APP_VERSION,
        "checks": checks,
        "correlation": get_correlation_context(),
        "queue": {
            "ready_depth": len(ready_tasks),
            "running_depth": len(running_tasks),
            "oldest_ready_latency_ms": queue_latency_ms,
        },
        "events": event_counts,
        "models": obs,
        "budget": {
            "usage_today": usage_summary.get("totals", {}),
            "spend": spend,
            "limits": limits,
            "alerts": container.usage.get_alerts(),
        },
        "backups": {
            "count": len(backups),
            "latest": backups[0] if backups else None,
        },
    }


class BackupCreatePayload(BaseModel):
    passphrase: str = ""
    keep_last: int | None = 7


class BackupRestorePayload(BaseModel):
    archive_name: str
    passphrase: str = ""
    dry_run: bool = True


@router.get("/api/system/backups")
def list_backups(container: AppContainer = Depends(get_container)) -> dict:
    backups = container.backup.list_backups()
    return {
        "ok": True,
        "backups": backups,
        "migration_history": container.backup.get_migration_history(),
    }


@router.post("/api/system/backup")
def create_backup(
    payload: BackupCreatePayload | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    p = payload or BackupCreatePayload()
    return container.backup.create_backup(passphrase=p.passphrase, keep_last=p.keep_last)


@router.post("/api/system/restore")
def restore_backup(
    payload: BackupRestorePayload,
    container: AppContainer = Depends(get_container),
) -> dict:
    backups = {b["name"]: b["path"] for b in container.backup.list_backups()}
    archive_path = backups.get(payload.archive_name)
    if not archive_path:
        raise HTTPException(status_code=404, detail="Backup archive not found")
    try:
        return container.backup.restore_backup(
            archive_path,
            passphrase=payload.passphrase,
            dry_run=payload.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
