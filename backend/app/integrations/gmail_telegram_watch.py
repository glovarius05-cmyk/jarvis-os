"""Opt-in Gmail history watcher with an owner-only Telegram outbox."""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import re
import sqlite3
import time
import unicodedata
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import Parser
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.channels.telegram import OwnerDeliveryError
from app.integrations.providers.gmail import GMAIL_API_BASE

if TYPE_CHECKING:
    from app.container import AppContainer

log = logging.getLogger(__name__)
READ_SCOPES = frozenset({
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://mail.google.com/",
})
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
MESSAGE_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


class GmailWatchError(RuntimeError):
    pass


class MissingHistory(GmailWatchError):
    pass


@dataclass(frozen=True)
class Config:
    mode: str
    account: str
    chat: str
    domains: frozenset[str]
    hour: int = 9
    minute: int = 0
    timezone: str = "Europe/Minsk"

    @classmethod
    def from_env(cls) -> Config | None:
        mode = os.getenv("JARVIS_GMAIL_TELEGRAM_MODE", "off").strip()
        if mode == "off":
            return None
        domains = frozenset(
            value.strip().lower().removeprefix("@")
            for value in os.getenv("JARVIS_GMAIL_TELEGRAM_DOMAINS", "vfsglobal.com").split(",")
        )
        account = os.getenv("JARVIS_GMAIL_TELEGRAM_ACCOUNT_ID", "").strip()
        chat = os.getenv("JARVIS_GMAIL_TELEGRAM_CHAT_ID", "").strip()
        daily_at = os.getenv("JARVIS_GMAIL_TELEGRAM_DAILY_AT", "09:00").strip()
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", daily_at):
            raise ValueError("invalid_daily_time")
        hour, minute = map(int, daily_at.split(":"))
        timezone = os.getenv("JARVIS_GMAIL_TELEGRAM_TIMEZONE", "Europe/Minsk").strip()
        try:
            ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("invalid_daily_timezone") from exc
        if mode not in {"dry-run", "send"} or not account:
            raise ValueError("invalid_watch_configuration")
        if not all(DOMAIN.fullmatch(d) for d in domains):
            raise ValueError("invalid_sender_domain")
        if mode == "send" and not re.fullmatch(r"[1-9][0-9]{0,19}", chat):
            raise ValueError("private_chat_required")
        return cls(mode, account, chat, domains, hour, minute, timezone)

    def next_run(self, now: float) -> datetime:
        local = datetime.fromtimestamp(now, ZoneInfo(self.timezone))
        target = local.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if target.timestamp() <= now:
            target += timedelta(days=1)
        return target


def sender_address(value: str, domains: frozenset[str]) -> str | None:
    if "\n" in value or "\r" in value or not value or len(value) > 2048:
        return None
    try:
        header = Parser(policy=policy.default).parsestr(f"From: {value}\n\n")["From"]
        if header.defects or any(group.display_name is not None for group in header.groups):
            return None
        if len(header.addresses) != 1:
            return None
        addr = header.addresses[0]
        if addr.username and addr.domain.lower() in domains:
            return addr.addr_spec
    except (ValueError, TypeError, IndexError):
        pass
    return None


def one_line(value: str, limit: int) -> str:
    clean = "".join(" " if unicodedata.category(ch).startswith("C") else ch for ch in value)
    clean = " ".join(clean.split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def incoming(message: dict[str, Any]) -> bool:
    labels = set(message.get("labelIds") or ())
    return "INBOX" in labels and labels.isdisjoint({"SPAM", "TRASH", "SENT", "DRAFT"})


def history_id(value: Any) -> str:
    value = str(value or "")
    if not re.fullmatch(r"[0-9]{1,40}", value):
        raise GmailWatchError("gmail_invalid_history_id")
    return value


class Watcher:
    def __init__(
        self, config: Config, ctr: AppContainer, client: httpx.AsyncClient,
        *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, clock: Callable[[], float] = time.time,
    ) -> None:
        self.cfg = config
        self.ctr = ctr
        self.client = client
        self.sleep = sleep
        self.clock = clock
        suffix = "-dry-run" if config.mode == "dry-run" else ""
        self.path = ctr.paths.state_dir / f"gmail-telegram-watch{suffix}.sqlite3"

    async def gmail(self, token: str, path: str, **params: Any) -> dict[str, Any] | None:
        for attempt in range(3):
            try:
                response = await self.client.get(
                    f"{GMAIL_API_BASE}/{path}", params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.RequestError:
                transient, delay = True, 2**attempt
            else:
                if response.is_success:
                    result = response.json()
                    if not isinstance(result, dict):
                        raise GmailWatchError("gmail_invalid_response")
                    return result
                if response.status_code == 404 and path == "history":
                    raise MissingHistory("gmail_history_expired")
                if response.status_code == 404 and path.startswith("messages/"):
                    return None
                transient = response.status_code == 429 or response.status_code >= 500
                delay = 2**attempt
                if response.status_code == 429:
                    try:
                        delay = max(delay, int(response.headers.get("Retry-After", "")))
                    except ValueError:
                        pass
                if not transient:
                    raise GmailWatchError(f"gmail_http_{response.status_code}")
            if attempt == 2 or delay > 60:
                raise GmailWatchError("gmail_temporary_error")
            await self.sleep(delay)
        raise AssertionError("unreachable")

    def open_db(self) -> sqlite3.Connection:
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS cursor_state (
                id INTEGER PRIMARY KEY CHECK(id=1), account TEXT NOT NULL,
                baseline_ms INTEGER NOT NULL, cursor TEXT NOT NULL, chat TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                message_id TEXT PRIMARY KEY, state TEXT NOT NULL
            );
        """)
        return db

    async def collect(self, db: sqlite3.Connection, token: str, cursor: str) -> None:
        page = ""
        while True:
            params = {"startHistoryId": cursor, "historyTypes": "messageAdded", "maxResults": 500}
            if page:
                params["pageToken"] = page
            result = await self.gmail(token, "history", **params)
            assert result is not None
            added = [
                m["message"]["id"]
                for history in result.get("history", [])
                for m in history.get("messagesAdded", [])
                if MESSAGE_ID.fullmatch(m.get("message", {}).get("id", ""))
            ]
            page = result.get("nextPageToken") or ""
            # A crash between pages replays inserts, never a notification.
            with db:
                db.executemany("INSERT OR IGNORE INTO deliveries VALUES (?, 'pending')", [(mid,) for mid in added])
                if not page:
                    observed = history_id(result.get("historyId"))
                    if int(observed) < int(cursor):
                        raise GmailWatchError("gmail_history_regressed")
                    db.execute("UPDATE cursor_state SET cursor=? WHERE id=1", (observed,))
            if not page:
                return

    @staticmethod
    def mark(db: sqlite3.Connection, message_id: str, state: str) -> None:
        with db:
            db.execute("UPDATE deliveries SET state=? WHERE message_id=?", (state, message_id))

    async def deliver(self, db: sqlite3.Connection, mid: str, text: str) -> None:
        if self.cfg.mode == "dry-run":
            self.mark(db, mid, "dry-run")
            log.info("gmail_telegram dry-run: matched one message; no send")
            return
        for attempt in range(3):
            self.mark(db, mid, "sending")
            try:
                await self.ctr.telegram.send_private_owner_notification(self.cfg.chat, text)
            except OwnerDeliveryError as exc:
                delay = exc.retry_after
                if delay is None or attempt == 2 or delay > 60:
                    state = "uncertain" if str(exc) == "delivery_uncertain" else "failed"
                    self.mark(db, mid, state)
                    log.warning("gmail_telegram delivery_%s category=%s", state, str(exc))
                    return
                self.mark(db, mid, "pending")
                await self.sleep(max(delay, 2**attempt))
            except asyncio.CancelledError:
                # The receiver might already have accepted sendMessage.
                self.mark(db, mid, "uncertain")
                raise
            except Exception:  # noqa: BLE001
                self.mark(db, mid, "uncertain")
                log.warning("gmail_telegram delivery_uncertain category=unexpected")
                return
            else:
                self.mark(db, mid, "sent")
                log.info("gmail_telegram notification sent")
                return

    async def inspect(self, db: sqlite3.Connection, token: str, baseline: int, mid: str) -> None:
        meta = await self.gmail(
            token, f"messages/{mid}", format="full",
            fields="id,internalDate,labelIds,payload(headers)",
        )
        if not meta or meta.get("id") != mid or not incoming(meta):
            self.mark(db, mid, "ignored")
            return
        try:
            received = int(meta.get("internalDate") or 0)
        except (ValueError, TypeError):
            self.mark(db, mid, "ignored")
            return
        headers = meta.get("payload", {}).get("headers", [])
        senders = [h.get("value", "") for h in headers if h.get("name", "").lower() == "from"]
        addr = sender_address(senders[0], self.cfg.domains) if len(senders) == 1 else None
        if received < baseline or not addr:
            self.mark(db, mid, "ignored")
            return
        # Partial response only: the Gmail snippet and current labels, never body/attachments.
        details = await self.gmail(token, f"messages/{mid}", format="full", fields="id,labelIds,snippet")
        if not details or details.get("id") != mid or not incoming(details):
            self.mark(db, mid, "ignored")
            return
        subject = next((h.get("value", "") for h in headers if h.get("name", "").lower() == "subject"), "")
        snippet = str(details.get("snippet") or "")
        try:
            date = datetime.fromtimestamp(received / 1000, tz=UTC).isoformat(timespec="seconds")
        except (ValueError, OverflowError, OSError):
            self.mark(db, mid, "ignored")
            return
        msg = (
            f"Новое письмо Gmail\nОт: {one_line(addr, 320)}\n"
            f"Тема: {one_line(subject, 180) or '(без темы)'}\n"
            f"Получено: {date}\nФрагмент: {one_line(snippet, 200) or '(нет фрагмента)'}"
        )
        await self.deliver(db, mid, msg)

    async def tick(self, db: sqlite3.Connection) -> None:
        row = db.execute("SELECT account, baseline_ms, cursor, chat FROM cursor_state WHERE id=1").fetchone()
        if row and (row[0] != self.cfg.account or row[3] != self.cfg.chat):
            raise GmailWatchError("watch_account_or_destination_changed")
        token = await self.ctr.integrations.executor.background_oauth_access_token(
            "gmail", self.cfg.account, READ_SCOPES,
        )
        if row is None:
            baseline_ms = int(self.clock() * 1000)
            profile = await self.gmail(token, "profile", fields="historyId")
            assert profile is not None
            with db:
                db.execute(
                    "INSERT INTO cursor_state VALUES(1,?,?,?,?)",
                    (self.cfg.account, baseline_ms, history_id(profile.get("historyId")), self.cfg.chat),
                )
            log.info("gmail_telegram baseline initialized; old mail ignored mode=%s", self.cfg.mode)
            return
        _, baseline, cursor, _ = row
        await self.collect(db, token, cursor)
        pending = db.execute("SELECT message_id FROM deliveries WHERE state='pending' ORDER BY rowid LIMIT 100").fetchall()
        for (mid,) in pending:
            await self.inspect(db, token, baseline, mid)

    async def run_tick(self, db: sqlite3.Connection) -> bool:
        try:
            await self.tick(db)
        except MissingHistory:
            log.error("gmail_telegram paused: history expired; review Gmail before resetting cursor")
            return False
        except (GmailWatchError, ValueError) as exc:
            safe = str(exc) if isinstance(exc, GmailWatchError) else "configuration_or_oauth_error"
            log.warning("gmail_telegram check failed category=%s", safe)
        except Exception as exc:  # noqa: BLE001
            log.warning("gmail_telegram check failed type=%s", type(exc).__name__)
        return True

    async def run(self) -> None:
        fd = os.open(self.path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log.warning("gmail_telegram already running")
                return
            with closing(self.open_db()) as db:
                with db:
                    changed = db.execute("UPDATE deliveries SET state='uncertain' WHERE state='sending'").rowcount
                if changed:
                    log.warning("gmail_telegram interrupted deliveries requiring manual review count=%d", changed)
                # Set the mailbox cutoff at first enable without reading messages.
                # An ordinary restart never triggers an immediate history check.
                if not db.execute("SELECT 1 FROM cursor_state WHERE id=1").fetchone():
                    if not await self.run_tick(db):
                        return
                while True:
                    target = self.cfg.next_run(self.clock())
                    log.info("gmail_telegram next check at %s", target.isoformat())
                    while (remaining := target.timestamp() - self.clock()) > 0:
                        # Re-read wall time to tolerate system clock adjustments.
                        # This wait does not contact Gmail or Telegram.
                        await self.sleep(min(remaining, 60))
                    if not await self.run_tick(db):
                        return
        finally:
            os.close(fd)


async def run_configured(ctr: AppContainer) -> None:
    try:
        config = Config.from_env()
    except ValueError:
        log.error("gmail_telegram invalid configuration; watcher not started")
        return
    if config is None:
        return
    # HTTP request loggers can include query parameters; Telegram bot URLs contain tokens.
    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            await Watcher(config, ctr, client).run()
        except (OSError, sqlite3.Error) as exc:
            log.error("gmail_telegram stopped: state failure type=%s", type(exc).__name__)
