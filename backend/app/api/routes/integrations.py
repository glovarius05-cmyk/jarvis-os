"""FastAPI routes for Jarvis Integration Engine (Self-Hosted Composio Alternative)."""

from __future__ import annotations

import html
import json
import os
from urllib.parse import quote, urlsplit
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import get_container
from app.container import AppContainer
from app.security.redaction import redact_text
from app.integrations.providers.spotify import SpotifyAPIError, SpotifyProvider
from app.security.auth import extract_request_session_token

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


class ConnectAccountPayload(BaseModel):
    provider_id: str = Field(..., min_length=1)
    redirect_uri: str = ""
    account_name: str = ""
    custom_scopes: list[str] = Field(default_factory=list)


class SaveProviderConfigPayload(BaseModel):
    client_id: str = Field(default="", max_length=500)
    client_secret: str = Field(default="", max_length=500)
    config_id: str = Field(default="", max_length=500)


class ConnectApiKeyPayload(BaseModel):
    provider_id: str = Field(..., min_length=1)
    api_key: str = Field(default="", max_length=2000)
    account_name: str = ""
    extra: dict[str, Any] = Field(default_factory=dict)


class SearchToolsPayload(BaseModel):
    query: str = Field(..., min_length=1)
    category: str = ""


class ExecuteToolPayload(BaseModel):
    action_id: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    account_id: str | None = None
    session_id: str = "default"
    brain: str | None = None


def _require_whatsapp_contacts_session(request: Request, container: AppContainer = Depends(get_container)) -> None:
    token = extract_request_session_token(request.headers, request.cookies)
    if not container.auth.validate_session(token):
        raise HTTPException(status_code=401, detail="Authentication required for WhatsApp contacts")


class WhatsAppContactPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=1, max_length=28)


@router.get("/whatsapp/contacts", dependencies=[Depends(_require_whatsapp_contacts_session)])
def list_whatsapp_contacts(container: AppContainer = Depends(get_container)) -> JSONResponse:
    return JSONResponse(
        {"contacts": container.integrations.storage.list_whatsapp_contacts()},
        headers={"Cache-Control": "no-store"},
    )


def _save_whatsapp_contact(body: WhatsAppContactPayload, container: AppContainer, contact_id: str | None) -> JSONResponse:
    try:
        saved = container.integrations.storage.save_whatsapp_contact(body.name, body.phone, contact_id=contact_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except KeyError:
        raise HTTPException(status_code=404, detail="Контакт не найден.") from None
    return JSONResponse(saved, status_code=201 if contact_id is None else 200, headers={"Cache-Control": "no-store"})


@router.post("/whatsapp/contacts", status_code=201, dependencies=[Depends(_require_whatsapp_contacts_session)])
def add_whatsapp_contact(body: WhatsAppContactPayload, container: AppContainer = Depends(get_container)) -> JSONResponse:
    return _save_whatsapp_contact(body, container, None)


@router.put("/whatsapp/contacts/{contact_id}", dependencies=[Depends(_require_whatsapp_contacts_session)])
def update_whatsapp_contact(
    contact_id: str, body: WhatsAppContactPayload, container: AppContainer = Depends(get_container),
) -> JSONResponse:
    return _save_whatsapp_contact(body, container, contact_id)


@router.delete("/whatsapp/contacts/{contact_id}", dependencies=[Depends(_require_whatsapp_contacts_session)])
def delete_whatsapp_contact(contact_id: str, container: AppContainer = Depends(get_container)) -> dict[str, bool]:
    if not container.integrations.storage.delete_whatsapp_contact(contact_id):
        raise HTTPException(status_code=404, detail="Контакт не найден.")
    return {"ok": True}


class SpotifyCatalogPayload(BaseModel):
    query: str = Field(..., min_length=1, max_length=120)


@router.post("/media/spotify/search")
async def spotify_catalog(payload: SpotifyCatalogPayload, container: AppContainer = Depends(get_container)):
    """Catalogue for authenticated UI, with official search if unavailable."""
    query = payload.query.strip()
    if not query or any(ord(char) < 32 for char in payload.query):
        raise HTTPException(status_code=422, detail="invalid_query")
    provider = container.integrations.registry.get_provider("spotify")
    try:
        if not isinstance(provider, SpotifyProvider):
            raise SpotifyAPIError(503, "not_configured")
        return {"tracks": await provider.search_catalog(container.settings.load(), query)}
    except SpotifyAPIError as exc:
        if exc.status not in {403, 429, 502, 503}:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from None
        return {"tracks": [], "search_in_spotify": True,
                "fallback_url": "https://open.spotify.com/search/" + quote(query, safe="")}


@router.get("/catalog")
def get_integrations_catalog(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    """List all supported integration providers with connection state and available tool counts."""
    catalog = container.integrations.get_catalog()
    return {"catalog": catalog, "total": len(catalog)}


@router.get("/accounts")
def list_connected_accounts(
    provider_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """List all connected accounts or filter by specific provider."""
    accounts = container.integrations.list_accounts(provider_id=provider_id)
    return {"accounts": accounts, "total": len(accounts)}


@router.get("/accounts/{account_id}")
def get_account_details(
    account_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    account = container.integrations.get_account(account_id)
    if not account:
        raise HTTPException(status_code=404, detail=f"Account '{account_id}' not found")
    return {"account": account}


@router.get("/config/{provider_id}")
def get_provider_config(
    provider_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Return whether OAuth credentials are configured for this provider, without revealing secrets."""
    settings = container.settings.load() if container.settings else {}
    provider = container.integrations.registry.get_provider(provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail=f"Provider '{provider_id}' not found")

    is_google = provider_id in ("gmail", "google_calendar", "google_drive", "google_sheets", "youtube")
    oauth_cfg = provider.get_oauth_config(settings)
    has_existing_token = False
    if provider_id == "telegram":
        has_existing_token = bool(
            str(settings.get("telegram_bot_token") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
        )
    return {
        "provider_id": provider_id,
        "auth_type": provider.meta.auth_type.value,
        "group": "google" if is_google else provider_id,
        "client_id": oauth_cfg.client_id,
        "config_id": str(oauth_cfg.extra_auth_params.get("config_id") or ""),
        "has_secret": provider.catalog_configured(settings) if isinstance(provider, SpotifyProvider) else bool(oauth_cfg.client_secret),
        "has_existing_token": has_existing_token,
        "is_ready": bool(oauth_cfg.client_id) if provider.meta.auth_type.value == "oauth2" else True,
    }


@router.post("/config/{provider_id}")
def save_provider_config(
    provider_id: str,
    payload: SaveProviderConfigPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Save OAuth client_id and client_secret for this provider into encrypted settings."""
    cid = payload.client_id.strip()
    csec = payload.client_secret.strip()
    cfg_id = payload.config_id.strip()
    if "config_id=" in cfg_id:
        import re
        m = re.search(r"config_id=([0-9]+)", cfg_id)
        if m:
            cfg_id = m.group(1)

    if provider_id == "spotify":
        # The old server only encrypts declared top-level secret fields.
        # Never copy this credential into the generic nested config.
        update = {k: v for k, v in {"spotify_client_id": cid, "spotify_client_secret": csec}.items() if v}
        if update:
            container.settings.update(update)
        return {"ok": True, "message": "Ключи Spotify сохранены в Jarvis OS."}

    is_google = provider_id in ("gmail", "google_calendar", "google_drive", "google_sheets", "youtube")
    updates: dict[str, Any] = {}

    if is_google:
        if cid:
            updates["google_client_id"] = cid
        if csec:
            updates["google_client_secret"] = csec
    else:
        sec_field = f"{provider_id}_client_secret"
        id_field = f"{provider_id}_client_id"
        if cid:
            updates[id_field] = cid
        if csec:
            updates[sec_field] = csec

    group = "google" if is_google else provider_id
    current_settings = container.settings.load() if container.settings else {}
    current_integ = dict(current_settings.get("integrations", {}))
    group_cfg = dict(current_integ.get(group, {}))
    if cid:
        group_cfg["client_id"] = cid
    if csec:
        group_cfg["client_secret"] = csec
    if cfg_id:
        group_cfg["config_id"] = cfg_id
    current_integ[group] = group_cfg
    updates["integrations"] = current_integ

    container.settings.update(updates)
    return {"ok": True, "message": f"Ключи для {provider_id} успешно сохранены в зашифрованном хранилище Jarvis OS."}


@router.post("/accounts/connect-key")
async def connect_api_key_account(
    payload: ConnectApiKeyPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Connect an API-key / Bot-token provider directly without OAuth."""
    try:
        return await container.integrations.connect_api_key(
            provider_id=payload.provider_id,
            api_key=payload.api_key,
            account_name=payload.account_name,
            extra=payload.extra or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def spotify_redirect_uri() -> str:
    """Use only the trusted administrator-configured canonical callback."""
    canonical = os.environ.get("JARVIS_SPOTIFY_REDIRECT_URI", "").strip()
    try:
        parsed = urlsplit(canonical)
    except ValueError:
        return ""
    if (parsed.hostname and not parsed.username and not parsed.password
            and not parsed.query and not parsed.fragment and parsed.path == "/api/integrations/oauth/callback/spotify"
            and (parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1"}))):
        return canonical
    return ""


@router.post("/accounts/connect")
def initiate_connect(
    payload: ConnectAccountPayload,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Initiate OAuth 2.0 flow, generate PKCE & state tokens, and return authorization URL."""
    # Build default callback redirect URI if not supplied by client
    redirect_uri = payload.redirect_uri.strip()
    if payload.provider_id == "spotify":
        canonical = spotify_redirect_uri()
        if not canonical:
            raise HTTPException(status_code=503, detail="Configure JARVIS_SPOTIFY_REDIRECT_URI before connecting Spotify")
        if redirect_uri and redirect_uri != canonical:
            raise HTTPException(status_code=400, detail="Invalid Spotify redirect URI")
        redirect_uri = canonical
    if not redirect_uri:
        base_url = str(request.base_url).rstrip("/")
        redirect_uri = f"{base_url}/api/integrations/oauth/callback/{payload.provider_id}"

    try:
        res = container.integrations.start_oauth(
            provider_id=payload.provider_id,
            redirect_uri=redirect_uri,
            account_name=payload.account_name,
            custom_scopes=payload.custom_scopes or None,
        )
        res["redirect_uri"] = redirect_uri
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/oauth/callback/{provider_id}", response_class=HTMLResponse)
async def oauth_callback(
    provider_id: str,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> HTMLResponse:
    """Handle OAuth 2.0 browser redirect callback, state verification, and token exchange."""
    safe_provider = html.escape(provider_id, quote=True)
    if error:
        err_msg = html.escape(redact_text(error_description or error), quote=True)
        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
            <head><meta charset="utf-8"><title>OAuth Error</title></head>
            <body style="font-family: sans-serif; background: #09090b; color: #f43f5e; padding: 40px; text-align: center;">
                <h2>Ошибка авторизации OAuth ({safe_provider})</h2>
                <p style="color: #a1a1aa;">{err_msg}</p>
                <button onclick="window.close()" style="margin-top:20px; padding: 10px 20px; background: #27272a; color: #fff; border: 1px solid #3f3f46; border-radius: 8px; cursor: pointer;">Закрыть окно</button>
            </body>
            </html>
            """,
            status_code=400,
        )

    if not code or not state:
        return HTMLResponse(
            content="<h3>Missing OAuth code or state parameter</h3>",
            status_code=400,
        )

    try:
        res = await container.integrations.handle_oauth_callback(
            provider_id=provider_id,
            code=code,
            state=state,
        )
        account = res.get("account", {})
        acc_ident_raw = str(account.get("account_identifier", provider_id))
        safe_ident = html.escape(acc_ident_raw, quote=True)
        post_msg_json = json.dumps(
            {
                "type": "integration_connected",
                "provider_id": provider_id,
                "account_identifier": acc_ident_raw,
            }
        ).replace("<", "\\u003c")

        # Return auto-closing popup window and postMessage to Dashboard
        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
            <head><meta charset="utf-8"><title>Authorization Successful</title></head>
            <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #09090b; color: #10b981; padding: 40px; text-align: center;">
                <div style="display:inline-block; border: 1px solid #065f46; background: #064e3b20; border-radius: 12px; padding: 32px; max-width: 440px;">
                    <h2 style="margin: 0 0 12px 0; color: #34d399;">✓ Успешно подключено!</h2>
                    <p style="color: #e4e4e7; font-size: 14px; margin-bottom: 24px;">Аккаунт <b>{safe_ident}</b> ({safe_provider}) успешно авторизован в Jarvis OS.</p>
                    <p style="color: #71717a; font-size: 12px;">Окно закроется автоматически через 2 секунды...</p>
                </div>
                <script>
                    try {{
                        if (window.opener) {{
                            window.opener.postMessage({post_msg_json}, window.location.origin);
                        }}
                    }} catch (e) {{}}
                    setTimeout(function() {{ window.close(); }}, 2000);
                </script>
            </body>
            </html>
            """
        )
    except Exception as exc:
        safe_exc = html.escape(redact_text(str(exc)), quote=True)
        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
            <head><meta charset="utf-8"><title>Connection Error</title></head>
            <body style="font-family: sans-serif; background: #09090b; color: #f43f5e; padding: 40px; text-align: center;">
                <h2>Не удалось завершить авторизацию</h2>
                <p style="color: #a1a1aa;">{safe_exc}</p>
                <button onclick="window.close()" style="margin-top:20px; padding: 10px 20px; background: #27272a; color: #fff; border: 1px solid #3f3f46; border-radius: 8px; cursor: pointer;">Закрыть</button>
            </body>
            </html>
            """,
            status_code=400,
        )


@router.post("/accounts/{account_id}/test")
async def test_account_connection(
    account_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Manually test connection with real provider API."""
    try:
        return await container.integrations.test_account(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.delete("/accounts/{account_id}")
async def disconnect_account(
    account_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Revoke provider access and delete connected account."""
    try:
        return await container.integrations.disconnect_account(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/tools")
def list_available_tools(
    provider_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """List registered integration tools, parameters, and risk classifications."""
    tools = container.integrations.list_tools(provider_id=provider_id)
    return {"tools": tools, "total": len(tools)}


@router.post("/tools/search")
def search_tools(
    payload: SearchToolsPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Dynamic tool discovery based on user intent and connected service status."""
    return container.integrations.search_tools(payload.query, category=payload.category)


@router.post("/tools/execute")
async def execute_tool(
    payload: ExecuteToolPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Execute an integration action through the permission and human approval gate."""
    brain = payload.brain or container.settings.load_public().get("active_brain", "Brain Default")
    try:
        res = await container.integrations.execute_action_structured(
            action_id=payload.action_id,
            arguments=payload.arguments,
            account_id=payload.account_id,
            session_id=payload.session_id,
            brain=brain,
        )
        return {
            "ok": res.ok,
            "status": res.status,
            "action_id": payload.action_id,
            "account_id": res.account_id,
            "operation_id": res.operation_id,
            "result": res.result,
            "error": res.error,
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/executions")
def list_executions(
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """List recent tool execution audit history."""
    records = container.integrations.list_executions(limit=limit)
    return {"executions": records, "total": len(records)}


class SubscribeTriggerPayload(BaseModel):
    trigger_id: str = Field(..., min_length=1)
    provider_id: str = Field(..., min_length=1)
    account_id: str = Field(..., min_length=1)
    config: dict[str, Any] = Field(default_factory=dict)


@router.post("/webhooks/{provider_id}")
async def handle_provider_webhook(
    provider_id: str,
    request: Request,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Ingest external webhooks with signature verification and deduplication."""
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 262_144:
            raise HTTPException(status_code=413, detail="Webhook payload too large (max 256 KiB)")
        raw.extend(chunk)
    try:
        payload = json.loads(bytes(raw).decode("utf-8", errors="replace")) if raw else {}
    except Exception:
        payload = {}
    headers = dict(request.headers)
    ok, msg, evt = await container.integrations.triggers.handle_webhook(
        provider_id=provider_id,
        payload=payload if isinstance(payload, dict) else {"raw": payload},
        headers=headers,
    )
    if not ok:
        return {"ok": False, "message": msg, "duplicate": True}
    return {"ok": True, "message": msg, "event_id": evt.id if evt else None}


@router.get("/triggers")
def list_triggers(
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """List available triggers and active subscriptions."""
    definitions = [t.to_dict() for t in container.integrations.triggers.list_trigger_definitions()]
    subscriptions = [s.to_dict() for s in container.integrations.storage.list_subscriptions()]
    return {
        "definitions": definitions,
        "subscriptions": subscriptions,
        "total_subscriptions": len(subscriptions),
    }


@router.post("/triggers/subscribe")
def subscribe_trigger(
    payload: SubscribeTriggerPayload,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Subscribe to an event trigger for continuous polling or webhook monitoring."""
    sub = container.integrations.triggers.create_subscription(
        trigger_id=payload.trigger_id,
        provider_id=payload.provider_id,
        account_id=payload.account_id,
        config=payload.config,
    )
    return {"ok": True, "subscription": sub.to_dict()}


@router.delete("/triggers/{subscription_id}")
def unsubscribe_trigger(
    subscription_id: str,
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """Remove a trigger subscription."""
    deleted = container.integrations.storage.delete_subscription(subscription_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Subscription not found")
    return {"ok": True, "deleted_id": subscription_id}


@router.get("/triggers/events")
def list_trigger_events(
    limit: int = Query(default=50, ge=1, le=200),
    provider_id: str | None = Query(default=None),
    container: AppContainer = Depends(get_container),
) -> dict[str, Any]:
    """List recent ingested trigger and webhook events."""
    events = container.integrations.storage.list_events(limit=limit, provider_id=provider_id)
    return {"events": [e.to_dict() for e in events], "total": len(events)}
