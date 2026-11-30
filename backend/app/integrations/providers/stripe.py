"""First-party Stripe Integration Provider using official Stripe REST API v1."""

from __future__ import annotations

import os
from typing import Any

import httpx

from app.integrations.models import (
    ActionDef,
    AuthType,
    ConnectedAccount,
    ProviderMeta,
    RiskLevel,
)
from app.integrations.oauth import OAuthClientConfig
from app.integrations.providers.base import BaseProvider

STRIPE_API_BASE = "https://api.stripe.com/v1"


class StripeProvider(BaseProvider):
    """Native Stripe integration provider for payments, balances, invoices and payment links."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="stripe",
            name="Stripe",
            description="Платежи, балансы, выставление счетов клиентам и генерация ссылок на оплату через Stripe.",
            category="crm",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="CreditCard",
            docs_url="https://stripe.com/docs/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="stripe_get_balance",
                provider_id="stripe",
                name="Получить баланс Stripe",
                description="Получить доступный (available) и находящийся в обработке (pending) денежный баланс компании в Stripe.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["stripe", "balance", "баланс", "деньги", "счет", "финансы"],
            ),
            ActionDef(
                id="stripe_list_invoices",
                provider_id="stripe",
                name="Список инвойсов в Stripe",
                description="Получить список выставленных счетов клиентам со статусами оплаты (paid, open, draft, void).",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Максимальное число возвращаемых счетов", "default": 20},
                        "status": {"type": "string", "description": "Фильтр по статусу: 'paid', 'open', 'draft', 'uncollectible', 'void'", "default": ""},
                        "customer": {"type": "string", "description": "ID клиента (cus_XXXXXXXXXXXXXX)", "default": ""},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["stripe", "invoices", "инвойсы", "счета", "оплата"],
            ),
            ActionDef(
                id="stripe_list_customers",
                provider_id="stripe",
                name="Поиск клиентов в Stripe",
                description="Поиск клиентов компании в Stripe по email или просмотр последних зарегистрированных покупателей.",
                parameters={
                    "type": "object",
                    "properties": {
                        "email": {"type": "string", "description": "Фильтр по точному email покупателя", "default": ""},
                        "limit": {"type": "integer", "description": "Максимальное число клиентов", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["stripe", "customers", "клиенты", "покупатели", "поиск"],
            ),
            ActionDef(
                id="stripe_create_payment_link",
                provider_id="stripe",
                name="Создать ссылку на оплату в Stripe",
                description="Сгенерировать защищенную ссылку на оплату (Payment Link) для отправки клиенту.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Название товара или услуги для счета"},
                        "amount_cents": {"type": "integer", "description": "Сумма к оплате в минимальных единицах валюты (например 1000 для $10.00)"},
                        "currency": {"type": "string", "description": "Код валюты в нижнем регистре (например 'usd', 'eur', 'rub')", "default": "usd"},
                        "quantity": {"type": "integer", "description": "Количество единиц товара", "default": 1},
                    },
                    "required": ["title", "amount_cents"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["stripe", "payment_link", "ссылка на оплату", "оплатить", "счет"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="stripe",
            authorize_url="",
            token_url="",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("stripe_secret_key") or "").strip()
        if not tok:
            tok = os.getenv("STRIPE_SECRET_KEY", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "Stripe Secret Key не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{STRIPE_API_BASE}/balance",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                livemode = data.get("livemode", False)
                mode_str = "Live mode" if livemode else "Test mode"
                return True, f"Подключение к Stripe успешно ({mode_str})", {"livemode": livemode}
            return False, f"Ошибка Stripe API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("Stripe секретный ключ не настроен")

        headers = {"Authorization": f"Bearer {token}"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "stripe_get_balance":
                resp = await client.get(f"{STRIPE_API_BASE}/balance", headers=headers)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Stripe API Error ({resp.status_code}): {resp.text[:200]}")

                b = resp.json()
                available = [
                    {"currency": a.get("currency"), "amount": a.get("amount", 0) / 100.0}
                    for a in b.get("available", [])
                ]
                pending = [
                    {"currency": p.get("currency"), "amount": p.get("amount", 0) / 100.0}
                    for p in b.get("pending", [])
                ]
                return {
                    "livemode": b.get("livemode", False),
                    "available": available,
                    "pending": pending,
                }

            if action_id == "stripe_list_invoices":
                limit = int(args.get("limit") or 20)
                params: dict[str, Any] = {"limit": limit}
                if args.get("status"):
                    params["status"] = args["status"]
                if args.get("customer"):
                    params["customer"] = args["customer"]

                resp = await client.get(f"{STRIPE_API_BASE}/invoices", headers=headers, params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Stripe API Error ({resp.status_code}): {resp.text[:200]}")

                invoices = resp.json().get("data", [])
                out = []
                for inv in invoices:
                    out.append({
                        "id": inv.get("id"),
                        "number": inv.get("number"),
                        "customer": inv.get("customer"),
                        "customer_email": inv.get("customer_email"),
                        "status": inv.get("status"),
                        "amount_due": (inv.get("amount_due") or 0) / 100.0,
                        "amount_paid": (inv.get("amount_paid") or 0) / 100.0,
                        "currency": inv.get("currency"),
                        "hosted_invoice_url": inv.get("hosted_invoice_url"),
                    })
                return {"count": len(out), "invoices": out}

            if action_id == "stripe_list_customers":
                limit = int(args.get("limit") or 20)
                params = {"limit": limit}
                if args.get("email"):
                    params["email"] = args["email"]

                resp = await client.get(f"{STRIPE_API_BASE}/customers", headers=headers, params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"Stripe API Error ({resp.status_code}): {resp.text[:200]}")

                customers = resp.json().get("data", [])
                out = []
                for c in customers:
                    out.append({
                        "id": c.get("id"),
                        "name": c.get("name"),
                        "email": c.get("email"),
                        "phone": c.get("phone"),
                        "currency": c.get("currency"),
                        "created": c.get("created"),
                    })
                return {"count": len(out), "customers": out}

            if action_id == "stripe_create_payment_link":
                title = str(args["title"]).strip()
                amount_cents = int(args["amount_cents"])
                currency = str(args.get("currency") or "usd").strip().lower()
                quantity = int(args.get("quantity") or 1)

                form_data = {
                    "line_items[0][price_data][currency]": currency,
                    "line_items[0][price_data][unit_amount]": str(amount_cents),
                    "line_items[0][price_data][product_data][name]": title,
                    "line_items[0][quantity]": str(quantity),
                }

                resp = await client.post(f"{STRIPE_API_BASE}/payment_links", headers=headers, data=form_data)
                if resp.status_code in (200, 201):
                    res = resp.json()
                    return {
                        "ok": True,
                        "id": res.get("id"),
                        "url": res.get("url"),
                        "active": res.get("active", True),
                        "amount": amount_cents / 100.0,
                        "currency": currency,
                    }
                raise RuntimeError(f"Stripe API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for Stripe provider")
