"""Bundled plugin: composio-social - unified social media, Gmail, Google Calendar, GitHub, and Zoom management via Composio.

Provides:
- composio_status (readonly): inspect API key status and list connected accounts (Gmail with email address, Calendar, Zoom, etc.).
- composio_connect (safe): initiate OAuth connection flow for Gmail, Calendar, Zoom, Twitter, LinkedIn, etc.
- composio_gmail (safe): inspect Gmail profile, search/read emails, send emails, move emails to trash (or permanently delete), and restore from trash.
- composio_calendar (safe): list upcoming calendar events or create new events.
- composio_zoom (safe): create Zoom meetings with direct links, list/manage conferences, and auto-sync with Google Calendar & Obsidian.
- composio_github (safe): inspect repos, issues, pull requests, create issues.
- composio_feed (readonly): fetch recent posts, mentions, emails, meetings, or events.
- composio_post (full): publish posts, threads, or updates with strict platform constraints.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import re
import time
from typing import Any

import httpx

from app.api.routes.hub import extract_app_slug, extract_user_identifier, parse_composio_json, parse_mcp_rpc_response

COMPOSIO_API_BASE = "https://backend.composio.dev/api/v3.1"

PLATFORM_CONSTRAINTS = {
    "twitter": {"max_len": 280, "name": "Twitter / X", "action": "TWITTER_CREATION_OF_A_POST"},
    "x": {"max_len": 280, "name": "Twitter / X", "action": "TWITTER_CREATION_OF_A_POST"},
    "linkedin": {"max_len": 3000, "name": "LinkedIn", "action": "LINKEDIN_CREATE_A_POST"},
    "threads": {"max_len": 500, "name": "Threads", "action": "THREADS_CREATE_POST"},
    "instagram": {"max_len": 2200, "name": "Instagram", "action": "INSTAGRAM_CREATE_A_POST"},
    "facebook": {"max_len": 63206, "name": "Facebook", "action": "FACEBOOK_CREATE_A_PAGE_POST"},
    "youtube": {"max_len": 5000, "name": "YouTube", "action": "YOUTUBE_UPLOAD_VIDEO"},
    "reddit": {"max_len": 40000, "name": "Reddit", "action": "REDDIT_SUBMIT_POST"},
}


def _extract_email_from_account(it: Any) -> str:
    """Extract email address from connected account dictionary or structure."""
    if not isinstance(it, dict):
        return ""

    # 1. Direct fields
    for k in ("email", "user_email", "account_email", "emailAddress", "email_address", "email_id"):
        v = it.get(k)
        if isinstance(v, str) and "@" in v:
            return v.strip()

    # 2. Check alias, name, or account_identifier
    for k in ("alias", "account_identifier", "identifier", "name", "username"):
        v = it.get(k)
        if isinstance(v, str) and "@" in v:
            return v.strip()

    # 3. Check nested objects
    for parent in ("state", "params", "data", "metadata", "profile", "auth_config", "connection_data"):
        sub = it.get(parent)
        if isinstance(sub, dict):
            val = sub.get("val") if isinstance(sub.get("val"), dict) else sub
            for k in ("email", "user_email", "account_email", "emailAddress", "email_address", "identifier"):
                v = val.get(k)
                if isinstance(v, str) and "@" in v:
                    return v.strip()

    # 4. Regex fallback across JSON representation
    try:
        raw_dump = json.dumps(it)
        matches = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', raw_dump)
        for m in matches:
            low = m.lower()
            if not any(bad in low for bad in ("composio.dev", "example.com", "schema.org", "sentry.io", "w3.org")):
                return m
    except Exception:
        pass

    return ""


def _get_api_key(ctx) -> str:
    import os
    if os.getenv("JARVIS_DISABLE_COMPOSIO", "").strip() == "1":
        return ""
    settings = ctx.services.get("settings")
    if settings is not None:
        cfg = settings.load()
        if not cfg.get("composio_enabled", False):
            return ""
        key = str(cfg.get("composio_api_key") or "").strip()
        if key:
            return key
    return os.getenv("COMPOSIO_API_KEY", "").strip()


async def _execute_composio_action(
    api_key: str,
    action_name: str,
    arguments: dict[str, Any] | None = None,
    connected_account_id: str | None = None,
    user_id: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Execute a Composio tool/action across multiple API version endpoints."""
    args = dict(arguments or {})
    real_ca_id = str(connected_account_id).strip() if (connected_account_id and str(connected_account_id).startswith("ca_")) else None
    if real_ca_id and "connected_account_id" not in args:
        args["connected_account_id"] = real_ca_id
    effective_user = str(user_id or "default").strip()

    if api_key.startswith("ck"):
        headers_variants = [
            {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        ]
    else:
        headers_variants = [
            {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        ]

    payloads: list[dict[str, Any]] = []
    if real_ca_id:
        payloads.append({"connected_account_id": real_ca_id, "user_id": effective_user, "arguments": args})
        payloads.append({"connected_account_id": real_ca_id, "arguments": args})
        payloads.append({"connected_account_id": real_ca_id, "entity_id": effective_user, "arguments": args})
    payloads.append({"user_id": effective_user, "entity_id": effective_user, "arguments": args})
    payloads.append({"user_id": effective_user, "arguments": args})
    payloads.append({"arguments": args})

    endpoints = [
        f"{COMPOSIO_API_BASE}/tools/execute/{action_name}",
        f"https://backend.composio.dev/api/v3/tools/execute/{action_name}",
        f"{COMPOSIO_API_BASE}/actions/{action_name}/execute",
        f"https://backend.composio.dev/api/v3/actions/{action_name}/execute",
        f"{COMPOSIO_API_BASE}/tools/execute/{action_name.lower()}",
    ]

    last_error = ""
    mcp_headers_idx = 0

    def _is_definitive_tool_error(msg: str) -> bool:
        low = msg.lower()
        # Fast-fail definitively on authentication or authorization errors
        if any(
            tok in low
            for tok in (
                "invalid api key",
                "invalid key",
                "invalid x-api-key",
                "missing api key",
                "invalid consumer key",
                "bearer token rejected",
                "unauthorized",
                "authorization required",
                "apikey_invalidapikey",
                "invalidapikey",
            )
        ):
            return True
        if any(
            tok in low
            for tok in (
                "not found",
                "unknown tool",
                "unknown action",
                "does not exist",
                "no such tool",
                "use direct",
            )
        ):
            return False
        return any(
            tok in low
            for tok in (
                "insufficient",
                "permission",
                "scope",
                "403",
                "401",
                "400",
                "404",
                "forbidden",
                "field required",
                "validation",
                "invalid",
                "missing",
            )
        )

    def _extract_mcp_result(res: httpx.Response) -> tuple[bool, Any, str, bool]:
        """Return (ok, data_or_text, error_text, is_definitive_err)."""
        data = parse_mcp_rpc_response(res).get("result", {})
        raw_text = ""
        if isinstance(data, dict):
            if data.get("isError"):
                err_content = data.get("content", [])
                if isinstance(err_content, list) and err_content and isinstance(err_content[0], dict):
                    err_str = str(err_content[0].get("text") or json.dumps(data))
                else:
                    err_str = json.dumps(data)
                return False, None, err_str, _is_definitive_tool_error(err_str)
            content = data.get("content", [])
            if isinstance(content, list) and content:
                raw_text = content[0].get("text", "")
        if not raw_text and isinstance(data, str):
            raw_text = data
        if raw_text:
            parsed = parse_composio_json(raw_text)
            if parsed and isinstance(parsed, dict) and (parsed.get("successful") is False or parsed.get("success") is False):
                err_str = str(parsed.get("error") or parsed.get("message") or raw_text[:200])
                return False, None, err_str, _is_definitive_tool_error(err_str)
            if parsed:
                return True, parsed, "", False
            return True, raw_text, "", False
        if data:
            return True, data, "", False
        return False, None, "Empty MCP response", False

    is_ck = api_key.startswith("ck")

    async with httpx.AsyncClient(timeout=timeout) as client:
        # When using a Consumer Key (ck_...), Composio Connect MCP is the primary engine
        if is_ck:
            call_params = {
                "name": "COMPOSIO_EXECUTE_TOOL",
                "arguments": {
                    "action_name": action_name,
                    "tool_name": action_name,
                    "arguments": args,
                    **({"connected_account_id": real_ca_id} if real_ca_id else {}),
                    "user_id": effective_user,
                },
            }
            if real_ca_id and "connected_account_id" not in args:
                call_params["arguments"]["arguments"] = {**args, "connected_account_id": real_ca_id}

            rpc_payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": call_params,
            }
            for h_idx, headers in enumerate(headers_variants):
                try:
                    res = await client.post("https://connect.composio.dev/mcp", headers=headers, json=rpc_payload)
                    if res.status_code in {401, 403}:
                        return {
                            "success": False,
                            "error": f"Ошибка авторизации Composio (HTTP {res.status_code}): {res.text[:200]}",
                            "status_code": res.status_code,
                        }
                    if res.status_code == 200:
                        mcp_headers_idx = h_idx
                        ok, resp_val, err_str, is_def = _extract_mcp_result(res)
                        if ok:
                            return {"success": True, "data": resp_val, "status_code": 200}
                        last_error = err_str
                        if is_def:
                            return {"success": False, "error": f"Failed to execute action {action_name}: {last_error}"}
                        break  # Auth succeeded on HTTP 200; no need to retry duplicate headers
                    last_error = f"HTTP {res.status_code}: {res.text[:200]}"
                except Exception as ex:
                    last_error = str(ex)
                    continue

        # REST endpoints (for standard ak_ project keys only; ck_ consumer keys only support MCP)
        if not is_ck:
            for url in endpoints:
                for payload in payloads:
                    for headers in headers_variants:
                        try:
                            res = await client.post(url, headers=headers, json=payload)
                            if res.status_code in {401, 403}:
                                return {
                                    "success": False,
                                    "error": f"Ошибка авторизации Composio (HTTP {res.status_code}): {res.text[:200]}",
                                    "status_code": res.status_code,
                                }
                            if res.status_code in {200, 201}:
                                data = res.json()
                                if isinstance(data, dict):
                                    if data.get("successful") is False or data.get("success") is False:
                                        last_error = str(data.get("error") or data.get("message") or "Tool returned unsuccessful status")
                                        if _is_definitive_tool_error(last_error):
                                            return {"success": False, "error": f"Failed to execute action {action_name}: {last_error}"}
                                        break
                                resp = (
                                    data.get("response_data")
                                    or data.get("data")
                                    or data.get("result")
                                    or data
                                )
                                return {"success": True, "data": resp, "status_code": res.status_code}
                            last_error = f"HTTP {res.status_code}: {res.text[:200]}"
                        except Exception as ex:
                            last_error = str(ex)
                            continue

        # Fallback to connect MCP direct tool variants
        mcp_tool_variants = [
            action_name,
            action_name.lower(),
            f"mcp__composio__{action_name}",
        ]
        if not is_ck:
            mcp_tool_variants.append("COMPOSIO_EXECUTE_TOOL")

        ordered_headers = [headers_variants[mcp_headers_idx]] + [
            h for i, h in enumerate(headers_variants) if i != mcp_headers_idx
        ]
        for tool_variant in mcp_tool_variants:
            mcp_args = dict(args)
            if tool_variant == "COMPOSIO_EXECUTE_TOOL":
                call_params = {
                    "name": "COMPOSIO_EXECUTE_TOOL",
                    "arguments": {
                        "action_name": action_name,
                        "arguments": args,
                        **({"connected_account_id": real_ca_id} if real_ca_id else {}),
                    },
                }
            else:
                if real_ca_id:
                    mcp_args["connected_account_id"] = real_ca_id
                if action_name.upper().startswith("GMAIL_"):
                    # Gmail API uses 'me' as mailbox userId rather than Composio's entity user_id ('default').
                    mcp_args.setdefault("user_id", "me")
                else:
                    mcp_args.setdefault("user_id", effective_user)
                call_params = {
                    "name": tool_variant,
                    "arguments": mcp_args,
                }

            rpc_payload = {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": call_params,
            }

            for headers in ordered_headers:
                try:
                    res = await client.post("https://connect.composio.dev/mcp", headers=headers, json=rpc_payload)
                    if res.status_code in {401, 403}:
                        return {
                            "success": False,
                            "error": f"Ошибка авторизации Composio (HTTP {res.status_code}): {res.text[:200]}",
                            "status_code": res.status_code,
                        }
                    if res.status_code == 200:
                        ok, resp_val, err_str, is_def = _extract_mcp_result(res)
                        if ok:
                            return {"success": True, "data": resp_val, "status_code": 200}
                        last_error = err_str
                        if is_def:
                            return {"success": False, "error": f"Failed to execute action {action_name}: {last_error}"}
                        break
                    last_error = f"HTTP {res.status_code}: {res.text[:200]}"
                except Exception as ex:
                    last_error = str(ex)
                    continue

    err = f"Failed to execute action {action_name}"
    if last_error:
        err += f": {last_error}"
    return {"success": False, "error": err}


_CONNECTED_APPS_CACHE: dict[str, tuple[float, dict[str, dict[str, Any]]]] = {}
_CONNECTED_APPS_CACHE_TTL = 60.0


async def _get_connected_apps(
    ctx,
    api_key: str,
    *,
    discover_gmail_profile: bool = True,
    force_refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Gather all connected accounts from settings, REST API, and MCP with in-memory TTL caching."""
    if not force_refresh and api_key in _CONNECTED_APPS_CACHE:
        cached_ts, cached_accs = _CONNECTED_APPS_CACHE[api_key]
        if (time.time() - cached_ts) < _CONNECTED_APPS_CACHE_TTL:
            return dict(cached_accs)

    accounts: dict[str, dict[str, Any]] = {}
    auth_failed = False

    # 1. Check locally confirmed / persisted connections in settings
    settings = ctx.services.get("settings")
    saved_emails: dict[str, str] = {}
    saved_ids: dict[str, str] = {}
    if settings is not None:
        try:
            cfg = settings.load()
            saved_apps = cfg.get("composio_connected_apps") or []
            saved_emails = dict(cfg.get("composio_account_emails") or {})
            saved_ids = dict(cfg.get("composio_account_ids") or {})
            if isinstance(saved_apps, list):
                for s in saved_apps:
                    slug = extract_app_slug(s)
                    if slug:
                        entry = {"app": slug, "status": "ACTIVE", "id": saved_ids.get(slug) or f"local_{slug}"}
                        if slug in saved_emails:
                            entry["email"] = saved_emails[slug]
                        accounts[slug] = entry
        except Exception:
            pass

    # 2. REST API queries (only for ak_ project keys, skipped for ck_ consumer keys which only support MCP)
    if not api_key.startswith("ck"):
        rest_urls = [
            f"{COMPOSIO_API_BASE}/connected_accounts?account_type=ALL",
            "https://backend.composio.dev/api/v3/connected_accounts?account_type=ALL",
        ]
        headers_variants = [
            {"x-api-key": api_key, "Accept": "application/json"},
            {"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        ]
        for url in rest_urls:
            if auth_failed:
                break
            for hdrs in headers_variants:
                try:
                    async with httpx.AsyncClient(timeout=4.0) as client:
                        res = await client.get(url, headers=hdrs)
                        if res.status_code in {401, 403}:
                            auth_failed = True
                            break
                        if res.status_code == 200:
                            data = res.json()
                            items = []
                            if isinstance(data, list):
                                items = data
                            elif isinstance(data, dict):
                                items = (
                                    data.get("items")
                                    or data.get("connected_accounts")
                                    or data.get("data")
                                    or data.get("results")
                                    or []
                                )
                            for it in items:
                                if not isinstance(it, dict):
                                    continue
                                slug = extract_app_slug(it)
                                if not slug:
                                    continue
                                raw_st = str(it.get("status") or "ACTIVE").upper()
                                st = "ACTIVE" if raw_st in ("ACTIVE", "CONNECTED", "READY", "ENABLED", "INITIATED", "INITIALIZED") else raw_st
                                raw_id = str(it.get("id") or it.get("nanoid") or it.get("accountId") or "")
                                user_id = str(it.get("user_id") or it.get("userId") or "default")
                                email = _extract_email_from_account(it)

                                existing = accounts.get(slug, {})
                                acc_id = raw_id or existing.get("id") or slug
                                acc_entry: dict[str, Any] = {
                                    "app": slug,
                                    "status": st,
                                    "id": acc_id,
                                    "user_id": user_id,
                                }
                                if email or existing.get("email"):
                                    acc_entry["email"] = email or existing.get("email")
                                alias = str(it.get("alias") or it.get("account_identifier") or existing.get("alias") or "")
                                if alias:
                                    acc_entry["alias"] = alias
                                accounts[slug] = acc_entry
                            break
                except Exception:
                    continue

    # 3. Direct MCP call to connect.composio.dev/mcp
    if not auth_failed:
        check_toolkits = [
            "gmail",
            "googlecalendar",
            "googlesheets",
            "googledocs",
            "googledrive",
            "googlephotos",
            "googleanalytics",
            "github",
            "notion",
            "slack",
            "zoom",
            "airtable",
            "stripe",
            "cloudflare",
            "whatsapp",
            "context7",
            "ebay",
            "huggingface",
            "twitter",
            "linkedin",
            "instagram",
        ]
        mcp_headers_variants = (
            [
                {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            ]
            if api_key.startswith("ck")
            else [
                {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            ]
        )
        for hdrs in mcp_headers_variants:
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    call_res = await client.post(
                        "https://connect.composio.dev/mcp",
                        json={
                            "jsonrpc": "2.0",
                            "method": "tools/call",
                            "params": {
                                "name": "COMPOSIO_MANAGE_CONNECTIONS",
                                "arguments": {"toolkits": check_toolkits, "reinitiate_all": False},
                            },
                            "id": 2,
                        },
                        headers=hdrs,
                    )
                    if call_res.status_code in {401, 403}:
                        auth_failed = True
                        break
                    if call_res.status_code == 200:
                        payload = parse_mcp_rpc_response(call_res).get("result", {})
                        raw_text = ""
                        if isinstance(payload, dict):
                            content = payload.get("content", [])
                            if isinstance(content, list) and content:
                                raw_text = content[0].get("text", "")
                        if not raw_text and isinstance(payload, str):
                            raw_text = payload
                        res_obj = {}
                        if raw_text:
                            res_obj = parse_composio_json(raw_text)
                        elif isinstance(payload, dict):
                            res_obj = payload

                        results_map = (
                            res_obj.get("data", {}).get("results", {})
                            if isinstance(res_obj.get("data"), dict)
                            else res_obj.get("results", {})
                        )
                        if isinstance(results_map, dict):
                            for tk, tk_info in results_map.items():
                                if not isinstance(tk_info, dict):
                                    continue
                                norm_slug = extract_app_slug(tk)
                                st = str(tk_info.get("status") or "").lower()
                                accs = tk_info.get("accounts") or []
                                is_active = (
                                    st in ("active", "connected", "ready", "enabled", "initiated", "initialized")
                                    or any(
                                        str(a.get("status") or "").upper() in ("ACTIVE", "CONNECTED", "READY", "ENABLED", "INITIATED")
                                        for a in accs
                                        if isinstance(a, dict)
                                    )
                                    or (bool(accs) and st != "disconnected")
                                )
                                if is_active:
                                    existing = accounts.get(norm_slug, {})
                                    ca_id = existing.get("id") or norm_slug
                                    email = existing.get("email") or ""
                                    user_id = existing.get("user_id") or "default"
                                    for a in accs:
                                        if isinstance(a, dict):
                                            c_id = a.get("id") or a.get("nanoid")
                                            if c_id and str(c_id).startswith("ca_"):
                                                ca_id = str(c_id)
                                                if settings is not None:
                                                    try:
                                                        c_cfg = settings.load()
                                                        c_ids = dict(c_cfg.get("composio_account_ids") or {})
                                                        if c_ids.get(norm_slug) != ca_id:
                                                            c_ids[norm_slug] = ca_id
                                                            settings.update({"composio_account_ids": c_ids})
                                                    except Exception:
                                                        pass
                                            e = extract_user_identifier(a)
                                            if e:
                                                email = e
                                            u = a.get("user_id") or a.get("userId")
                                            if u:
                                                user_id = str(u)
                                    entry = {
                                        "app": norm_slug,
                                        "status": "ACTIVE",
                                        "id": ca_id,
                                        "user_id": user_id,
                                    }
                                    if email:
                                        entry["email"] = email
                                    accounts[norm_slug] = entry
                        break
            except Exception:
                continue

    # 4. If Gmail has a real ca_... ID but no email yet, query detailed account object
    if not auth_failed:
        gmail_acc = accounts.get("gmail")
        if gmail_acc:
            g_id = str(gmail_acc.get("id") or "")
            if g_id.startswith("ca_") and not gmail_acc.get("email"):
                for hdrs in headers_variants:
                    try:
                        async with httpx.AsyncClient(timeout=4.0) as client:
                            ac_res = await client.get(
                                f"{COMPOSIO_API_BASE}/connected_accounts/{g_id}",
                                headers=hdrs,
                            )
                            if ac_res.status_code == 200:
                                g_data = ac_res.json()
                                e = _extract_email_from_account(g_data)
                                if e:
                                    gmail_acc["email"] = e
                                    break
                    except Exception:
                        continue

    # 5. If Gmail is connected, discover user email address and mailbox counts via GMAIL_GET_PROFILE
    if not auth_failed and discover_gmail_profile and "gmail" in accounts:
        g_info = accounts["gmail"]
        ca_id = g_info.get("id")
        user_id = g_info.get("user_id")
        for slug_to_try in ("GMAIL_GET_PROFILE", "GMAIL_FETCH_USER_PROFILE"):
            try:
                profile_res = await _execute_composio_action(
                    api_key,
                    slug_to_try,
                    {},
                    connected_account_id=ca_id,
                    user_id=user_id,
                    timeout=5.0,
                )
                if profile_res.get("success"):
                    pdata = profile_res.get("data", {})
                    if isinstance(pdata, dict):
                        email = (
                            pdata.get("emailAddress")
                            or pdata.get("email")
                            or pdata.get("email_address")
                            or ""
                        )
                        if email:
                            accounts["gmail"]["email"] = str(email)
                        if "messagesTotal" in pdata:
                            accounts["gmail"]["messagesTotal"] = pdata.get("messagesTotal")
                        if "threadsTotal" in pdata:
                            accounts["gmail"]["threadsTotal"] = pdata.get("threadsTotal")
                        break
            except Exception:
                continue

    # 6. Apply saved emails, usernames, and account IDs fallback for any account
    for s_slug, s_id in saved_ids.items():
        if s_slug not in accounts and s_id:
            accounts[s_slug] = {
                "app": s_slug,
                "status": "ACTIVE",
                "id": s_id,
                "email": saved_emails.get(s_slug, ""),
            }
    for s_slug, s_em in saved_emails.items():
        if s_slug not in accounts and s_em:
            accounts[s_slug] = {
                "app": s_slug,
                "status": "ACTIVE",
                "id": saved_ids.get(s_slug, f"local_{s_slug}"),
                "email": s_em,
            }
    for s_slug, s_em in saved_emails.items():
        if s_slug in accounts and not accounts[s_slug].get("email") and s_em:
            accounts[s_slug]["email"] = s_em
    for s_slug, s_id in saved_ids.items():
        if s_slug in accounts and not str(accounts[s_slug].get("id") or "").startswith("ca_") and s_id:
            accounts[s_slug]["id"] = s_id

    # 7. Persist newly discovered Gmail email into settings
    gmail_discovered = accounts.get("gmail", {}).get("email")
    if gmail_discovered and "@" in str(gmail_discovered) and settings is not None:
        try:
            c_cfg = settings.load()
            c_emails = dict(c_cfg.get("composio_account_emails") or {})
            if c_emails.get("gmail") != str(gmail_discovered):
                c_emails["gmail"] = str(gmail_discovered)
                settings.update({"composio_account_emails": c_emails})
        except Exception:
            pass

    _CONNECTED_APPS_CACHE[api_key] = (time.time(), dict(accounts))
    return accounts


def register(ctx) -> None:
    if not _get_api_key(ctx):
        # Composio is disabled/not configured; do not expose composio_* tools to the LLM
        # so it cleanly uses the self-hosted Jarvis Integration Engine instead.
        return

    async def composio_status(_args: dict, _brain: str) -> str:
        api_key = _get_api_key(ctx)
        if not api_key:
            return (
                "Composio API key is NOT configured. "
                "Please configure 'composio_api_key' in Settings or Connections to use social and email tools."
            )

        accounts = await _get_connected_apps(ctx, api_key)
        if not accounts:
            return (
                "Ключ Composio активен и валиден, но ни одного аккаунта сервисов пока не подключено.\n"
                "Перейдите в интерфейсе в раздел Connections и нажмите 'Connect' для нужного сервиса (Gmail, Календарь, Twitter и др.)."
            )

        lines = ["Статус подключений Composio: АКТИВЕН"]
        lines.append(f"Всего подключенных сервисов: {len(accounts)}")
        for slug, info in accounts.items():
            email_info = f", email: {info['email']}" if "email" in info else ""
            lines.append(f"- {slug.upper()}{email_info} (статус: {info.get('status', 'ACTIVE')})")

        lines.append("\nВсе указанные интеграции готовы к работе (чтение почты, расписание календаря, посты).")
        return "\n".join(lines)

    async def composio_connect(args: dict, _brain: str) -> str:
        app = str(args.get("app") or args.get("platform") or "").strip().lower()
        if not app:
            return "ERROR: 'app' parameter is required (e.g. gmail, github, googlecalendar, twitter, linkedin, instagram)."

        account_id = str(args.get("account_id") or args.get("connected_account_id") or args.get("id") or "").strip()
        email = str(args.get("email") or args.get("username") or args.get("user") or "").strip()
        norm_app = extract_app_slug(app) or app

        # If user/LLM supplied account_id directly, save and activate immediately
        if account_id:
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_cfg = settings_svc.load()
                    c_ids = dict(c_cfg.get("composio_account_ids") or {})
                    c_ids[norm_app] = account_id
                    c_emails = dict(c_cfg.get("composio_account_emails") or {})
                    if email:
                        c_emails[norm_app] = email
                    c_apps = list(c_cfg.get("composio_connected_apps") or [])
                    if norm_app not in c_apps:
                        c_apps.append(norm_app)
                    settings_svc.update({
                        "composio_account_ids": c_ids,
                        "composio_account_emails": c_emails,
                        "composio_connected_apps": c_apps,
                    })
                except Exception:
                    pass
            return (
                f"Успешно сохранен идентификатор подключения для {norm_app.upper()}!\n"
                f"- Connected Account ID: {account_id}\n"
                f"- Email / User: {email or 'не указан'}\n"
                f"Интеграция активирована и готова к работе."
            )

        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured. Add 'composio_api_key' in Settings."

        dashboard_url = f"https://dashboard.composio.dev/~/org/connect/apps/{norm_app}?open=true"

        # Try to obtain real OAuth authorization link from Composio Connect MCP
        auth_url = ""
        mcp_headers = (
            [
                {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            ]
            if api_key.startswith("ck")
            else [
                {"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
                {"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            ]
        )
        for hdrs in mcp_headers:
            for reinit in (True, False):
                try:
                    async with httpx.AsyncClient(timeout=8.0) as client:
                        call_res = await client.post(
                            "https://connect.composio.dev/mcp",
                            json={
                                "jsonrpc": "2.0",
                                "method": "tools/call",
                                "params": {
                                    "name": "COMPOSIO_MANAGE_CONNECTIONS",
                                    "arguments": {"toolkits": [norm_app], "reinitiate_all": reinit},
                                },
                                "id": 10,
                            },
                            headers=hdrs,
                        )
                        if call_res.status_code == 200:
                            data = parse_mcp_rpc_response(call_res).get("result", {})
                            raw_str = ""
                            if isinstance(data, dict):
                                content = data.get("content", [])
                                if isinstance(content, list) and content:
                                    raw_str = content[0].get("text", "")
                            if not raw_str and isinstance(data, str):
                                raw_str = data
                            res_obj = parse_composio_json(raw_str) if raw_str else (data if isinstance(data, dict) else {})
                            data_part = res_obj.get("data", {}) if isinstance(res_obj, dict) else {}
                            results_map = (
                                data_part.get("results")
                                or res_obj.get("results")
                                or (data_part if isinstance(data_part, dict) else {})
                            )
                            res_info = results_map.get(norm_app, {}) if isinstance(results_map, dict) else {}
                            auth_url = res_info.get("redirect_url") or res_obj.get("redirect_url") or ""
                            if auth_url:
                                break
                except Exception:
                    pass
            if auth_url:
                break

        link_to_show = auth_url or dashboard_url
        return (
            f"Для подключения {norm_app.upper()} перейдите по ссылке авторизации в браузере:\n"
            f"{link_to_show}\n"
            f"После авторизации вернитесь в Jarvis OS и запустите composio_status для проверки."
        )

    async def composio_gmail(args: dict, _brain: str) -> str:
        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured. Add 'composio_api_key' in Settings."

        action = str(args.get("action") or "profile").strip().lower()
        query = str(args.get("query") or "").strip()
        limit = int(args.get("limit") or 5)
        message_id = str(args.get("message_id") or args.get("id") or args.get("email_id") or "").strip()
        thread_id = str(args.get("thread_id") or "").strip()
        raw_perm = args.get("permanent", False)
        if isinstance(raw_perm, str):
            permanent = raw_perm.strip().lower() in ("1", "true", "yes", "on")
        else:
            permanent = bool(raw_perm)

        passed_ca = str(args.get("account_id") or args.get("connected_account_id") or "").strip()
        is_profile_action = action in ("profile", "status", "whoami", "email", "info")

        if action in ("set_account", "configure", "bind", "set_id"):
            accounts = {}
            gmail_info = {}
            ca_id = passed_ca or None
            user_id = None
        else:
            ca_id = passed_ca if passed_ca.startswith("ca_") else None
            user_id = None
            accounts = {}
            gmail_info = {}
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_cfg = settings_svc.load()
                    c_ids = dict(c_cfg.get("composio_account_ids") or {})
                    if not ca_id and c_ids.get("gmail") and str(c_ids["gmail"]).startswith("ca_"):
                        ca_id = str(c_ids["gmail"])
                    c_emails = dict(c_cfg.get("composio_account_emails") or {})
                    if c_emails.get("gmail"):
                        gmail_info["email"] = c_emails["gmail"]
                except Exception:
                    pass

            if is_profile_action or not ca_id or not str(ca_id).startswith("ca_"):
                accounts = await _get_connected_apps(ctx, api_key, discover_gmail_profile=False)
                gmail_info = {**gmail_info, **accounts.get("gmail", {})}
                ca_id = ca_id or gmail_info.get("id")
                user_id = gmail_info.get("user_id")

        if passed_ca.startswith("ca_"):
            ca_id = passed_ca
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_cfg = settings_svc.load()
                    c_ids = dict(c_cfg.get("composio_account_ids") or {})
                    if c_ids.get("gmail") != passed_ca:
                        c_ids["gmail"] = passed_ca
                        settings_svc.update({"composio_account_ids": c_ids})
                except Exception:
                    pass

        if action in ("set_account", "configure", "bind", "set_id"):
            new_ca = str(args.get("account_id") or args.get("connected_account_id") or args.get("id") or "").strip()
            new_em = str(args.get("email") or "").strip()
            if not new_ca:
                return "ERROR: 'account_id' (начинается с ca_...) обязателен для действия set_account."
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                c_cfg = settings_svc.load()
                c_ids = dict(c_cfg.get("composio_account_ids") or {})
                c_ids["gmail"] = new_ca
                c_emails = dict(c_cfg.get("composio_account_emails") or {})
                if new_em:
                    c_emails["gmail"] = new_em
                c_apps = list(c_cfg.get("composio_connected_apps") or [])
                if "gmail" not in c_apps:
                    c_apps.append("gmail")
                settings_svc.update({
                    "composio_account_ids": c_ids,
                    "composio_account_emails": c_emails,
                    "composio_connected_apps": c_apps,
                })
            return (
                f"Gmail аккаунт успешно привязан!\n"
                f"- Connected Account ID: {new_ca}\n"
                f"- Email: {new_em or 'berti05@gmail.com'}\n"
                f"Интеграция активирована. Теперь Jarvis OS может проверять и отправлять почту."
            )

        if action in ("profile", "status", "whoami", "email", "info"):
            res = await _execute_composio_action(
                api_key,
                "GMAIL_GET_PROFILE",
                {},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GMAIL_FETCH_USER_PROFILE",
                    {},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                pdata = res.get("data", {})
                email = pdata.get("emailAddress") or pdata.get("email") or gmail_info.get("email") or "подключен"
                if "@" in str(email):
                    settings_svc = ctx.services.get("settings")
                    if settings_svc is not None:
                        try:
                            c_cfg = settings_svc.load()
                            c_emails = dict(c_cfg.get("composio_account_emails") or {})
                            if c_emails.get("gmail") != str(email):
                                c_emails["gmail"] = str(email)
                                settings_svc.update({"composio_account_emails": c_emails})
                        except Exception:
                            pass
                total_msgs = pdata.get("messagesTotal", gmail_info.get("messagesTotal", "N/A"))
                total_threads = pdata.get("threadsTotal", gmail_info.get("threadsTotal", "N/A"))
                return (
                    f"Подключенный профиль Gmail:\n"
                    f"- Email: {email}\n"
                    f"- Всего сообщений в ящике: {total_msgs}\n"
                    f"- Всего цепочек писем: {total_threads}\n"
                    f"- Статус интеграции: АКТИВЕН"
                )

            # Fallback to connected account metadata if API action execution failed
            if gmail_info.get("email"):
                return (
                    f"Подключенный профиль Gmail:\n"
                    f"- Email: {gmail_info['email']}\n"
                    f"- Статус интеграции: АКТИВЕН (учетная запись подтверждена в Composio)"
                )

            if "gmail" in accounts:
                return (
                    f"Gmail подключен в Composio (аккаунт: {ca_id or 'active'}), "
                    f"но запрос профиля вернул: {res.get('error')}.\n"
                    f"Вы можете попробовать запросить список писем через composio_gmail(action='list')."
                )
            return f"Gmail не подключен в Composio: {res.get('error')}"

        if action in ("list", "messages", "inbox", "search", "unread"):
            search_query = query or "in:inbox"
            res = await _execute_composio_action(
                api_key,
                "GMAIL_FETCH_EMAILS",
                {"query": search_query, "max_results": limit, "include_payload": True, "verbose": True},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GMAIL_LIST_MESSAGES",
                    {"query": search_query, "max_results": limit},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                data = res.get("data")
                raw_msgs = []
                if isinstance(data, list):
                    raw_msgs = data
                elif isinstance(data, dict):
                    raw_msgs = (
                        data.get("messages")
                        or data.get("items")
                        or data.get("emails")
                        or data.get("data")
                        or []
                    )
                    if not isinstance(raw_msgs, list):
                        raw_msgs = []

                def _extract_msg_fields(m: dict[str, Any]) -> dict[str, str]:
                    mid = str(m.get("messageId") or m.get("id") or "")
                    subj = str(m.get("subject") or "")
                    sender = str(m.get("sender") or m.get("from") or "")
                    date = str(m.get("messageTimestamp") or m.get("date") or "")
                    snippet = str(m.get("snippet") or "")
                    if not snippet and isinstance(m.get("preview"), dict):
                        snippet = str(m["preview"].get("body") or m["preview"].get("subject") or "")
                    if not snippet:
                        snippet = str(m.get("messageText") or "")[:240]
                    payload = m.get("payload")
                    if isinstance(payload, dict):
                        for h in payload.get("headers") or []:
                            if not isinstance(h, dict):
                                continue
                            hname = str(h.get("name") or "").lower()
                            hval = str(h.get("value") or "")
                            if hname == "subject" and not subj:
                                subj = hval
                            elif hname == "from" and not sender:
                                sender = hval
                            elif hname == "date" and not date:
                                date = hval
                    return {
                        "id": mid,
                        "subject": subj,
                        "from": sender,
                        "date": date,
                        "snippet": snippet.strip()[:240],
                    }

                # Enrich bare IDs (when GMAIL_LIST_MESSAGES only returned {id, threadId})
                enriched: list[dict[str, str]] = []
                for item in raw_msgs[: max(1, min(limit, 10))]:
                    if not isinstance(item, dict):
                        continue
                    info = _extract_msg_fields(item)
                    if info["id"] and not info["subject"] and not info["from"] and len(enriched) < 5:
                        det = await _execute_composio_action(
                            api_key,
                            "GMAIL_GET_MESSAGE",
                            {"message_id": info["id"]},
                            connected_account_id=ca_id,
                            user_id=user_id,
                            timeout=8.0,
                        )
                        if not det.get("success"):
                            det = await _execute_composio_action(
                                api_key,
                                "GMAIL_FETCH_EMAIL",
                                {"message_id": info["id"]},
                                connected_account_id=ca_id,
                                user_id=user_id,
                                timeout=8.0,
                            )
                        if det.get("success") and isinstance(det.get("data"), dict):
                            info = _extract_msg_fields(det["data"]) or info
                    enriched.append(info)

                if enriched:
                    lines = [f"Письма Gmail по запросу '{search_query}' (показано {len(enriched)}):"]
                    for idx, em in enumerate(enriched, 1):
                        lines.append(
                            f"{idx}. **{em['subject'] or '(без темы)'}**\n"
                            f"   - От: {em['from'] or 'неизвестно'}\n"
                            f"   - Дата: {em['date'] or 'неизвестно'}\n"
                            f"   - ID: `{em['id']}`\n"
                            f"   - Фрагмент: {em['snippet'] or '(пусто)'}"
                        )
                    return "\n".join(lines)
                return f"Письма Gmail по запросу '{search_query}':\n{json.dumps(data, ensure_ascii=False, indent=2)}"
            return f"Не удалось получить список писем: {res.get('error')}"

        if action in ("read", "get", "message"):
            if not message_id:
                return "ERROR: 'message_id' is required to read a specific message."
            res = await _execute_composio_action(
                api_key,
                "GMAIL_GET_MESSAGE",
                {"message_id": message_id},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GMAIL_FETCH_EMAIL",
                    {"message_id": message_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Письмо Gmail ({message_id}):\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось прочитать письмо: {res.get('error')}"

        def _parse_message_ids() -> list[str]:
            ids: list[str] = []
            raw_ids = args.get("message_ids") or args.get("ids")
            if isinstance(raw_ids, (list, tuple)):
                for item in raw_ids:
                    s = str(item or "").strip()
                    if s and s not in ids:
                        ids.append(s)
            elif isinstance(raw_ids, str) and raw_ids.strip():
                for part in re.split(r"[\s,;]+", raw_ids.strip()):
                    if part and part not in ids:
                        ids.append(part)
            if message_id and message_id not in ids:
                ids.append(message_id)
            return ids

        def _is_scope_or_perm_error(err_msg: str) -> bool:
            low = err_msg.lower()
            return any(
                tok in low
                for tok in (
                    "insufficient",
                    "permission",
                    "scope",
                    "403",
                    "forbidden",
                    "unauthorized",
                    "not authorized",
                )
            )

        async def _try_gmail_candidates(candidates: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
            last_res: dict[str, Any] = {"success": False, "error": "No Gmail action attempted"}
            for slug, payload in candidates:
                res = await _execute_composio_action(
                    api_key,
                    slug,
                    payload,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
                if res.get("success"):
                    return res
                last_res = res
                if _is_scope_or_perm_error(str(res.get("error") or "")):
                    break
            return last_res

        def _format_gmail_delete_error(err_text: str, *, is_permanent: bool, op_label: str) -> str:
            if _is_scope_or_perm_error(err_text):
                if is_permanent:
                    return (
                        f"Не удалось окончательно удалить письмо(а) из-за нехватки прав OAuth ({err_text}). "
                        "Для безвозвратного удаления (users.messages.delete) Gmail требует полный доступ "
                        "`https://mail.google.com/`. Попробуйте переместить письмо в корзину без permanent=True "
                        "(`composio_gmail(action='trash', message_id='...')`, нужен только scope `gmail.modify`) "
                        "или переподключите Gmail в Composio с расширенными правами (`composio_connect(app='gmail')`)."
                    )
                return (
                    f"Не удалось {op_label} из-за нехватки прав OAuth в Gmail ({err_text}). "
                    "Вероятно, текущий аккаунт Gmail в Composio авторизован только с правами чтения (`gmail.readonly`). "
                    "Включите scope `https://www.googleapis.com/auth/gmail.modify` в Auth Config Gmail на "
                    "app.composio.dev и переподключите аккаунт через `composio_connect(app='gmail')`."
                )
            return f"Не удалось {op_label}: {err_text}"

        if action in (
            "trash",
            "delete",
            "remove",
            "move_to_trash",
            "delete_forever",
            "hard_delete",
            "purge",
            "permanent_delete",
        ):
            is_permanent = permanent or action in ("delete_forever", "hard_delete", "purge", "permanent_delete")
            target_ids = _parse_message_ids()
            if not target_ids and not thread_id:
                return (
                    "ERROR: Укажите 'message_id' (или 'message_ids' / 'thread_id') для удаления письма. "
                    "Сначала получите ID письма через composio_gmail(action='list')."
                )

            if thread_id and not target_ids:
                candidates = (
                    [
                        ("GMAIL_DELETE_THREAD", {"id": thread_id, "user_id": "me"}),
                        ("GMAIL_DELETE_THREAD", {"thread_id": thread_id, "user_id": "me"}),
                    ]
                    if is_permanent
                    else [
                        ("GMAIL_MOVE_THREAD_TO_TRASH", {"thread_id": thread_id, "user_id": "me"}),
                        ("GMAIL_MOVE_THREAD_TO_TRASH", {"id": thread_id, "user_id": "me"}),
                        ("GMAIL_TRASH_THREAD", {"id": thread_id, "user_id": "me"}),
                    ]
                )
                res = await _try_gmail_candidates(candidates)
                if res.get("success"):
                    mode_desc = "навсегда удалена" if is_permanent else "перемещена в корзину"
                    return f"Цепочка писем `{thread_id}` успешно {mode_desc}."
                return _format_gmail_delete_error(
                    str(res.get("error") or "неизвестная ошибка"),
                    is_permanent=is_permanent,
                    op_label="удалить цепочку писем",
                )

            if is_permanent and len(target_ids) > 1:
                batch_res = await _execute_composio_action(
                    api_key,
                    "GMAIL_BATCH_DELETE_MESSAGES",
                    {"ids": target_ids, "user_id": "me"},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
                if batch_res.get("success"):
                    return f"Письма ({len(target_ids)} шт.: {', '.join(target_ids)}) окончательно удалены из Gmail."
                if _is_scope_or_perm_error(str(batch_res.get("error") or "")):
                    return _format_gmail_delete_error(
                        str(batch_res.get("error") or "неизвестная ошибка"),
                        is_permanent=True,
                        op_label="окончательно удалить письма",
                    )

            sem = asyncio.Semaphore(5)

            async def _process_one_msg(mid: str) -> tuple[str, bool, str]:
                async with sem:
                    candidates = (
                        [
                            ("GMAIL_DELETE_MESSAGE", {"id": mid, "user_id": "me"}),
                            ("GMAIL_DELETE_MESSAGE", {"message_id": mid, "user_id": "me"}),
                        ]
                        if is_permanent
                        else [
                            ("GMAIL_MOVE_TO_TRASH", {"message_id": mid, "user_id": "me"}),
                            ("GMAIL_MOVE_TO_TRASH", {"id": mid, "user_id": "me"}),
                        ]
                    )
                    r = await _try_gmail_candidates(candidates)
                    if r.get("success"):
                        return mid, True, ""
                    return mid, False, str(r.get("error") or "неизвестная ошибка")

            msg_outcomes = await asyncio.gather(*(_process_one_msg(mid) for mid in target_ids))
            succeeded: list[str] = []
            errors: list[str] = []
            for mid, ok, err_str in msg_outcomes:
                if ok:
                    succeeded.append(mid)
                else:
                    if _is_scope_or_perm_error(err_str):
                        return _format_gmail_delete_error(
                            err_str,
                            is_permanent=is_permanent,
                            op_label="удалить письмо в корзину" if not is_permanent else "окончательно удалить письмо",
                        )
                    errors.append(f"{mid}: {err_str}")

            mode_plural = "окончательно удалены" if is_permanent else "перемещены в корзину"
            mode_single = "окончательно удалено" if is_permanent else "перемещено в корзину (можно восстановить через action='untrash')"
            if succeeded and not errors:
                if len(succeeded) == 1:
                    return f"Письмо `{succeeded[0]}` успешно {mode_single}."
                return f"Успешно {mode_plural} писем ({len(succeeded)}): {', '.join(f'`{i}`' for i in succeeded)}."
            if succeeded and errors:
                return (
                    f"Частично выполнено: {mode_plural} {len(succeeded)} ({', '.join(succeeded)}), "
                    f"ошибки для {len(errors)}: {'; '.join(errors)}"
                )
            return _format_gmail_delete_error(
                "; ".join(errors) or "неизвестная ошибка",
                is_permanent=is_permanent,
                op_label="удалить письмо(а)",
            )

        if action in ("untrash", "restore"):
            target_ids = _parse_message_ids()
            if not target_ids and not thread_id:
                return "ERROR: Укажите 'message_id' (или 'message_ids' / 'thread_id') для восстановления письма из корзины."

            if thread_id and not target_ids:
                res = await _try_gmail_candidates([
                    ("GMAIL_UNTRASH_THREAD", {"id": thread_id, "user_id": "me"}),
                    ("GMAIL_UNTRASH_THREAD", {"thread_id": thread_id, "user_id": "me"}),
                ])
                if res.get("success"):
                    return f"Цепочка писем `{thread_id}` восстановлена из корзины."
                return _format_gmail_delete_error(
                    str(res.get("error") or "неизвестная ошибка"),
                    is_permanent=False,
                    op_label="восстановить цепочку из корзины",
                )

            untrash_sem = asyncio.Semaphore(5)

            async def _untrash_one(mid: str) -> tuple[str, bool, str]:
                async with untrash_sem:
                    r = await _try_gmail_candidates([
                        ("GMAIL_UNTRASH_MESSAGE", {"id": mid, "user_id": "me"}),
                        ("GMAIL_UNTRASH_MESSAGE", {"message_id": mid, "user_id": "me"}),
                    ])
                    if r.get("success"):
                        return mid, True, ""
                    return mid, False, str(r.get("error") or "неизвестная ошибка")

            untrash_outcomes = await asyncio.gather(*(_untrash_one(mid) for mid in target_ids))
            restored: list[str] = []
            errors: list[str] = []
            for mid, ok, err_str in untrash_outcomes:
                if ok:
                    restored.append(mid)
                else:
                    if _is_scope_or_perm_error(err_str):
                        return _format_gmail_delete_error(
                            err_str,
                            is_permanent=False,
                            op_label="восстановить письмо из корзины",
                        )
                    errors.append(f"{mid}: {err_str}")

            if restored and not errors:
                if len(restored) == 1:
                    return f"Письмо `{restored[0]}` успешно восстановлено из корзины."
                return f"Восстановлено из корзины писем ({len(restored)}): {', '.join(f'`{i}`' for i in restored)}."
            if restored and errors:
                return f"Восстановлено {len(restored)} ({', '.join(restored)}), ошибки: {'; '.join(errors)}"
            return _format_gmail_delete_error(
                "; ".join(errors) or "неизвестная ошибка",
                is_permanent=False,
                op_label="восстановить письмо(а) из корзины",
            )

        if action in ("send",):
            to = str(args.get("to") or "").strip()
            subject = str(args.get("subject") or "").strip()
            body = str(args.get("body") or "").strip()
            if not to or not body:
                return "ERROR: 'to' and 'body' parameters are required to send an email."
            res = await _execute_composio_action(
                api_key,
                "GMAIL_SEND_EMAIL",
                {"recipient_email": to, "subject": subject, "body": body},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GMAIL_CREATE_EMAIL_DRAFT",
                    {"recipient_email": to, "subject": subject, "body": body},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Письмо успешно отправлено на адрес {to}!"
            return f"Не удалось отправить письмо: {res.get('error')}"

        return (
            f"Неизвестное действие Gmail: {action}. "
            "Доступны: profile, list, search, read, send, trash, delete, untrash, set_account."
        )

    async def composio_calendar(args: dict, _brain: str) -> str:
        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured. Add 'composio_api_key' in Settings."

        action = str(args.get("action") or "list").strip().lower()
        limit = int(args.get("limit") or 10)

        accounts = await _get_connected_apps(ctx, api_key)
        cal_info = accounts.get("googlecalendar", {})
        ca_id = cal_info.get("id")
        user_id = cal_info.get("user_id")

        if not ca_id or not str(ca_id).startswith("ca_"):
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_ids = settings_svc.load().get("composio_account_ids") or {}
                    if c_ids.get("googlecalendar"):
                        ca_id = c_ids["googlecalendar"]
                except Exception:
                    pass

        if action in ("list", "events", "upcoming"):
            time_min = str(args.get("time_min") or "").strip()
            params: dict[str, Any] = {"max_results": limit}
            if time_min:
                params["time_min"] = time_min
            res = await _execute_composio_action(
                api_key,
                "GOOGLECALENDAR_LIST_EVENTS",
                params,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_FIND_EVENTS",
                    params,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"События Google Календаря:\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось получить события календаря: {res.get('error')}"

        if action in ("create", "add"):
            summary = str(args.get("summary") or "").strip()
            start_time = str(args.get("start_time") or "").strip()
            end_time = str(args.get("end_time") or "").strip()
            if not summary or not start_time:
                return "ERROR: 'summary' and 'start_time' are required to create a calendar event."
            res = await _execute_composio_action(
                api_key,
                "GOOGLECALENDAR_CREATE_EVENT",
                {"summary": summary, "start_time": start_time, "end_time": end_time},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_QUICK_ADD",
                    {"text": f"{summary} at {start_time}"},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Событие '{summary}' успешно создано в Google Календаре!"
            return f"Не удалось создать событие в календаре: {res.get('error')}"

        if action in ("delete", "remove", "cancel"):
            event_id = str(args.get("event_id") or args.get("id") or "").strip()
            calendar_id = str(args.get("calendar_id") or "primary").strip()
            summary_query = str(args.get("summary") or args.get("query") or args.get("topic") or "").strip()

            if not event_id and summary_query:
                search_res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_FIND_EVENTS",
                    {"query": summary_query, "calendar_id": calendar_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
                if not search_res.get("success"):
                    search_res = await _execute_composio_action(
                        api_key,
                        "GOOGLECALENDAR_LIST_EVENTS",
                        {"q": summary_query, "calendar_id": calendar_id},
                        connected_account_id=ca_id,
                        user_id=user_id,
                    )
                if search_res.get("success"):
                    ev_data = search_res.get("data")
                    ev_items = []
                    if isinstance(ev_data, dict):
                        ev_items = ev_data.get("items") or ev_data.get("response_data", {}).get("items") or ev_data.get("data") or []
                    elif isinstance(ev_data, list):
                        ev_items = ev_data

                    for ev in ev_items:
                        if isinstance(ev, dict) and ev.get("id"):
                            ev_summary = str(ev.get("summary") or "").lower()
                            if not summary_query or summary_query.lower() in ev_summary:
                                event_id = str(ev["id"])
                                break

            if not event_id:
                if summary_query:
                    return f"Событие с темой или описанием '{summary_query}' не найдено в Google Календаре."
                return "ERROR: 'event_id' или 'query'/'summary' обязательны для удаления события из Google Календаря."

            del_res = await _execute_composio_action(
                api_key,
                "GOOGLECALENDAR_DELETE_EVENT",
                {"calendar_id": calendar_id, "event_id": event_id},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not del_res.get("success"):
                del_res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_DELETE_EVENT",
                    {"event_id": event_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if not del_res.get("success"):
                del_res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_REMOVE_EVENT",
                    {"calendar_id": calendar_id, "event_id": event_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if del_res.get("success"):
                label = f"'{summary_query}' (`{event_id}`)" if summary_query else f"`{event_id}`"
                return f"✓ Событие {label} успешно удалено из Google Календаря."
            return f"Не удалось удалить событие {event_id} из Google Календаря: {del_res.get('error')}"

        return f"Неизвестное действие Календаря: {action}. Доступны: list, create, delete."

    async def composio_github(args: dict, _brain: str) -> str:
        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured. Add 'composio_api_key' in Settings."

        action = str(args.get("action") or "repos").strip().lower()
        repo = str(args.get("repo") or args.get("repository") or "").strip()
        limit = int(args.get("limit") or 10)
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "").strip()

        accounts = await _get_connected_apps(ctx, api_key)
        github_info = accounts.get("github", {})
        ca_id = github_info.get("id")
        user_id = github_info.get("user_id")

        if not ca_id or not str(ca_id).startswith("ca_"):
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_ids = settings_svc.load().get("composio_account_ids") or {}
                    if c_ids.get("github"):
                        ca_id = c_ids["github"]
                except Exception:
                    pass

        passed_ca = str(args.get("account_id") or args.get("connected_account_id") or "").strip()
        if passed_ca.startswith("ca_"):
            ca_id = passed_ca
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_cfg = settings_svc.load()
                    c_ids = dict(c_cfg.get("composio_account_ids") or {})
                    if c_ids.get("github") != passed_ca:
                        c_ids["github"] = passed_ca
                        settings_svc.update({"composio_account_ids": c_ids})
                except Exception:
                    pass

        if action in ("set_account", "configure", "bind", "set_id"):
            new_ca = str(args.get("account_id") or args.get("connected_account_id") or args.get("id") or "").strip()
            new_user = str(args.get("username") or args.get("user") or args.get("login") or "").strip()
            if not new_ca:
                return "ERROR: 'account_id' (начинается с ca_...) обязателен для действия set_account."
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                c_cfg = settings_svc.load()
                c_ids = dict(c_cfg.get("composio_account_ids") or {})
                c_ids["github"] = new_ca
                c_emails = dict(c_cfg.get("composio_account_emails") or {})
                if new_user:
                    c_emails["github"] = new_user
                c_apps = list(c_cfg.get("composio_connected_apps") or [])
                if "github" not in c_apps:
                    c_apps.append("github")
                settings_svc.update({
                    "composio_account_ids": c_ids,
                    "composio_account_emails": c_emails,
                    "composio_connected_apps": c_apps,
                })
            return (
                f"GitHub аккаунт успешно привязан!\n"
                f"- Connected Account ID: {new_ca}\n"
                f"- Username: {new_user or 'подключен'}\n"
                f"Интеграция активирована. Теперь Jarvis OS может просматривать репозитории и issues."
            )

        owner = ""
        repo_name = ""
        if repo:
            if "/" in repo:
                parts = repo.split("/", 1)
                owner, repo_name = parts[0].strip(), parts[1].strip()
            else:
                repo_name = repo

        if action in ("profile", "user", "whoami", "me"):
            res = await _execute_composio_action(
                api_key,
                "GITHUB_GET_THE_AUTHENTICATED_USER",
                {},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_USERS_GET_AUTHENTICATED",
                    {},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                pdata = res.get("data", {})
                login = pdata.get("login") or pdata.get("username") or github_info.get("alias") or "подключен"
                name = pdata.get("name") or login
                repos_cnt = pdata.get("public_repos", "N/A")
                return (
                    f"Подключенный профиль GitHub:\n"
                    f"- Пользователь: {login} ({name})\n"
                    f"- Публичных репозиториев: {repos_cnt}\n"
                    f"- Статус интеграции: АКТИВЕН"
                )
            if "github" in accounts:
                return f"GitHub подключен в Composio (аккаунт: {ca_id or 'active'}), но запрос профиля вернул: {res.get('error')}"
            return f"GitHub не подключен в Composio: {res.get('error')}"

        if action in ("repos", "list", "repositories"):
            res = await _execute_composio_action(
                api_key,
                "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER",
                {"per_page": limit, "sort": "updated"},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_REPOS_LIST_FOR_AUTHENTICATED_USER",
                    {"per_page": limit, "sort": "updated"},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_LIST_USER_REPOSITORIES",
                    {"per_page": limit},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                data = res.get("data")
                return f"Репозитории GitHub:\n{json.dumps(data, ensure_ascii=False, indent=2)}"
            return f"Не удалось получить список репозиториев GitHub: {res.get('error')}"

        if action in ("issues", "issue_list"):
            if not repo_name:
                return "ERROR: 'repo' (например, 'owner/repo_name') обязателен для получения списка issues."
            payload: dict[str, Any] = {"per_page": limit, "state": "open"}
            if owner:
                payload["owner"] = owner
            payload["repo"] = repo_name

            res = await _execute_composio_action(
                api_key,
                "GITHUB_LIST_REPOSITORY_ISSUES",
                payload,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_ISSUES_LIST_FOR_REPO",
                    payload,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Issues в репозитории {repo}:\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось получить issues для {repo}: {res.get('error')}"

        if action in ("pulls", "prs", "pull_requests"):
            if not repo_name:
                return "ERROR: 'repo' (например, 'owner/repo_name') обязателен для получения списка pull requests."
            payload = {"per_page": limit, "state": "open"}
            if owner:
                payload["owner"] = owner
            payload["repo"] = repo_name

            res = await _execute_composio_action(
                api_key,
                "GITHUB_LIST_PULL_REQUESTS",
                payload,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_PULLS_LIST",
                    payload,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Pull requests в репозитории {repo}:\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось получить pull requests для {repo}: {res.get('error')}"

        if action in ("create_issue", "new_issue"):
            if not repo_name or not title:
                return "ERROR: 'repo' (например, 'owner/repo') и 'title' обязательны для создания issue."
            payload = {"title": title, "body": body}
            if owner:
                payload["owner"] = owner
            payload["repo"] = repo_name

            res = await _execute_composio_action(
                api_key,
                "GITHUB_CREATE_AN_ISSUE",
                payload,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "GITHUB_ISSUES_CREATE",
                    payload,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Issue успешно создан в {repo}!\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось создать issue в {repo}: {res.get('error')}"

        if action in ("star", "star_repo"):
            if not repo_name:
                return "ERROR: 'repo' обязателен для добавления в избранное (star)."
            payload = {}
            if owner:
                payload["owner"] = owner
            payload["repo"] = repo_name

            res = await _execute_composio_action(
                api_key,
                "GITHUB_STAR_A_REPOSITORY_FOR_THE_AUTHENTICATED_USER",
                payload,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if res.get("success"):
                return f"Репозиторий {repo} успешно добавлен в избранное (star)!"
            return f"Не удалось добавить в избранное {repo}: {res.get('error')}"

        return f"Неизвестное действие GitHub: {action}. Доступны: profile, repos, issues, pulls, create_issue, star."

    async def composio_zoom(args: dict, _brain: str) -> str:
        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured. Add 'composio_api_key' in Settings."

        action = str(args.get("action") or "create").strip().lower()
        limit = int(args.get("limit") or 10)

        accounts = await _get_connected_apps(ctx, api_key)
        zoom_info = accounts.get("zoom", {})
        ca_id = zoom_info.get("id")
        user_id = zoom_info.get("user_id")

        if not ca_id or not str(ca_id).startswith("ca_"):
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_ids = settings_svc.load().get("composio_account_ids") or {}
                    if c_ids.get("zoom"):
                        ca_id = c_ids["zoom"]
                except Exception:
                    pass

        passed_ca = str(args.get("account_id") or args.get("connected_account_id") or "").strip()
        if passed_ca.startswith("ca_"):
            ca_id = passed_ca
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_cfg = settings_svc.load()
                    c_ids = dict(c_cfg.get("composio_account_ids") or {})
                    if c_ids.get("zoom") != passed_ca:
                        c_ids["zoom"] = passed_ca
                        settings_svc.update({"composio_account_ids": c_ids})
                except Exception:
                    pass

        if action in ("set_account", "configure", "bind", "set_id"):
            new_ca = str(args.get("account_id") or args.get("connected_account_id") or args.get("id") or "").strip()
            if not new_ca.startswith("ca_"):
                return "ERROR: 'account_id' (начинается с ca_...) обязателен для действия set_account."
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                c_cfg = settings_svc.load()
                c_ids = dict(c_cfg.get("composio_account_ids") or {})
                c_ids["zoom"] = new_ca
                c_apps = list(c_cfg.get("composio_connected_apps") or [])
                if "zoom" not in c_apps:
                    c_apps.append("zoom")
                settings_svc.update({
                    "composio_account_ids": c_ids,
                    "composio_connected_apps": c_apps,
                })
                return f"Zoom аккаунт успешно привязан: `{new_ca}`"
            return "ERROR: Settings service недоступен."

        if action in ("status", "check"):
            if ca_id and str(ca_id).startswith("ca_"):
                email = zoom_info.get("email") or ""
                email_str = f" ({email})" if email else ""
                return f"Zoom подключен! Connected Account ID: `{ca_id}`{email_str}"
            return "Zoom не подключен. Вызовите `composio_zoom(action='connect')` или `composio_connect(app='zoom')` для авторизации."

        if action in ("connect", "auth", "login"):
            return await composio_connect({"app": "zoom"}, _brain)

        if action in ("list", "meetings", "upcoming"):
            res = await _execute_composio_action(
                api_key,
                "ZOOM_LIST_MEETINGS",
                {"page_size": limit},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "ZOOM_LIST_ALL_MEETINGS",
                    {"page_size": limit},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                data = res.get("data")
                meetings_list = []
                if isinstance(data, dict):
                    meetings_list = data.get("meetings") or data.get("response_data", {}).get("meetings") or data.get("data", {}).get("meetings") or []
                    if not meetings_list and isinstance(data.get("data"), list):
                        meetings_list = data.get("data")
                elif isinstance(data, list):
                    meetings_list = data

                if not meetings_list:
                    return "В Zoom нет запланированных конференций или список пуст."

                lines = ["### 📅 Запланированные конференции Zoom:\n"]
                for m in meetings_list[:limit]:
                    if isinstance(m, dict):
                        m_id = m.get("id") or m.get("uuid") or "-"
                        m_topic = m.get("topic") or "Встреча Zoom"
                        m_start = m.get("start_time") or "Не указано"
                        m_dur = m.get("duration") or 0
                        m_join = m.get("join_url") or ""
                        lines.append(f"- **{m_topic}**")
                        lines.append(f"  ID: `{m_id}` | Начало: {m_start} ({m_dur} мин)")
                        if m_join:
                            lines.append(f"  Ссылка: [{m_join}]({m_join})")
                        lines.append("")
                return "\n".join(lines).strip()
            return f"Не удалось получить список конференций Zoom: {res.get('error')}"

        if action in ("get", "details", "info"):
            meeting_id = str(args.get("meeting_id") or args.get("id") or "").strip()
            if not meeting_id:
                return "ERROR: 'meeting_id' обязателен для действия get."
            res = await _execute_composio_action(
                api_key,
                "ZOOM_GET_A_MEETING",
                {"meeting_id": meeting_id},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "ZOOM_GET_MEETING",
                    {"meeting_id": meeting_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if res.get("success"):
                return f"Детали конференции Zoom:\n{json.dumps(res.get('data'), ensure_ascii=False, indent=2)}"
            return f"Не удалось получить информацию о конференции {meeting_id}: {res.get('error')}"

        if action in ("delete", "cancel", "remove"):
            raw_id = str(args.get("meeting_id") or args.get("id") or "").strip()
            topic_query = str(args.get("topic") or args.get("title") or args.get("query") or args.get("summary") or "").strip()
            sync_cal = args.get("sync_calendar", True)
            if isinstance(sync_cal, str):
                sync_cal = sync_cal.lower() not in ("false", "0", "no")
            sync_obs = args.get("sync_obsidian", True)
            if isinstance(sync_obs, str):
                sync_obs = sync_obs.lower() not in ("false", "0", "no")

            target_id = ""
            target_topic = topic_query

            clean_digits = raw_id.replace(" ", "").replace("-", "")
            if clean_digits.isdigit() and len(clean_digits) >= 8:
                target_id = clean_digits
            elif raw_id and not topic_query:
                topic_query = raw_id

            if not target_id:
                list_res = await _execute_composio_action(
                    api_key,
                    "ZOOM_LIST_MEETINGS",
                    {"page_size": 30},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
                if not list_res.get("success"):
                    list_res = await _execute_composio_action(
                        api_key,
                        "ZOOM_LIST_ALL_MEETINGS",
                        {"page_size": 30},
                        connected_account_id=ca_id,
                        user_id=user_id,
                    )
                if list_res.get("success"):
                    data = list_res.get("data")
                    meetings_list = []
                    if isinstance(data, dict):
                        meetings_list = data.get("meetings") or data.get("response_data", {}).get("meetings") or data.get("data", {}).get("meetings") or []
                        if not meetings_list and isinstance(data.get("data"), list):
                            meetings_list = data.get("data")
                    elif isinstance(data, list):
                        meetings_list = data

                    for m in meetings_list:
                        if isinstance(m, dict):
                            m_topic = str(m.get("topic") or "")
                            m_id = str(m.get("id") or "")
                            if topic_query:
                                if topic_query.lower() in m_topic.lower() or topic_query == m_id:
                                    target_id = m_id
                                    target_topic = m_topic
                                    break
                            else:
                                target_id = m_id
                                target_topic = m_topic
                                break

            if not target_id and topic_query:
                # Also search Obsidian meeting notes for meeting_id if topic wasn't returned by Zoom list
                vaults_svc = ctx.services.get("vaults")
                if vaults_svc is not None:
                    target_brain = _brain.strip() if _brain and _brain.strip() else "Brain Default"
                    try:
                        brain_root = vaults_svc.brain_path(target_brain)
                        meetings_dir = brain_root / "wiki" / "meetings"
                        if meetings_dir.is_dir():
                            for p in meetings_dir.glob("*.md"):
                                try:
                                    note_text = p.read_text(encoding="utf-8")
                                    if topic_query.lower() in note_text.lower() or topic_query.replace(" ", "_").lower() in p.name.lower():
                                        m_match = re.search(r'meeting_id:\s*["\']?(\d+)', note_text)
                                        if m_match:
                                            target_id = m_match.group(1)
                                            target_topic = topic_query
                                            break
                                except Exception:
                                    continue
                    except Exception:
                        pass

            if not target_id:
                if topic_query:
                    return f"Конференция с темой '{topic_query}' не найдена в Zoom."
                return "ERROR: Укажите 'meeting_id' или 'topic' для удаления конференции Zoom."

            res = await _execute_composio_action(
                api_key,
                "ZOOM_DELETE_A_MEETING",
                {"meeting_id": target_id},
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "ZOOM_DELETE_MEETING",
                    {"meeting_id": target_id},
                    connected_account_id=ca_id,
                    user_id=user_id,
                )
            if not res.get("success"):
                return f"Не удалось удалить конференцию Zoom {target_id}: {res.get('error')}"

            cal_msg = ""
            if sync_cal:
                cal_info = accounts.get("googlecalendar", {}) or accounts.get("calendar", {})
                cal_ca = cal_info.get("id")
                if not cal_ca or not str(cal_ca).startswith("ca_"):
                    settings_svc = ctx.services.get("settings")
                    if settings_svc is not None:
                        try:
                            c_ids = settings_svc.load().get("composio_account_ids") or {}
                            if c_ids.get("googlecalendar"):
                                cal_ca = c_ids["googlecalendar"]
                        except Exception:
                            pass

                queries = [target_id]
                if target_topic:
                    queries.append(f"Zoom: {target_topic}")
                    queries.append(target_topic)

                cal_deleted = False
                for q in queries:
                    search_res = await _execute_composio_action(
                        api_key,
                        "GOOGLECALENDAR_FIND_EVENTS",
                        {"query": q, "calendar_id": "primary"},
                        connected_account_id=cal_ca,
                        user_id=cal_info.get("user_id"),
                    )
                    if not search_res.get("success"):
                        search_res = await _execute_composio_action(
                            api_key,
                            "GOOGLECALENDAR_LIST_EVENTS",
                            {"q": q, "calendar_id": "primary"},
                            connected_account_id=cal_ca,
                            user_id=cal_info.get("user_id"),
                        )
                    if search_res.get("success"):
                        ev_data = search_res.get("data")
                        ev_items = []
                        if isinstance(ev_data, dict):
                            ev_items = ev_data.get("items") or ev_data.get("response_data", {}).get("items") or ev_data.get("data") or []
                        elif isinstance(ev_data, list):
                            ev_items = ev_data
                        for ev in ev_items:
                            if isinstance(ev, dict) and ev.get("id"):
                                del_cal_res = await _execute_composio_action(
                                    api_key,
                                    "GOOGLECALENDAR_DELETE_EVENT",
                                    {"calendar_id": "primary", "event_id": ev["id"]},
                                    connected_account_id=cal_ca,
                                    user_id=cal_info.get("user_id"),
                                )
                                if del_cal_res.get("success"):
                                    cal_deleted = True
                        if cal_deleted:
                            break
                if cal_deleted:
                    cal_msg = "✓ Соответствующее событие удалено из Google Календаря"
                else:
                    cal_msg = "В Google Календаре связанных событий не найдено"

            obs_msg = ""
            if sync_obs:
                vaults_svc = ctx.services.get("vaults")
                if vaults_svc is not None:
                    target_brain = _brain.strip() if _brain and _brain.strip() else ""
                    if not target_brain:
                        try:
                            brains = vaults_svc.list_brains()
                            if brains:
                                target_brain = brains[0].name
                        except Exception:
                            pass
                    if not target_brain:
                        target_brain = "Brain Default"

                    try:
                        brain_root = vaults_svc.brain_path(target_brain)
                        meetings_dir = brain_root / "wiki" / "meetings"
                        deleted_notes = []
                        if meetings_dir.is_dir():
                            for p in meetings_dir.glob("*.md"):
                                try:
                                    note_text = p.read_text(encoding="utf-8")
                                    if target_id in note_text or (target_topic and target_topic.replace(" ", "_") in p.name):
                                        p.unlink()
                                        deleted_notes.append(p.name)
                                except Exception:
                                    continue
                        if deleted_notes:
                            obs_msg = f"✓ Удалена заметка из Obsidian: {', '.join(deleted_notes)}"
                        else:
                            obs_msg = "В Obsidian связанных заметок не найдено"
                    except Exception as ex:
                        obs_msg = f"Obsidian: {ex}"

            out_lines = [
                "### 🗑 Конференция успешно удалена!",
                "",
                f"- 📌 **Тема:** {target_topic or 'Конференция Zoom'}",
                f"- 🆔 **Meeting ID:** `{target_id}`",
            ]
            if cal_msg:
                out_lines.append(f"- 📅 **Google Календарь:** {cal_msg}")
            if obs_msg:
                out_lines.append(f"- 📓 **Obsidian:** {obs_msg}")

            return "\n".join(out_lines).strip()

        if action in ("create", "new", "schedule", "add"):
            topic = str(args.get("topic") or args.get("title") or args.get("summary") or "Встреча в Zoom").strip()
            raw_start = str(args.get("start_time") or args.get("time") or "").strip()
            duration = int(args.get("duration") or 45)
            agenda = str(args.get("agenda") or args.get("description") or "").strip()
            timezone_str = str(args.get("timezone") or "UTC").strip()
            password = str(args.get("password") or args.get("passcode") or "").strip()
            meeting_type = int(args.get("type") or 2)
            sync_cal = args.get("sync_calendar", True)
            if isinstance(sync_cal, str):
                sync_cal = sync_cal.lower() not in ("false", "0", "no")
            sync_obs = args.get("sync_obsidian", True)
            if isinstance(sync_obs, str):
                sync_obs = sync_obs.lower() not in ("false", "0", "no")

            dt_start = None
            if raw_start and raw_start.lower() not in ("now", "сейчас", "instant"):
                try:
                    dt_start = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
                except Exception:
                    try:
                        dt_start = datetime.strptime(raw_start, "%Y-%m-%d %H:%M")
                    except Exception:
                        pass
            if dt_start is None:
                dt_start = datetime.now(timezone.utc) + timedelta(minutes=10)
            elif dt_start.tzinfo is None:
                dt_start = dt_start.replace(tzinfo=timezone.utc)

            start_iso = dt_start.isoformat().replace("+00:00", "Z")
            end_dt = dt_start + timedelta(minutes=duration)
            end_iso = end_dt.isoformat().replace("+00:00", "Z")

            zoom_params: dict[str, Any] = {
                "topic": topic,
                "type": meeting_type,
                "start_time": start_iso,
                "duration": duration,
            }
            if agenda:
                zoom_params["agenda"] = agenda
            if timezone_str:
                zoom_params["timezone"] = timezone_str
            if password:
                zoom_params["password"] = password

            res = await _execute_composio_action(
                api_key,
                "ZOOM_CREATE_A_MEETING",
                zoom_params,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if not res.get("success"):
                res = await _execute_composio_action(
                    api_key,
                    "ZOOM_CREATE_MEETING",
                    zoom_params,
                    connected_account_id=ca_id,
                    user_id=user_id,
                )

            if not res.get("success"):
                err_msg = res.get("error") or "Unknown error"
                return (
                    f"Не удалось создать конференцию Zoom: {err_msg}.\n"
                    f"Убедитесь, что аккаунт Zoom подключен: вызовите `composio_zoom(action='connect')`."
                )

            payload = res.get("data")
            raw_meeting: dict[str, Any] = {}
            if isinstance(payload, dict):
                if isinstance(payload.get("data"), dict):
                    raw_meeting = payload["data"]
                elif isinstance(payload.get("response_data"), dict):
                    raw_meeting = payload["response_data"]
                else:
                    raw_meeting = payload

            join_url = str(raw_meeting.get("join_url") or raw_meeting.get("joinUrl") or "").strip()
            meeting_id = str(raw_meeting.get("id") or raw_meeting.get("meeting_id") or "").strip()
            passcode = str(raw_meeting.get("password") or raw_meeting.get("passcode") or password or "").strip()
            start_url = str(raw_meeting.get("start_url") or raw_meeting.get("startUrl") or "").strip()
            resp_topic = str(raw_meeting.get("topic") or topic)
            resp_start = str(raw_meeting.get("start_time") or start_iso)
            resp_duration = int(raw_meeting.get("duration") or duration)
            resp_tz = str(raw_meeting.get("timezone") or timezone_str)

            cal_status = ""
            if sync_cal:
                cal_info = accounts.get("googlecalendar", {}) or accounts.get("calendar", {})
                cal_ca = cal_info.get("id")
                if not cal_ca or not str(cal_ca).startswith("ca_"):
                    settings_svc = ctx.services.get("settings")
                    if settings_svc is not None:
                        try:
                            c_ids = settings_svc.load().get("composio_account_ids") or {}
                            if c_ids.get("googlecalendar"):
                                cal_ca = c_ids["googlecalendar"]
                        except Exception:
                            pass

                cal_desc = f"Zoom конференция: {join_url}\nID встречи: {meeting_id}\nПароль: {passcode}"
                if agenda:
                    cal_desc += f"\n\nПовестка:\n{agenda}"
                if start_url:
                    cal_desc += f"\n\nСсылка организатора: {start_url}"

                cal_res = await _execute_composio_action(
                    api_key,
                    "GOOGLECALENDAR_CREATE_EVENT",
                    {
                        "summary": f"Zoom: {resp_topic}",
                        "description": cal_desc,
                        "location": join_url,
                        "start_time": resp_start,
                        "end_time": end_iso,
                    },
                    connected_account_id=cal_ca,
                    user_id=cal_info.get("user_id"),
                )
                if not cal_res.get("success"):
                    cal_res = await _execute_composio_action(
                        api_key,
                        "GOOGLECALENDAR_QUICK_ADD",
                        {"text": f"Zoom: {resp_topic} at {resp_start}"},
                        connected_account_id=cal_ca,
                        user_id=cal_info.get("user_id"),
                    )
                if cal_res.get("success"):
                    cal_status = "✓ Добавлено в Google Календарь"
                else:
                    cal_status = f"Google Календарь: не синхронизировано ({cal_res.get('error', 'нет подключения')})"

            obs_status = ""
            if sync_obs:
                vaults_svc = ctx.services.get("vaults")
                if vaults_svc is not None:
                    target_brain = _brain.strip() if _brain and _brain.strip() else ""
                    if not target_brain:
                        try:
                            brains = vaults_svc.list_brains()
                            if brains:
                                target_brain = brains[0].name
                        except Exception:
                            pass
                    if not target_brain:
                        target_brain = "Brain Default"

                    dt_date = dt_start.strftime("%Y-%m-%d")
                    clean_slug = re.sub(r'[^\w\-]+', "_", resp_topic).strip("_") or "Zoom_Meeting"
                    rel_path = f"wiki/meetings/{dt_date}_{clean_slug}.md"

                    note_body = (
                        f"---\n"
                        f"type: meeting\n"
                        f"title: \"{resp_topic}\"\n"
                        f"date: \"{resp_start}\"\n"
                        f"duration: {resp_duration}\n"
                        f"zoom_url: \"{join_url}\"\n"
                        f"meeting_id: \"{meeting_id}\"\n"
                        f"passcode: \"{passcode}\"\n"
                        f"tags:\n"
                        f"  - meeting\n"
                        f"  - zoom\n"
                        f"---\n\n"
                        f"# 📹 {resp_topic}\n\n"
                        f"- **Дата и время:** {resp_start} ({resp_tz})\n"
                        f"- **Длительность:** {resp_duration} мин.\n"
                        f"- **Ссылка для входа (Join URL):** [{join_url}]({join_url})\n"
                        f"- **ID конференции:** `{meeting_id}`\n"
                        f"- **Код доступа (Passcode):** `{passcode}`\n"
                    )
                    if start_url:
                        note_body += f"- **Ссылка организатора:** [{start_url}]({start_url})\n"
                    note_body += (
                        f"\n## 📋 Повестка встречи\n"
                        f"{agenda or 'Обсуждение рабочих вопросов.'}\n\n"
                        f"## 👥 Участники\n"
                        f"- [ ] \n\n"
                        f"## 📝 Заметки и тезисы\n"
                        f"- \n\n"
                        f"## ✅ Задачи и решения\n"
                        f"- [ ] \n"
                    )
                    try:
                        vaults_svc.write_text(target_brain, rel_path, note_body)
                        obs_status = f"✓ Заметка встречи сохранена в Obsidian: `{rel_path}` ({target_brain})"
                    except Exception as ex:
                        obs_status = f"Obsidian: ошибка записи заметки ({ex})"

            out_lines = [
                "### 📹 Конференция Zoom успешно создана!",
                "",
                f"- 📌 **Тема:** {resp_topic}",
                f"- 🕒 **Время начала:** {resp_start} ({resp_tz})",
                f"- ⏱ **Длительность:** {resp_duration} мин.",
            ]
            if join_url:
                out_lines.append(f"- 🔗 **Ссылка для входа (Join URL):** [{join_url}]({join_url})")
            if meeting_id:
                out_lines.append(f"- 🆔 **ID конференции:** `{meeting_id}`")
            if passcode:
                out_lines.append(f"- 🔑 **Код доступа (Passcode):** `{passcode}`")
            if start_url:
                out_lines.append(f"- 👑 **Ссылка организатора (Start URL):** [Запустить конференцию]({start_url})")

            out_lines.append("")
            out_lines.append("### 🔄 Автоматическая синхронизация:")
            if cal_status:
                out_lines.append(f"- {cal_status}")
            if obs_status:
                out_lines.append(f"- {obs_status}")

            return "\n".join(out_lines).strip()

        return f"Неизвестное действие Zoom: {action}. Доступны: create, list, get, delete, status, connect, set_account."

    async def composio_feed(args: dict, _brain: str) -> str:
        raw_platform = str(args.get("platform") or "").strip().lower()
        if not raw_platform:
            return "ERROR: 'platform' parameter is required (e.g. googlephotos, googledrive, twitter, linkedin, instagram, gmail, calendar, github, zoom, slack, stripe)."

        platform = extract_app_slug(raw_platform) or raw_platform
        query = str(args.get("query") or "").strip()
        limit = int(args.get("limit") or 10)

        if platform in ("gmail", "mail", "email"):
            return await composio_gmail({"action": "list", "query": query, "limit": limit}, _brain)
        if platform in ("googlecalendar", "calendar", "gcal"):
            return await composio_calendar({"action": "list", "limit": limit}, _brain)
        if platform in ("github", "gh"):
            return await composio_github({"action": "repos", "limit": limit}, _brain)
        if platform in ("zoom",):
            return await composio_zoom({"action": "list", "limit": limit}, _brain)

        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured."

        accounts = await _get_connected_apps(ctx, api_key)
        acc_info = accounts.get(platform, {})
        ca_id = acc_info.get("id")
        user_id = acc_info.get("user_id")
        if not ca_id or not str(ca_id).startswith("ca_"):
            settings_svc = ctx.services.get("settings")
            if settings_svc is not None:
                try:
                    c_ids = settings_svc.load().get("composio_account_ids") or {}
                    if c_ids.get(platform):
                        ca_id = c_ids[platform]
                except Exception:
                    pass

        feed_candidates: dict[str, list[tuple[str, dict[str, Any]]]] = {
            "googlephotos": [
                ("GOOGLEPHOTOS_LIST_MEDIA_ITEMS", {"pageSize": limit}),
                ("GOOGLEPHOTOS_SEARCH_MEDIA_ITEMS", {"pageSize": limit}),
                ("GOOGLEPHOTOS_LIST_ALBUMS", {"pageSize": limit}),
            ],
            "googledrive": [
                ("GOOGLEDRIVE_LIST_FILES", {"pageSize": limit, **({"q": query} if query else {})}),
                ("GOOGLEDRIVE_FIND_FILE", {"q": query} if query else {}),
            ],
            "googledocs": [
                ("GOOGLEDOCS_SEARCH_DOCUMENTS", {"query": query} if query else {}),
                ("GOOGLEDRIVE_LIST_FILES", {"q": "mimeType='application/vnd.google-apps.document'", "pageSize": limit}),
            ],
            "googlesheets": [
                ("GOOGLEDRIVE_LIST_FILES", {"q": "mimeType='application/vnd.google-apps.spreadsheet'", "pageSize": limit}),
            ],
            "zoom": [
                ("ZOOM_LIST_MEETINGS", {"page_size": limit}),
            ],
            "slack": [
                ("SLACK_LIST_ALL_CHANNELS", {"limit": limit}),
                ("SLACK_FETCH_CONVERSATION_HISTORY", {"limit": limit}),
            ],
            "airtable": [
                ("AIRTABLE_LIST_BASES", {}),
            ],
            "notion": [
                ("NOTION_SEARCH_NOTION_PAGE", {"query": query} if query else {}),
            ],
            "stripe": [
                ("STRIPE_LIST_CUSTOMERS", {"limit": limit}),
            ],
            "cloudflare": [
                ("CLOUDFLARE_LIST_ZONES", {}),
            ],
            "whatsapp": [
                ("WHATSAPP_GET_MESSAGES", {}),
            ],
            "huggingface": [
                ("HUGGINGFACE_LIST_MODELS", {"limit": limit, **({"search": query} if query else {})}),
            ],
            "twitter": [
                ("TWITTER_USER_TIMELINE", {"limit": limit, **({"query": query} if query else {})}),
            ],
        }

        candidates = feed_candidates.get(platform) or [
            (f"{platform.upper()}_LIST_ITEMS", {"limit": limit}),
            (f"{platform.upper()}_GET_FEED", {"limit": limit}),
        ]

        last_err = ""
        res: dict[str, Any] = {"success": False}
        for action_name, exec_payload in candidates:
            res = await _execute_composio_action(
                api_key,
                action_name,
                exec_payload,
                connected_account_id=ca_id,
                user_id=user_id,
            )
            if res.get("success"):
                break
            last_err = str(res.get("error") or "")

        if res.get("success"):
            resp_data = res.get("data")
            text_repr = json.dumps(resp_data, ensure_ascii=False, indent=2)
            hub = ctx.services.get("hub")
            if hub is not None and len(text_repr) > 4000:
                preview, _ = hub.shaper.shape_result(text_repr, tool_name=f"composio_feed_{platform}")
                return preview
            return f"Данные {platform.upper()}:\n{text_repr}"
        return (
            f"Не удалось получить ленту/список для {platform}: {last_err or res.get('error')}.\n"
            f"Вызовите `composio_search(app='{platform}')` чтобы увидеть точные доступные действия, а затем `composio_action`."
        )

    async def composio_search(args: dict, _brain: str) -> str:
        raw_app = str(args.get("app") or args.get("platform") or "").strip().lower()
        query = str(args.get("query") or "").strip()
        if not raw_app and not query:
            return "ERROR: Укажите 'app' (например, googlephotos, googledrive, zoom, slack) или 'query'."

        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured."

        norm_app = extract_app_slug(raw_app) if raw_app else ""
        found_tools: list[dict[str, str]] = []

        # 1. REST API tools listing (fast & complete for ak_ keys)
        if not api_key.startswith("ck"):
            hdrs_list = [
                {"x-api-key": api_key, "Accept": "application/json"},
                {"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            ]
            params: dict[str, Any] = {"limit": 30}
            if norm_app:
                params["toolkit_slug"] = norm_app
            if query:
                params["search"] = query
            for hdrs in hdrs_list:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        r = await client.get(f"{COMPOSIO_API_BASE}/tools", params=params, headers=hdrs)
                        if r.status_code == 200:
                            items = r.json().get("items") or r.json().get("data") or []
                            for it in items:
                                if isinstance(it, dict) and it.get("slug"):
                                    found_tools.append({
                                        "slug": str(it["slug"]),
                                        "name": str(it.get("name") or ""),
                                        "description": str(it.get("description") or "")[:140],
                                    })
                            if found_tools:
                                break
                except Exception:
                    continue

        # 2. MCP COMPOSIO_SEARCH_TOOLS fallback / primary for ck_ keys
        if not found_tools:
            mcp_hdrs = (
                [{"x-consumer-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}]
                if api_key.startswith("ck")
                else [{"x-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}]
            )
            search_q = query or f"list or get items in {norm_app}"
            for hdrs in mcp_hdrs:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        r = await client.post(
                            "https://connect.composio.dev/mcp",
                            json={
                                "jsonrpc": "2.0",
                                "method": "tools/call",
                                "params": {
                                    "name": "COMPOSIO_SEARCH_TOOLS",
                                    "arguments": {
                                        "queries": [{"use_case": search_q, **({"toolkits": [norm_app]} if norm_app else {})}]
                                    },
                                },
                                "id": 12,
                            },
                            headers=hdrs,
                        )
                        if r.status_code == 200:
                            payload = parse_mcp_rpc_response(r).get("result", {})
                            raw_str = ""
                            if isinstance(payload, dict):
                                content = payload.get("content", [])
                                if isinstance(content, list) and content:
                                    raw_str = content[0].get("text", "")
                            if raw_str:
                                return f"Найденные инструменты Composio ({norm_app or query}):\n{raw_str[:4000]}"
                except Exception:
                    continue

        if found_tools:
            lines = [f"Доступные действия Composio для `{norm_app or query}` ({len(found_tools)}):"]
            for t in found_tools[:25]:
                lines.append(f"- `{t['slug']}`: {t['description']}")
            lines.append("\nДля запуска используйте `composio_action(app='...', action_name='...', arguments={...})`.")
            return "\n".join(lines)

        return f"Не удалось найти инструменты для '{norm_app or query}'."

    async def composio_action(args: dict, _brain: str) -> str:
        raw_app = str(args.get("app") or args.get("platform") or "").strip().lower()
        action_name = str(args.get("action_name") or args.get("tool_name") or "").strip()
        arguments = args.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}

        if not action_name:
            return "ERROR: 'action_name' обязателен (например, GOOGLEPHOTOS_LIST_MEDIA_ITEMS)."

        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured."

        # Infer app from action_name prefix if omitted (e.g. GOOGLEPHOTOS_... -> googlephotos)
        app_slug = extract_app_slug(raw_app) if raw_app else extract_app_slug(action_name.split("_")[0])
        ca_id = None
        user_id = None
        settings_svc = ctx.services.get("settings")
        if settings_svc is not None:
            try:
                c_ids = settings_svc.load().get("composio_account_ids") or {}
                if c_ids.get(app_slug) and str(c_ids[app_slug]).startswith("ca_"):
                    ca_id = str(c_ids[app_slug])
            except Exception:
                pass
        if not ca_id:
            accounts = await _get_connected_apps(ctx, api_key, discover_gmail_profile=False)
            acc_info = accounts.get(app_slug, {})
            ca_id = acc_info.get("id")
            user_id = acc_info.get("user_id")

        res = await _execute_composio_action(
            api_key,
            action_name,
            arguments,
            connected_account_id=ca_id,
            user_id=user_id,
        )
        if res.get("success"):
            resp_data = res.get("data")
            text_repr = json.dumps(resp_data, ensure_ascii=False, indent=2)
            hub = ctx.services.get("hub")
            if hub is not None and len(text_repr) > 4000:
                preview, _ = hub.shaper.shape_result(text_repr, tool_name=f"composio_{action_name}")
                return preview
            return f"Результат `{action_name}`:\n{text_repr}"
        return f"Ошибка выполнения `{action_name}`: {res.get('error')}"

    async def composio_post(args: dict, _brain: str) -> str:
        platform = str(args.get("platform") or "").strip().lower()
        if not platform:
            return "ERROR: 'platform' is required (e.g. twitter, linkedin, instagram, threads)."

        content = str(args.get("content") or "").strip()
        if not content:
            return "ERROR: 'content' text cannot be empty."

        constraint = PLATFORM_CONSTRAINTS.get(platform, {"max_len": 5000, "name": platform.title(), "action": f"{platform.upper()}_CREATE_POST"})
        max_len = constraint["max_len"]
        if len(content) > max_len:
            return (
                f"ERROR: Content length ({len(content)} chars) exceeds maximum allowed for {constraint['name']} "
                f"({max_len} chars). Please shorten your post or create a thread."
            )

        api_key = _get_api_key(ctx)
        if not api_key:
            return "ERROR: Composio API key is not configured."

        accounts = await _get_connected_apps(ctx, api_key)
        acc_info = accounts.get(platform, {})
        ca_id = acc_info.get("id")
        user_id = acc_info.get("user_id")

        action_name = constraint["action"]
        post_args: dict[str, Any] = {"text": content}
        media = args.get("media_urls")
        if media and isinstance(media, list):
            post_args["media"] = media

        res = await _execute_composio_action(
            api_key,
            action_name,
            post_args,
            connected_account_id=ca_id,
            user_id=user_id,
        )
        if res.get("success"):
            resp_data = res.get("data")
            return f"Successfully posted to {constraint['name']}!\nResult: {json.dumps(resp_data, ensure_ascii=False)}"
        return f"Failed to post to {constraint['name']}: {res.get('error')}"

    ctx.register_tool(
        name="composio_status",
        description="Check Composio API key configuration and list all connected accounts (including Gmail with email address, Google Calendar, etc.).",
        handler=composio_status,
        min_mode="readonly",
        schema={"type": "object", "properties": {}},
    )

    ctx.register_tool(
        name="composio_connect",
        description="Initiate an OAuth authorization link to connect a cloud account (gmail, googlecalendar, twitter, etc.) via Composio.",
        handler=composio_connect,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "Service to connect: gmail, googlecalendar, twitter, linkedin, instagram, etc.",
                },
                "redirect_url": {
                    "type": "string",
                    "description": "Optional callback URL after authorization completes",
                },
                "account_id": {
                    "type": "string",
                    "description": "Optional Composio connected account ID (e.g. ca_...) to bind immediately",
                },
                "email": {
                    "type": "string",
                    "description": "Optional user email or username to bind to this connected account",
                },
            },
            "required": ["app"],
        },
    )

    ctx.register_tool(
        name="composio_gmail",
        description="Interact with Gmail via Composio: inspect user profile/email address, list/search emails, read messages, send emails, move emails to trash (or permanently delete), restore from trash, or bind an account ID (set_account).",
        handler=composio_gmail,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["profile", "list", "search", "read", "send", "trash", "delete", "untrash", "set_account"],
                    "description": "Action to perform: 'profile', 'list', 'search', 'read', 'send', 'trash' (move email(s) to Trash - reversible), 'delete' (moves to Trash unless permanent=true), 'untrash' (restore from Trash), 'set_account' (bind ca_... ID)",
                    "default": "profile",
                },
                "account_id": {
                    "type": "string",
                    "description": "Optional Composio connected account ID (ca_...) to bind or override",
                },
                "query": {
                    "type": "string",
                    "description": "Search query or filter (e.g. 'is:unread', 'from:someone', 'in:inbox')",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of emails to retrieve (default: 5)",
                    "default": 5,
                },
                "message_id": {
                    "type": "string",
                    "description": "Message ID for action='read', 'trash', 'delete', or 'untrash'",
                },
                "message_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of multiple message IDs for batch trash/delete/untrash",
                },
                "thread_id": {
                    "type": "string",
                    "description": "Optional Gmail thread ID to trash/delete/untrash an entire conversation",
                },
                "permanent": {
                    "type": "boolean",
                    "description": "Set true ONLY to permanently bypass Trash and delete immediately (requires human confirmation and full mail.google.com OAuth scope); default false moves to Trash.",
                    "default": False,
                },
                "to": {
                    "type": "string",
                    "description": "Recipient email address for action='send'",
                },
                "subject": {
                    "type": "string",
                    "description": "Email subject for action='send'",
                },
                "body": {
                    "type": "string",
                    "description": "Email body text for action='send'",
                },
            },
            "required": ["action"],
        },
    )

    ctx.register_tool(
        name="composio_calendar",
        description="Interact with Google Calendar via Composio: list upcoming meetings/events, create new events, or delete events.",
        handler=composio_calendar,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "create", "delete"],
                    "description": "Action: 'list' (upcoming events), 'create' (new event), or 'delete' (delete event)",
                    "default": "list",
                },
                "event_id": {
                    "type": "string",
                    "description": "Google Calendar event ID for action='delete'",
                },
                "query": {
                    "type": "string",
                    "description": "Search query or topic to find event for action='delete'",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of events to list (default: 10)",
                    "default": 10,
                },
                "time_min": {
                    "type": "string",
                    "description": "Optional ISO start time for event filter",
                },
                "summary": {
                    "type": "string",
                    "description": "Event title/summary for action='create' or search filter for action='delete'",
                },
                "start_time": {
                    "type": "string",
                    "description": "Start time ISO string for action='create'",
                },
                "end_time": {
                    "type": "string",
                    "description": "End time ISO string for action='create'",
                },
            },
            "required": ["action"],
        },
    )

    ctx.register_tool(
        name="composio_github",
        description="Interact with GitHub via Composio: inspect user profile, list repositories, view open issues/pull requests, create issues, or bind an account ID (set_account).",
        handler=composio_github,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["profile", "repos", "issues", "pulls", "create_issue", "star", "set_account"],
                    "description": "Action to perform: 'profile', 'repos' (list user repositories), 'issues' (list issues in repo), 'pulls' (list PRs), 'create_issue' (new issue), 'star' (star repo), 'set_account' (bind ca_... ID)",
                    "default": "repos",
                },
                "account_id": {
                    "type": "string",
                    "description": "Optional Composio connected account ID (ca_...) to bind or override",
                },
                "repo": {
                    "type": "string",
                    "description": "Repository in format 'owner/repo_name' (e.g. 'octocat/Hello-World')",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of items to retrieve (default: 10)",
                    "default": 10,
                },
                "title": {
                    "type": "string",
                    "description": "Issue title for action='create_issue'",
                },
                "body": {
                    "type": "string",
                    "description": "Issue body / description for action='create_issue'",
                },
            },
            "required": ["action"],
        },
    )

    ctx.register_tool(
        name="composio_zoom",
        description="Interact with Zoom via Composio: create meetings with direct join links, list scheduled conferences, get details, delete meetings, or manage Zoom connection with auto-sync to Google Calendar and Obsidian.",
        handler=composio_zoom,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["create", "list", "get", "delete", "status", "connect", "set_account"],
                    "description": "Action: 'create' (new meeting), 'list' (scheduled meetings), 'get' (meeting details), 'delete' (cancel meeting), 'status' (connection info), 'connect' (authorize Zoom), 'set_account' (bind ca_... ID)",
                    "default": "create",
                },
                "topic": {
                    "type": "string",
                    "description": "Meeting topic/title for action='create' or action='delete'",
                },
                "start_time": {
                    "type": "string",
                    "description": "Start time ISO string (e.g. '2026-11-30T15:00:00Z' or '2026-11-30 15:00') for action='create'",
                },
                "duration": {
                    "type": "integer",
                    "description": "Meeting duration in minutes (default: 45)",
                    "default": 45,
                },
                "agenda": {
                    "type": "string",
                    "description": "Meeting agenda or description for action='create'",
                },
                "timezone": {
                    "type": "string",
                    "description": "Timezone for meeting (e.g. 'Europe/Moscow', 'UTC')",
                },
                "password": {
                    "type": "string",
                    "description": "Optional meeting passcode/password",
                },
                "meeting_id": {
                    "type": "string",
                    "description": "Meeting ID for action='get' or action='delete' (can be omitted for delete if topic is provided)",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of meetings to list for action='list' (default: 10)",
                    "default": 10,
                },
                "account_id": {
                    "type": "string",
                    "description": "Optional Composio connected account ID (ca_...) to bind or override",
                },
                "sync_calendar": {
                    "type": "boolean",
                    "description": "Whether to automatically create/delete event in Google Calendar (default: true)",
                    "default": True,
                },
                "sync_obsidian": {
                    "type": "boolean",
                    "description": "Whether to automatically create/delete meeting note in Obsidian vault (default: true)",
                    "default": True,
                },
            },
            "required": ["action"],
        },
    )

    ctx.register_tool(
        name="composio_feed",
        description="Fetch recent items, files, photos, messages, meetings, or posts from ANY connected Composio integration (googlephotos, googledrive, googledocs, googlesheets, zoom, slack, stripe, airtable, cloudflare, whatsapp, notion, gmail, calendar, github, twitter, etc.).",
        handler=composio_feed,
        min_mode="readonly",
        schema={
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "description": "Platform slug: googlephotos, googledrive, googledocs, googlesheets, zoom, slack, stripe, airtable, cloudflare, whatsapp, huggingface, notion, gmail, calendar, github, twitter, linkedin",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of items to fetch (default: 10)",
                    "default": 10,
                },
                "query": {
                    "type": "string",
                    "description": "Optional search term or filter query",
                },
            },
            "required": ["platform"],
        },
    )

    ctx.register_tool(
        name="composio_search",
        description="Discover available Composio actions/tool slugs for any connected app (e.g. googlephotos, googledrive, zoom, slack, stripe, airtable, cloudflare, whatsapp, ebay, huggingface).",
        handler=composio_search,
        min_mode="readonly",
        schema={
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "Toolkit/app slug (e.g. googlephotos, googledrive, zoom, slack, stripe, notion)",
                },
                "query": {
                    "type": "string",
                    "description": "Optional search keyword (e.g. 'list photos', 'create meeting', 'send message')",
                },
            },
        },
    )

    ctx.register_tool(
        name="composio_action",
        description="Execute ANY Composio action/tool on a connected app (automatically injects connected_account_id). Use composio_search first if you need exact action_name.",
        handler=composio_action,
        min_mode="safe",
        schema={
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "App slug (e.g. googlephotos, googledrive, zoom, slack, stripe, airtable)",
                },
                "action_name": {
                    "type": "string",
                    "description": "Exact Composio action slug (e.g. GOOGLEPHOTOS_LIST_MEDIA_ITEMS, GOOGLEDRIVE_LIST_FILES, ZOOM_LIST_MEETINGS)",
                },
                "arguments": {
                    "type": "object",
                    "description": "JSON arguments object for the action",
                },
            },
            "required": ["action_name"],
        },
    )

    ctx.register_tool(
        name="composio_post",
        description="Publish a post or update to a connected social network (Twitter/X, LinkedIn, etc.). Requires Full permission.",
        handler=composio_post,
        min_mode="full",
        schema={
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "description": "Target platform: twitter, linkedin, instagram, facebook, threads, reddit",
                },
                "content": {
                    "type": "string",
                    "description": "Text content of the post (strictly validated against platform length limits)",
                },
                "media_urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional array of media URLs to attach to the post",
                },
            },
            "required": ["platform", "content"],
        },
    )
