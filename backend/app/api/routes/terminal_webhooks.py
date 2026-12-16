"""Owner Code Terminal, Incoming Webhooks (POST /hooks/{id}), and CLI Channel routes."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.deps import get_container
from app.container import AppContainer
from app.hub.permissions import checked_chat_mode
from app.integrations.providers.bepaid import BePaidProvider
from app.runtime.terminal import run_fenced_command
from app.security.middleware import is_production_profile

router = APIRouter(tags=["terminal-webhooks-cli"])


class TerminalExecPayload(BaseModel):
    command: str = Field(..., min_length=1, max_length=2000)
    cwd: str = ""
    timeout_s: float = Field(default=30.0, ge=1.0, le=180.0)


class CreateWebhookPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    action: str = Field(default="kanban", pattern="^(kanban|chat)$")
    prompt_template: str = "Webhook event received:\n{{payload}}"
    owner_chat: str = ""
    mode: str = Field(default="suggest", pattern="^(suggest|auto|full)$")


class CliChatPayload(BaseModel):
    prompt: str = Field(..., min_length=1)
    peer_id: str = Field(default="local", max_length=64)
    mode: str = Field(default="suggest", pattern="^(suggest|auto|full)$")


# ---- Owner Terminal ----

@router.post("/api/terminal/exec")
async def terminal_exec(
    payload: TerminalExecPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    brain = container.settings.load_public()["active_brain"]
    target_cwd = Path(payload.cwd).expanduser().resolve() if payload.cwd.strip() else container.vaults.brain_path(brain)
    sandbox_cfg = container.settings.load().get("sandbox", {}) if hasattr(container.settings, "load") else {}
    sandbox_mode = str(sandbox_cfg.get("mode") or "local").lower()
    if is_production_profile() and sandbox_mode != "docker":
        raise HTTPException(
            status_code=403,
            detail="Unisolated local shell execution is disabled in production profile; configure Docker sandbox.",
        )
    try:
        res = await run_fenced_command(
            payload.command,
            cwd=target_cwd,
            timeout_s=payload.timeout_s,
            extra_secrets=[container.hub.hub_token()],
            sandbox_mode=sandbox_mode,
            docker_image=str(sandbox_cfg.get("docker_image") or "python:3.12-slim"),
            docker_network=str(sandbox_cfg.get("network") or "none"),
            memory_limit=str(sandbox_cfg.get("memory_limit") or "512m"),
            cpus=str(sandbox_cfg.get("cpus") or "1.0"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return res.to_dict()


# ---- CLI Channel ----

@router.post("/api/chat/cli")
async def cli_chat(
    payload: CliChatPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    try:
        mode = checked_chat_mode(payload.mode)
    except ValueError as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    return await container.turn_shell.handle_message(
        channel="cli",
        peer_id=payload.peer_id,
        text=payload.prompt,
        run_mode=mode,
    )


# ---- Webhooks management + trigger ----

@router.get("/api/webhooks")
def list_webhooks(container: AppContainer = Depends(get_container)) -> dict:
    return {"webhooks": container.webhooks.list_hooks()}


@router.post("/api/webhooks")
def create_webhook(
    payload: CreateWebhookPayload,
    container: AppContainer = Depends(get_container),
) -> dict:
    brain = container.settings.load_public()["active_brain"]
    try:
        return container.webhooks.create_hook(
            name=payload.name,
            brain=brain,
            action=payload.action,
            prompt_template=payload.prompt_template,
            owner_chat=payload.owner_chat,
            mode=payload.mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/webhooks/{hook_id}")
def delete_webhook(hook_id: str, container: AppContainer = Depends(get_container)) -> dict:
    if not container.webhooks.delete_hook(hook_id):
        raise HTTPException(status_code=404, detail="Webhook not found")
    return {"ok": True}


@router.post("/hooks/{hook_id}")
async def trigger_webhook(
    hook_id: str,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    token = (request.headers.get("x-webhook-token") or "").strip()
    if not token:
        auth_h = request.headers.get("authorization") or ""
        if auth_h.startswith("Bearer "):
            token = auth_h[7:].strip()

    hook = container.webhooks.verify_and_touch(hook_id, token)
    if hook is None:
        raise HTTPException(status_code=401, detail="Invalid webhook token or unknown webhook")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 262_144:
            raise HTTPException(status_code=413, detail="Webhook payload too large (max 256 KiB)")
        body.extend(chunk)
    try:
        event = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        raise HTTPException(400, detail="Expected a JSON event object") from None
    if not isinstance(event, dict):
        raise HTTPException(400, detail="Expected a JSON event object")

    # Only allow a bounded, inert summary. No prompt interpolation, chat, notifications
    # or executor (even for legacy hooks originally configured for chat/full).
    summary = {}
    for key in ("event", "type", "status", "tag", "reference"):
        if key not in event:
            continue
        value = event[key]
        if not isinstance(value, str) or not re.fullmatch(r"[\w .:+\-]{1,100}", value):
            raise HTTPException(400, detail=f"Invalid webhook field: {key}")
        summary[key] = value
    if not summary:
        raise HTTPException(400, detail="Expected event, type, status, tag or reference")
    event_id = event.get("event_id")
    if event_id is None:
        # Older senders without IDs can only deduplicate identical event content.
        canonical = json.dumps(event, sort_keys=True, separators=(",", ":"))
        key = "digest:" + hashlib.sha256(canonical.encode()).hexdigest()
    elif isinstance(event_id, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", event_id):
        key = "id:" + event_id
    else:
        raise HTTPException(400, detail="Invalid event_id")
    task, duplicate = container.kanban.create_manual_task(
        brain=str(hook["brain"]),
        title=f"Webhook: {hook['name']}",
        description="Внешнее событие. Только для ручной проверки.\n" + json.dumps(summary, ensure_ascii=False),
        source_key=f"webhook:{hook_id}:{key}",
    )
    return {"ok": True, "action": "kanban", "task_id": task.id, "review_only": True, "duplicate": duplicate}


@router.post("/hooks/bepaid/{account_id}")
async def bepaid_notification(
    account_id: str, request: Request, container: AppContainer = Depends(get_container),
) -> dict[str, bool]:
    account = container.integrations.storage.get_account(account_id)
    provider = container.integrations.registry.get_provider("bepaid")
    if account is None or account.provider_id != "bepaid" or not isinstance(provider, BePaidProvider):
        raise HTTPException(status_code=404, detail="Unknown bePaid account.")
    credentials = container.integrations.storage.get_credentials(account.id)
    if not credentials or not credentials.get("access_token"):
        raise HTTPException(status_code=401, detail="Invalid bePaid notification.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 131072:
            raise HTTPException(status_code=413, detail="Notification too large.")
        body.extend(chunk)
    if not provider.apply_webhook(credentials, bytes(body), request.headers.get("authorization", ""),
                                  request.headers.get("content-signature", "")):
        raise HTTPException(status_code=401, detail="Invalid bePaid notification.")
    return {"ok": True}
