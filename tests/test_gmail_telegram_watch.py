import json
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.channels.telegram import OwnerDeliveryError, TelegramBotService
from app.integrations.gmail_telegram_watch import Config, MissingHistory, Watcher, sender_address
from app.integrations.providers.gmail import GMAIL_API_BASE

BASE = 1_770_000_000
DOMAINS = frozenset({"vfsglobal.com"})


@pytest.mark.parametrize("value,want", [
    ('"VFS Global" <Notice@VFSGlobal.com>', "Notice@VFSGlobal.com"),
    ("notice@vfsglobal.com", "notice@vfsglobal.com"),
    ('"notice@vfsglobal.com" <mail@example.test>', None),
    ("notice@vfsglobal.com.evil.test", None),
    ("notice@mail.vfsglobal.com", None),
    ("notice@vfsglobal.com, user@example.test", None),
    ("Group: notice@vfsglobal.com;", None),
    ("notice@vfsglobal.com\nSubject: bad", None),
])
def test_sender_exact(value, want):
    assert sender_address(value, DOMAINS) == want


def test_opt_in(monkeypatch):
    monkeypatch.delenv("JARVIS_GMAIL_TELEGRAM_MODE", raising=False)
    assert Config.from_env() is None
    monkeypatch.setenv("JARVIS_GMAIL_TELEGRAM_MODE", "send")
    monkeypatch.setenv("JARVIS_GMAIL_TELEGRAM_ACCOUNT_ID", "acc_example")
    monkeypatch.setenv("JARVIS_GMAIL_TELEGRAM_CHAT_ID", "-123")
    with pytest.raises(ValueError):
        Config.from_env()
    monkeypatch.setenv("JARVIS_GMAIL_TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("JARVIS_GMAIL_TELEGRAM_DOMAINS", "VFSGlobal.com,@example.test")
    assert Config.from_env().domains == frozenset({"vfsglobal.com", "example.test"})


def fake_stack(tmp_path, send=None):
    return SimpleNamespace(
        paths=SimpleNamespace(state_dir=tmp_path),
        integrations=SimpleNamespace(executor=SimpleNamespace(
            background_oauth_access_token=AsyncMock(return_value="test-token"),
        )),
        telegram=SimpleNamespace(send_private_owner_notification=send or AsyncMock()),
    )


def history(*ids, cursor="101", next_page=None):
    result = {"historyId": cursor, "history": [{"messagesAdded": [{"message": {"id": i}} for i in ids]}]}
    if next_page:
        result["nextPageToken"] = next_page
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["dry-run", "send"])
async def test_synthetic_mail_after_enable_paginated_and_restart(tmp_path, mode, caplog):
    ids = ["good", "previous", "spam", "trash", "sent", "spoof", "archived"]
    calls = []
    stack = fake_stack(tmp_path)

    def handler(request):
        assert str(request.url).startswith(GMAIL_API_BASE)
        assert request.headers["authorization"] == "Bearer test-token"
        calls.append((request.url.path, request.url.params))
        path = request.url.path.split("/me/")[1]
        if path == "profile":
            return httpx.Response(200, json={"historyId": "100"})
        if path == "history":
            if request.url.params.get("startHistoryId") == "101":
                return httpx.Response(200, json=history("good"))
            assert request.url.params["startHistoryId"] == "100"
            assert request.url.params["historyTypes"] == "messageAdded"
            if request.url.params.get("pageToken") == "second":
                return httpx.Response(200, json=history(*ids[1:], "good"))
            return httpx.Response(200, json=history("good", next_page="second"))
        mid = path.split("/")[1]
        assert request.url.params["format"] == "full"
        if request.url.params["fields"] == "id,labelIds,snippet":
            assert mid == "good"
            return httpx.Response(200, json={
                "id": mid, "labelIds": ["INBOX"], "snippet": "Фрагмент " + "x" * 250,
                "payload": {"body": {"data": "SHOULD_NOT_SHIP"}, "parts": [{"filename": "secret.pdf"}]},
            })
        assert request.url.params["fields"] == "id,internalDate,labelIds,payload(headers)"
        labels = {"spam": ["INBOX", "SPAM"], "trash": ["INBOX", "TRASH"], "sent": ["INBOX", "SENT"],
                  "archived": []}.get(mid, ["INBOX"])
        sender = '"notice@vfsglobal.com" <fraud@example.test>' if mid == "spoof" else "VFS <test@vfsglobal.com>"
        return httpx.Response(200, json={
            "id": mid, "internalDate": str(BASE * 1000 + (-1 if mid == "previous" else 1000)),
            "labelIds": labels, "payload": {"headers": [
                {"name": "From", "value": sender}, {"name": "Subject", "value": "Ваше письмо\nextra"},
            ]},
        })

    cfg = Config(mode, "gmail-one", "123", DOMAINS)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        watcher = Watcher(cfg, stack, http, clock=lambda: BASE)
        with closing(watcher.open_db()) as db:
            await watcher.tick(db)
            assert len(calls) == 1
            await watcher.tick(db)
            assert db.execute("SELECT cursor FROM cursor_state").fetchone()[0] == "101"
        with closing(Watcher(cfg, stack, http).open_db()) as db:
            await watcher.tick(db)
            assert dict(db.execute("SELECT message_id, state FROM deliveries")) == {
                mid: ("sent" if mode == "send" else "dry-run") if mid == "good" else "ignored" for mid in ids
            }
    if mode == "send":
        stack.telegram.send_private_owner_notification.assert_awaited_once()
        chat, text = stack.telegram.send_private_owner_notification.call_args.args
        assert chat == "123" and "test@vfsglobal.com" in text
        assert "Ваше письмо extra" in text
        assert "2026-02-02T02:40:01+00:00" in text
        assert len(text.split("Фрагмент: ")[1]) == 200
        assert "SHOULD_NOT_SHIP" not in text and "secret.pdf" not in text
    else:
        stack.telegram.send_private_owner_notification.assert_not_called()
    assert "test-token" not in caplog.text and "Ваше письмо" not in caplog.text
    assert watcher.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_retry_and_uncertain_delivery(tmp_path):
    stack = fake_stack(tmp_path)
    send = stack.telegram.send_private_owner_notification
    send.side_effect = [OwnerDeliveryError("telegram_rate_limit", 1), OwnerDeliveryError("delivery_uncertain")]
    sleep = AsyncMock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as http:
        watcher = Watcher(Config("send", "acc", "123", DOMAINS), stack, http, sleep=sleep)
        with closing(watcher.open_db()) as db:
            with db:
                db.execute("INSERT INTO deliveries VALUES ('id', 'pending')")
            await watcher.deliver(db, "id", "synthetic")
            assert db.execute("SELECT state FROM deliveries").fetchone() == ("uncertain",)
            assert send.await_count == 2
            sleep.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_stale_cursor_is_not_advanced(tmp_path):
    def handle(request):
        if request.url.path.endswith("/profile"):
            return httpx.Response(200, json={"historyId": "70"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        watch = Watcher(Config("dry-run", "acc", "", DOMAINS), fake_stack(tmp_path), http)
        with closing(watch.open_db()) as db:
            await watch.tick(db)
            with pytest.raises(MissingHistory):
                await watch.tick(db)
            assert db.execute("SELECT cursor FROM cursor_state").fetchone() == ("70",)
            assert db.execute("SELECT count(*) FROM deliveries").fetchone() == (0,)


@pytest.mark.asyncio
@pytest.mark.parametrize(("chat_type", "allowed", "expected_calls"), [
    ("private", ["123"], 2), ("supergroup", ["123"], 1), ("private", ["456"], 0),
])
async def test_real_telegram_method_mock_transport(chat_type, allowed, expected_calls, caplog):
    calls = []

    def handler(request):
        calls.append(request.url.path.rsplit("/", 1)[-1])
        params = json.loads(request.content)
        if calls[-1] == "getChat":
            assert params == {"chat_id": "123"}
            return httpx.Response(200, json={"ok": True, "result": {"id": 123, "type": chat_type}})
        assert params == {"chat_id": "123", "text": "<b>synthetic</b>", "link_preview_options": {"is_disabled": True}}
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 10}})

    bot = TelegramBotService(
        settings=SimpleNamespace(load=lambda: {"telegram_bot_token": "very-private-token-fake",
                                                "telegram": {"allowed_chat_ids": allowed}}),
        turn_shell=None, http_transport=httpx.MockTransport(handler),
    )
    with caplog.at_level("INFO", logger="httpx"):
        if expected_calls == 2:
            await bot.send_private_owner_notification("123", "<b>synthetic</b>")
        else:
            with pytest.raises(OwnerDeliveryError):
                await bot.send_private_owner_notification("123", "<b>synthetic</b>")
    assert len(calls) == expected_calls
    assert "very-private-token-fake" not in caplog.text


def test_daily_slot_uses_minsk_time():
    from datetime import UTC, datetime

    cfg = Config("dry-run", "acc", "", DOMAINS)
    before = datetime(2026, 12, 9, 5, 59, tzinfo=UTC)
    target = cfg.next_run(before.timestamp())
    assert target.isoformat() == "2026-12-09T09:00:00+03:00"
    assert cfg.next_run(target.timestamp()).isoformat() == "2026-12-10T09:00:00+03:00"


@pytest.mark.asyncio
@pytest.mark.parametrize("restart", [False, True])
async def test_scheduler_waits_for_daily_slot(tmp_path, restart):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 9, 5, 56, tzinfo=UTC).timestamp()
    calls = []

    async def pause(seconds):
        nonlocal now
        now += seconds

    def handle(request):
        assert request.url.path.endswith("/profile")
        return httpx.Response(200, json={"historyId": "100"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        cfg = Config("dry-run", "acc", "", DOMAINS)
        watch = Watcher(cfg, fake_stack(tmp_path), http, sleep=pause, clock=lambda: now)
        if restart:
            with closing(watch.open_db()) as db:
                await watch.tick(db)
        original_tick = watch.tick

        async def record_tick(db):
            calls.append(datetime.fromtimestamp(now, UTC).isoformat())
            if db.execute("SELECT 1 FROM cursor_state").fetchone():
                raise RuntimeError("end test at first scheduled check")
            await original_tick(db)

        watch.tick = record_tick
        # Stop after recording the scheduled invocation; no real endpoint is used.
        async def stop_after_daily(db):
            if len(calls) >= (1 if restart else 2):
                return False
            try:
                await record_tick(db)
            except RuntimeError:
                return False
            return True

        watch.run_tick = stop_after_daily
        await watch.run()
    expected = ["2026-12-09T06:00:00+00:00"]
    assert calls == (expected if restart else ["2026-12-09T05:56:00+00:00", *expected])
