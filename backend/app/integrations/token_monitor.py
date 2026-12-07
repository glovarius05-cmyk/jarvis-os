"""Opt-in background checks for first-party integrations on the Jarvis host."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

from app.integrations.models import AccountStatus
from app.integrations.service import IntegrationService
from app.runtime.inbox import InboxStore

logger = logging.getLogger(__name__)
CHECK_EVERY = 15 * 60
PROBE_EVERY = 6 * 60 * 60
WARN_BEFORE = 7 * 24 * 60 * 60
LABELS = {
    "gmail": "Gmail", "google_calendar": "Google Calendar", "google_drive": "Google Drive",
    "google_sheets": "Google Sheets", "zoom": "Zoom", "notion": "Notion",
    "discord": "Discord", "telegram": "Telegram", "twitter": "X", "linkedin": "LinkedIn",
    "youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook",
}
NOTICES = {
    "reauth": "нужен повторный вход или замена ключа в MCP Hub",
    "expiring": "срок действия закончится в течение 7 дней; автоматическое обновление недоступно",
    "unreachable": "две проверки подряд не прошли; проверьте подключение в MCP Hub",
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _telegram_identity(token: str) -> bool:
    # Bot API uses a token in the URL. Avoid the shared HTTP client's request-URL logs.
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        return False
    with build_opener(_NoRedirect()).open(f"https://api.telegram.org/bot{token}/getMe", timeout=8) as response:
        return json.load(response).get("ok") is True


class TokenMonitor:
    def __init__(self, service: IntegrationService, inbox: InboxStore, path: Path, brain: str):
        self.service, self.inbox, self.path, self.brain = service, inbox, path, brain

    def _load(self) -> dict:
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return state if isinstance(state, dict) else {}

    def _save(self, state: dict) -> None:
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(tmp, self.path)

    async def _check(self, account, row: dict, now: float) -> tuple[str, bool, bool]:
        """Outcome, whether a check was attempted, and whether OAuth refreshed."""
        provider = self.service.registry.get_provider(account.provider_id)
        credentials = self.service.storage.get_credentials(account.id) or {}
        token = str(credentials.get("access_token") or credentials.get("api_key") or "")
        expiry = float(credentials.get("expires_at") or 0)
        can_refresh = bool(credentials.get("refresh_token"))
        if not token or provider is None or account.status == AccountStatus.REAUTH_REQUIRED:
            return "reauth", True, False
        if expiry and expiry <= now and not can_refresh:
            return "reauth", True, False
        expiring = bool(expiry and not can_refresh and expiry - now <= WARN_BEFORE)
        renew = bool(can_refresh and expiry and expiry - now <= 60)
        probe = renew or now - row.get("checked", 0) >= PROBE_EVERY or row.get("failures", 0)
        if not probe:
            return ("expiring" if expiring else "cached"), False, False
        refreshed = False
        try:
            if renew:
                credentials = await asyncio.wait_for(
                    self.service.executor._ensure_fresh_token(provider, account, credentials), 25
                )
                refreshed = float(credentials.get("expires_at") or 0) > expiry
            if account.provider_id == "telegram":
                ok = await asyncio.to_thread(_telegram_identity, token)
            else:
                ok, _, _ = await asyncio.wait_for(provider.test_connection(account, credentials), 20)
        except Exception:
            current = self.service.storage.get_account(account.id)
            if current and current.status == AccountStatus.REAUTH_REQUIRED:
                return "reauth", True, refreshed
            return "failed", True, refreshed
        if not ok:
            return "failed", True, refreshed
        return ("expiring" if expiring else "ok"), True, refreshed

    async def tick(self) -> dict[str, int]:
        now = time.time()
        previous = self._load()
        current = {}
        notices = []
        counts = {"checked": 0, "ok": 0, "refreshed": 0, "attention": 0, "unconfirmed": 0}
        for account in self.service.storage.list_accounts():
            pid = account.provider_id
            if pid not in LABELS or account.status in {AccountStatus.NOT_CONNECTED, AccountStatus.PENDING}:
                continue
            # Do not probe obsolete Instagram credentials against the legacy APIs.
            if pid == "instagram" and account.metadata.get("instagram_login") != "unified":
                continue
            row = previous.get(account.id, {}).copy()
            try:
                status, checked, refreshed = await self._check(account, row, now)
            except Exception:
                status, checked, refreshed = "failed", True, False
            if checked:
                row["checked"] = now
                counts["checked"] += 1
            counts["refreshed"] += int(refreshed)
            if status == "failed":
                row["failures"] = row.get("failures", 0) + 1
                counts["unconfirmed"] += 1
                status = "unreachable" if row["failures"] >= 2 else "cached"
            elif status != "cached":
                row["failures"] = 0
                counts["ok"] += int(checked and status in {"ok", "expiring"})
            if status in NOTICES:
                counts["attention"] += 1
                if row.get("notice") != status:
                    notices.append(f"• {LABELS[pid]}: {NOTICES[status]}.")
                    row["notice"] = status
            elif status == "ok":
                row.pop("notice", None)
            current[account.id] = row
        if notices:
            await self.inbox.deliver(
                brain=self.brain, source="system", title="Токены интеграций требуют внимания",
                body="\n".join(notices), owner_chat="local:integration-health",
            )
        if current != previous:
            self._save(current)
        return counts

    async def run(self) -> None:
        await asyncio.sleep(8)
        while True:
            try:
                counts = await self.tick()
                logger.info("Integration token monitor: %s", " ".join(f"{k}={v}" for k, v in counts.items()))
            except Exception as exc:
                logger.warning("Integration token monitor failed (%s)", type(exc).__name__)
            await asyncio.sleep(CHECK_EVERY)
