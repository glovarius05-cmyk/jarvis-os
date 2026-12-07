import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.integrations.models import AccountStatus
from app.integrations.token_monitor import TokenMonitor


def setup_monitor(path):
    def account(id, provider, status=AccountStatus.CONNECTED, metadata=None):
        return SimpleNamespace(id=id, provider_id=provider, status=status, metadata=metadata or {})
    accounts = [
        account("google", "google_drive"),
        account("ig", "instagram", metadata={"instagram_login": "unified"}),
        account("old", "instagram", AccountStatus.REAUTH_REQUIRED),
        account("wa", "whatsapp"),
    ]
    creds = {
        "google": {"access_token": "old", "expires_at": time.time() - 10, "refresh_token": "r"},
        "ig": {"access_token": "ig", "expires_at": time.time() + 86400},
    }
    calls = {}
    def provider_for(id):
        return calls.setdefault(id, SimpleNamespace(test_connection=AsyncMock(return_value=(True, "", {}))))
    async def refresh(provider, account, credentials):
        assert account.id == "google"
        creds["google"] = dict(access_token="new", expires_at=time.time() + 3600, refresh_token="r")
        return creds["google"]
    service = SimpleNamespace(
        registry=SimpleNamespace(get_provider=Mock(side_effect=provider_for)),
        storage=SimpleNamespace(list_accounts=lambda: accounts, get_credentials=creds.get,
                                get_account=lambda id: next(a for a in accounts if a.id == id)),
        executor=SimpleNamespace(_ensure_fresh_token=AsyncMock(side_effect=refresh)),
    )
    inbox = SimpleNamespace(deliver=AsyncMock())
    return TokenMonitor(service, inbox, path, "test"), calls, creds, accounts


@pytest.mark.asyncio
async def test_refresh_verify_warn_only_once_and_skip_whatsapp(tmp_path):
    path = tmp_path / "health.json"
    monitor, providers, creds, _ = setup_monitor(path)
    assert await monitor.tick() == dict(checked=2, ok=2, refreshed=1, attention=1, unconfirmed=0)
    assert set(providers) == {"google_drive", "instagram"}
    creds_used = providers["google_drive"].test_connection.call_args.args[1]
    assert creds_used["access_token"] == "new"
    notice = monitor.inbox.deliver.call_args.kwargs
    assert notice["owner_chat"] == "local:integration-health"
    assert "Instagram" in notice["body"]
    assert "refresh_token" not in path.read_text()
    restarted = TokenMonitor(monitor.service, monitor.inbox, path, "test")
    await restarted.tick()
    monitor.inbox.deliver.assert_awaited_once()
    creds["ig"]["expires_at"] = time.time() - 1
    await restarted.tick()
    assert "повторный вход" in monitor.inbox.deliver.call_args.kwargs["body"]
    assert providers["instagram"].test_connection.await_count == 1


@pytest.mark.asyncio
async def test_temporary_failure_retries_without_overwriting_account(tmp_path):
    monitor, providers, creds, accounts = setup_monitor(tmp_path / "health.json")
    creds["ig"]["expires_at"] = 0
    monitor.service.executor._ensure_fresh_token.side_effect = TimeoutError("internal detail")
    await monitor.tick()
    monitor.inbox.deliver.assert_not_awaited()
    await monitor.tick()
    monitor.inbox.deliver.assert_awaited_once()
    assert "две проверки" in monitor.inbox.deliver.call_args.kwargs["body"]
    assert "internal detail" not in monitor.inbox.deliver.call_args.kwargs["body"]
    assert accounts[0].status == AccountStatus.CONNECTED
    await monitor.tick()
    monitor.inbox.deliver.assert_awaited_once()
