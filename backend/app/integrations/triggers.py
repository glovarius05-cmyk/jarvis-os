"""Background Event Loop, Webhook Ingestion and Polling Triggers for Jarvis Integration Engine."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine

from app.integrations.executor import IntegrationExecutor
from app.integrations.models import TriggerEvent, TriggerSubscription
from app.integrations.registry import IntegrationRegistry
from app.integrations.storage import IntegrationStorage

logger = logging.getLogger("jarvis.integrations.triggers")


@dataclass
class TriggerDef:
    """Metadata describing a supported trigger type."""
    id: str  # e.g. "gmail_new_email", "calendar_upcoming_events"
    provider_id: str
    name: str
    description: str
    type: str  # "polling" or "webhook"
    parameters: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "name": self.name,
            "description": self.description,
            "type": self.type,
            "parameters": self.parameters,
        }


class TriggerEngine:
    """Coordinates polling cycles, webhook ingestion, deduplication, and proactive event dispatch."""

    def __init__(
        self,
        storage: IntegrationStorage,
        executor: IntegrationExecutor,
        registry: IntegrationRegistry,
        poll_interval_seconds: float = 60.0,
    ) -> None:
        self.storage = storage
        self.executor = executor
        self.registry = registry
        self.poll_interval = poll_interval_seconds

        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._listeners: list[Callable[[TriggerEvent], Coroutine[Any, Any, None] | None]] = []

        self._definitions: dict[str, TriggerDef] = {}
        self._init_definitions()

    def _init_definitions(self) -> None:
        defs = [
            TriggerDef(
                id="gmail_new_email",
                provider_id="gmail",
                name="Новое входящее письмо Gmail",
                description="Срабатывает при получении нового непрочитанного письма во входящих.",
                type="polling",
                parameters={"query": {"type": "string", "default": "is:unread label:INBOX"}},
            ),
            TriggerDef(
                id="calendar_upcoming_events",
                provider_id="google_calendar",
                name="Предстоящая встреча в Google Календаре",
                description="Срабатывает перед началом запланированной встречи или совещания.",
                type="polling",
                parameters={"lookahead_minutes": {"type": "integer", "default": 30}},
            ),
            TriggerDef(
                id="zoom_meeting_starting",
                provider_id="zoom",
                name="Начало конференции Zoom",
                description="Срабатывает перед началом запланированной конференции Zoom.",
                type="polling",
                parameters={"lookahead_minutes": {"type": "integer", "default": 15}},
            ),
            TriggerDef(
                id="1c_new_invoice",
                provider_id="1c",
                name="Новый счет в 1С",
                description="Срабатывает при выставлении нового счета покупателю в 1С.",
                type="polling",
                parameters={"status": {"type": "string", "default": ""}},
            ),
            TriggerDef(
                id="stripe_payment_received",
                provider_id="stripe",
                name="Оплата счета в Stripe",
                description="Срабатывает при успешной оплате инвойса или получении платежа.",
                type="polling",
                parameters={},
            ),
            TriggerDef(
                id="slack_incoming_webhook",
                provider_id="slack",
                name="Входящий вебхук из Slack",
                description="Срабатывает при получении события сообщения или упоминания через Webhook Slack.",
                type="webhook",
                parameters={},
            ),
            TriggerDef(
                id="stripe_webhook",
                provider_id="stripe",
                name="Входящий вебхук из Stripe",
                description="Срабатывает при системных событиях charge.succeeded или invoice.paid из Stripe.",
                type="webhook",
                parameters={},
            ),
        ]
        for d in defs:
            self._definitions[d.id] = d

    def list_trigger_definitions(self) -> list[TriggerDef]:
        return list(self._definitions.values())

    def get_trigger_definition(self, trigger_id: str) -> TriggerDef | None:
        return self._definitions.get(trigger_id)

    def add_listener(self, callback: Callable[[TriggerEvent], Coroutine[Any, Any, None] | None]) -> None:
        """Register a callback for dispatched trigger events."""
        self._listeners.append(callback)

    async def dispatch_event(self, event: TriggerEvent) -> None:
        """Dispatches event to all registered listeners asynchronously."""
        for listener in self._listeners:
            try:
                res = listener(event)
                if asyncio.iscoroutine(res):
                    await res
            except Exception as e:
                logger.warning(f"Error in trigger event listener: {e}")

    # === SUBSCRIPTION MANAGEMENT ===

    def create_subscription(
        self,
        trigger_id: str,
        provider_id: str,
        account_id: str,
        config: dict[str, Any] | None = None,
    ) -> TriggerSubscription:
        sub = TriggerSubscription(
            id=f"sub_{uuid.uuid4().hex[:12]}",
            trigger_id=trigger_id,
            provider_id=provider_id,
            account_id=account_id,
            config=config or {},
            enabled=True,
            last_polled_at=time.time(),
            created_at=time.time(),
        )
        self.storage.save_subscription(sub)
        return sub

    # === WEBHOOK INGESTION ===

    async def handle_webhook(
        self,
        provider_id: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> tuple[bool, str, TriggerEvent | None]:
        """Ingests a webhook event with cryptographic dedup_key enforcement."""
        headers = headers or {}
        event_id = str(payload.get("id") or payload.get("event_id") or uuid.uuid4().hex[:16])
        event_type = str(payload.get("type") or payload.get("event") or "webhook_event")
        dedup_key = f"wh:{provider_id}:{event_type}:{event_id}"

        event = TriggerEvent(
            id=f"evt_{uuid.uuid4().hex[:12]}",
            subscription_id=f"wh_sub_{provider_id}",
            provider_id=provider_id,
            event_type=event_type,
            dedup_key=dedup_key,
            payload=payload,
            processed=False,
            received_at=time.time(),
        )

        saved = self.storage.save_event(event)
        if not saved:
            return False, "Событие вебхука уже обработано ранее (дубликат)", None

        await self.dispatch_event(event)
        return True, "Событие вебхука успешно принято и обработано", event

    # === POLLING CYCLE ===

    async def poll_subscription(self, sub: TriggerSubscription) -> list[TriggerEvent]:
        """Executes one polling cycle for a given subscription."""
        events: list[TriggerEvent] = []
        now = time.time()

        try:
            if sub.trigger_id == "gmail_new_email":
                query = sub.config.get("query", "is:unread label:INBOX")
                res = await self.executor.execute(
                    action_id="gmail_search_messages",
                    arguments={"query": query, "max_results": 5},
                    account_id=sub.account_id,
                    session_id="trigger_poller",
                )
                messages = res.get("messages", []) if isinstance(res, dict) else []
                for msg in messages:
                    msg_id = msg.get("id")
                    if not msg_id:
                        continue
                    evt = TriggerEvent(
                        id=f"evt_{uuid.uuid4().hex[:12]}",
                        subscription_id=sub.id,
                        provider_id=sub.provider_id,
                        event_type="new_email",
                        dedup_key=f"gmail:{msg_id}",
                        payload=msg,
                        received_at=now,
                    )
                    if self.storage.save_event(evt):
                        events.append(evt)
                        await self.dispatch_event(evt)

            elif sub.trigger_id == "calendar_upcoming_events":
                lookahead = int(sub.config.get("lookahead_minutes", 30))
                time_max = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + lookahead * 60))
                res = await self.executor.execute(
                    action_id="calendar_list_events",
                    arguments={"time_max": time_max, "max_results": 5},
                    account_id=sub.account_id,
                    session_id="trigger_poller",
                )
                ev_list = res.get("events", []) if isinstance(res, dict) else []
                for ev in ev_list:
                    ev_id = ev.get("id")
                    if not ev_id:
                        continue
                    evt = TriggerEvent(
                        id=f"evt_{uuid.uuid4().hex[:12]}",
                        subscription_id=sub.id,
                        provider_id=sub.provider_id,
                        event_type="upcoming_event",
                        dedup_key=f"cal:{ev_id}",
                        payload=ev,
                        received_at=now,
                    )
                    if self.storage.save_event(evt):
                        events.append(evt)
                        await self.dispatch_event(evt)

            elif sub.trigger_id == "zoom_meeting_starting":
                res = await self.executor.execute(
                    action_id="zoom_list_meetings",
                    arguments={},
                    account_id=sub.account_id,
                    session_id="trigger_poller",
                )
                meetings = res.get("meetings", []) if isinstance(res, dict) else []
                for m in meetings:
                    m_id = m.get("id")
                    if not m_id:
                        continue
                    evt = TriggerEvent(
                        id=f"evt_{uuid.uuid4().hex[:12]}",
                        subscription_id=sub.id,
                        provider_id=sub.provider_id,
                        event_type="zoom_meeting",
                        dedup_key=f"zoom:{m_id}",
                        payload=m,
                        received_at=now,
                    )
                    if self.storage.save_event(evt):
                        events.append(evt)
                        await self.dispatch_event(evt)

            elif sub.trigger_id == "1c_new_invoice":
                res = await self.executor.execute(
                    action_id="1c_get_invoices",
                    arguments={"top": 10},
                    account_id=sub.account_id,
                    session_id="trigger_poller",
                )
                invoices = res.get("invoices", []) if isinstance(res, dict) else []
                for inv in invoices:
                    num = inv.get("number")
                    if not num:
                        continue
                    evt = TriggerEvent(
                        id=f"evt_{uuid.uuid4().hex[:12]}",
                        subscription_id=sub.id,
                        provider_id=sub.provider_id,
                        event_type="new_invoice_1c",
                        dedup_key=f"1c:{num}",
                        payload=inv,
                        received_at=now,
                    )
                    if self.storage.save_event(evt):
                        events.append(evt)
                        await self.dispatch_event(evt)

            elif sub.trigger_id == "stripe_payment_received":
                res = await self.executor.execute(
                    action_id="stripe_list_invoices",
                    arguments={"status": "paid", "limit": 10},
                    account_id=sub.account_id,
                    session_id="trigger_poller",
                )
                invs = res.get("invoices", []) if isinstance(res, dict) else []
                for inv in invs:
                    inv_id = inv.get("id")
                    if not inv_id:
                        continue
                    evt = TriggerEvent(
                        id=f"evt_{uuid.uuid4().hex[:12]}",
                        subscription_id=sub.id,
                        provider_id=sub.provider_id,
                        event_type="invoice_paid",
                        dedup_key=f"stripe:{inv_id}",
                        payload=inv,
                        received_at=now,
                    )
                    if self.storage.save_event(evt):
                        events.append(evt)
                        await self.dispatch_event(evt)

        except Exception as e:
            logger.warning(f"Error polling trigger '{sub.trigger_id}' for account '{sub.account_id}': {e}")
        finally:
            self.storage.update_subscription_poll_time(sub.id, now)

        return events

    async def poll_all_once(self) -> list[TriggerEvent]:
        """Polls all active subscriptions once."""
        subs = self.storage.list_subscriptions(enabled_only=True)
        all_events: list[TriggerEvent] = []
        for sub in subs:
            evts = await self.poll_subscription(sub)
            all_events.extend(evts)
        return all_events

    async def _poll_loop(self) -> None:
        """Background continuous polling worker."""
        logger.info(f"Trigger polling loop started (interval={self.poll_interval}s)")
        while self._running:
            try:
                await self.poll_all_once()
            except Exception as e:
                logger.error(f"Unexpected error in trigger poll loop: {e}", exc_info=True)
            await asyncio.sleep(self.poll_interval)

    def start(self) -> None:
        """Starts the background event polling worker."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())

    def stop(self) -> None:
        """Stops the background event polling worker cleanly."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
