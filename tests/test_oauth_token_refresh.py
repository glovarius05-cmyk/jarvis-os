"""Tests for unified OAuth config and automatic token refresh across Gmail, Calendar, and Zoom."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import SettingsStore
from app.integrations.models import AccountStatus, ConnectedAccount
from app.integrations.service import IntegrationService
from app.security.secrets import SecretStore


def _make_service(tmp_path: Path, transport: httpx.MockTransport) -> tuple[IntegrationService, SettingsStore]:
    state_dir = tmp_path / "state"
    secrets = SecretStore(state_dir)
    settings = SettingsStore(state_dir, secrets)
    svc = IntegrationService(
        state_dir=state_dir,
        secrets=secrets,
        settings=settings,
        http_transport=transport,
    )
    return svc, settings


def _seed_expired_account(
    svc: IntegrationService,
    *,
    account_id: str,
    provider_id: str,
    identifier: str,
    scopes: list[str],
    refresh_token: str = "orig_refresh_tok",
    oauth_client_id: str = "",
) -> ConnectedAccount:
    acc = ConnectedAccount(
        id=account_id,
        provider_id=provider_id,
        account_name=identifier,
        account_identifier=identifier,
        status=AccountStatus.EXPIRED,
        scopes=scopes,
        error_message="previous transient error",
        metadata={"oauth_client_id": oauth_client_id} if oauth_client_id else {},
        created_at=time.time() - 7200,
        updated_at=time.time() - 3600,
    )
    svc.storage.save_account(acc)
    svc.storage.save_credentials(
        account_id,
        access_token="expired_access_tok",
        refresh_token=refresh_token,
        expires_at=time.time() - 120,
    )
    return acc


@pytest.mark.asyncio
@pytest.mark.parametrize("source_mode", ["settings_only", "env_only"])
async def test_gmail_calendar_zoom_refresh_from_settings_or_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_mode: str
) -> None:
    refresh_calls: list[dict[str, str]] = []
    api_auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "oauth2.googleapis.com/token" in u:
            body = request.content.decode("utf-8")
            refresh_calls.append({"provider": "google", "body": body})
            return httpx.Response(
                200,
                json={"access_token": "new_google_access", "expires_in": 3600, "token_type": "Bearer"},  # gitleaks:allow
            )
        if "zoom.us/oauth/token" in u:
            body = request.content.decode("utf-8")
            refresh_calls.append({"provider": "zoom", "body": body, "auth": request.headers.get("authorization", "")})
            return httpx.Response(
                200,
                json={
                    "access_token": "new_zoom_access",  # gitleaks:allow
                    "refresh_token": "rotated_zoom_refresh",  # gitleaks:allow
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        api_auth_headers.append(request.headers.get("authorization", ""))
        if "gmail.googleapis.com" in u:
            return httpx.Response(200, json={"messages": []})
        if "googleapis.com/calendar" in u:
            return httpx.Response(200, json={"items": []})
        if "api.zoom.us/v2/users/me/meetings" in u:
            return httpx.Response(200, json={"meetings": []})
        return httpx.Response(404)

    svc, settings = _make_service(tmp_path, httpx.MockTransport(handler))

    if source_mode == "settings_only":
        monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
        monkeypatch.delenv("ZOOM_CLIENT_ID", raising=False)
        monkeypatch.delenv("ZOOM_CLIENT_SECRET", raising=False)
        settings.update(
            {
                "integrations": {
                    "google": {"client_id": "g_ui_cid", "client_secret": "g_ui_sec"},  # gitleaks:allow
                    "zoom": {"client_id": "z_ui_cid", "client_secret": "z_ui_sec"},  # gitleaks:allow
                }
            }
        )
        g_cid, z_cid = "g_ui_cid", "z_ui_cid"
    else:
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "g_env_cid")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g_env_sec")
        monkeypatch.setenv("ZOOM_CLIENT_ID", "z_env_cid")
        monkeypatch.setenv("ZOOM_CLIENT_SECRET", "z_env_sec")
        g_cid, z_cid = "g_env_cid", "z_env_cid"

    _seed_expired_account(
        svc,
        account_id="acc_gmail",
        provider_id="gmail",
        identifier="u@gmail.com",
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        refresh_token="gmail_ref_keep",
        oauth_client_id=g_cid,
    )
    _seed_expired_account(
        svc,
        account_id="acc_cal",
        provider_id="google_calendar",
        identifier="u@gmail.com",
        scopes=["https://www.googleapis.com/auth/calendar.readonly"],
        refresh_token="cal_ref_keep",
        oauth_client_id=g_cid,
    )
    _seed_expired_account(
        svc,
        account_id="acc_zoom",
        provider_id="zoom",
        identifier="u@zoom.us",
        scopes=["meeting:read"],
        refresh_token="zoom_ref_old",
        oauth_client_id=z_cid,
    )

    r_gmail = await svc.executor.execute_structured("gmail_search_messages", {"query": "in:inbox"}, account_id="acc_gmail")
    r_cal = await svc.executor.execute_structured("calendar_list_events", {}, account_id="acc_cal")
    r_zoom = await svc.executor.execute_structured("zoom_list_meetings", {}, account_id="acc_zoom")

    assert r_gmail.status == "success"
    assert r_cal.status == "success"
    assert r_zoom.status == "success"
    assert len(refresh_calls) == 3

    # Google kept original refresh_token when provider didn't return a new one; error cleared & status CONNECTED
    gmail_creds = svc.storage.get_credentials("acc_gmail")
    assert gmail_creds is not None and gmail_creds["refresh_token"] == "gmail_ref_keep"
    gmail_acc = svc.storage.get_account("acc_gmail")
    assert gmail_acc is not None and gmail_acc.status == AccountStatus.CONNECTED and gmail_acc.error_message == ""

    # Zoom rotated refresh_token when provider returned a new one
    zoom_creds = svc.storage.get_credentials("acc_zoom")
    assert zoom_creds is not None and zoom_creds["refresh_token"] == "rotated_zoom_refresh"


@pytest.mark.asyncio
async def test_parallel_refresh_single_flight(tmp_path: Path) -> None:
    refresh_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal refresh_count
        u = str(request.url)
        if "oauth2.googleapis.com/token" in u:
            refresh_count += 1
            return httpx.Response(200, json={"access_token": "single_flight_tok", "expires_in": 3600})  # gitleaks:allow
        if "gmail.googleapis.com" in u:
            return httpx.Response(200, json={"messages": []})
        return httpx.Response(404)

    svc, settings = _make_service(tmp_path, httpx.MockTransport(handler))
    settings.update({"integrations": {"google": {"client_id": "cid", "client_secret": "csec"}}})
    _seed_expired_account(
        svc,
        account_id="acc_sf",
        provider_id="gmail",
        identifier="sf@gmail.com",
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
    )

    results = await asyncio.gather(
        *[
            svc.executor.execute_structured("gmail_search_messages", {"query": "in:inbox"}, account_id="acc_sf")
            for _ in range(5)
        ]
    )
    assert all(r.status == "success" for r in results)
    assert refresh_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_kind", ["invalid_grant", "invalid_client", "temporary"])
async def test_refresh_failures_never_call_api_and_classify_cleanly(
    tmp_path: Path, failure_kind: str
) -> None:
    api_called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_called
        u = str(request.url)
        if "oauth2.googleapis.com/token" in u:
            if failure_kind == "invalid_grant":
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token expired"})
            if failure_kind == "invalid_client":
                return httpx.Response(401, json={"error": "invalid_client", "error_description": "Bad secret"})
            return httpx.Response(503, json={"error": "temporarily_unavailable"})
        api_called = True
        return httpx.Response(200, json={"messages": []})

    svc, settings = _make_service(tmp_path, httpx.MockTransport(handler))
    settings.update({"integrations": {"google": {"client_id": "new_cid", "client_secret": "super_secret_val_xyz"}}})
    acc = _seed_expired_account(
        svc,
        account_id="acc_err",
        provider_id="gmail",
        identifier="err@gmail.com",
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        refresh_token="keep_this_refresh_tok",
        oauth_client_id="old_cid" if failure_kind == "invalid_client" else "new_cid",
    )
    if failure_kind == "temporary":
        acc.status = AccountStatus.CONNECTED
        svc.storage.save_account(acc)

    with pytest.raises(RuntimeError) as exc_info:
        await svc.executor.execute_structured("gmail_search_messages", {"query": "in:inbox"}, account_id="acc_err")

    assert api_called is False
    err_msg = str(exc_info.value)
    assert "super_secret_val_xyz" not in err_msg
    assert "keep_this_refresh_tok" not in err_msg

    updated_acc = svc.storage.get_account("acc_err")
    assert updated_acc is not None
    creds = svc.storage.get_credentials("acc_err")
    assert creds is not None and creds["refresh_token"] == "keep_this_refresh_tok"

    if failure_kind == "invalid_grant":
        assert updated_acc.status == AccountStatus.REAUTH_REQUIRED
        assert "Переподключите" in err_msg
    elif failure_kind == "invalid_client":
        assert updated_acc.status == AccountStatus.REAUTH_REQUIRED
        assert "изменился" in err_msg or "OAuth" in err_msg
    else:
        assert updated_acc.status == AccountStatus.CONNECTED
        assert "Повторите" in err_msg
