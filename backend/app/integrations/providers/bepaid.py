"""Test-only bePaid hosted checkout with a durable, deduplicated order register."""

from __future__ import annotations

import base64
import hmac
import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.integrations.models import ActionDef, AuthType, ConnectedAccount, ProviderMeta, RiskLevel
from app.integrations.oauth import OAuthClientConfig
from app.integrations.providers.base import BaseProvider
from app.security.secrets import SecretStore

CHECKOUTS = "https://checkout.bepaid.by/ctp/api/checkouts"
BALANCE = "https://gateway.bepaid.by/balance"
HEADERS = {"Accept": "application/json", "X-API-Version": "2"}
ORDER_RE = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"


class BePaidProvider(BaseProvider):
    def __init__(self, state_dir: Path, secrets: SecretStore, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._db = state_dir / "bepaid.sqlite3"
        self._secrets = secrets
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    shop TEXT NOT NULL, order_id TEXT NOT NULL, tracking_id TEXT NOT NULL UNIQUE,
                    amount INTEGER NOT NULL, description TEXT NOT NULL, method TEXT NOT NULL,
                    state TEXT NOT NULL, checkout_data TEXT NOT NULL DEFAULT '',
                    uid TEXT UNIQUE, created_at REAL NOT NULL,
                    PRIMARY KEY (shop, order_id))
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._db, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta("bepaid", "bePaid (тест)", "Тестовые ссылки для карт и ЕРИП, без списаний.",
                            "crm", AuthType.API_KEY, icon="CreditCard",
                            docs_url="https://docs.bepaid.by/ru/", maturity="experimental")

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(provider_id="bepaid", authorize_url="", token_url="")

    def list_actions(self) -> list[ActionDef]:
        order = {"type": "string", "description": "Уникальный номер заказа (ASCII, до 64 символов)"}
        return [
            ActionDef("bepaid_create_checkout", "bepaid", "Создать тестовую ссылку bePaid",
                      "После подтверждения создаёт ссылку без отправки клиенту. Сумма в копейках BYN.",
                      {"type": "object", "properties": {
                          "order_id": order, "amount_minor": {"type": "integer"},
                          "description": {"type": "string"},
                          "method": {"type": "string", "enum": ["credit_card", "erip"]},
                      }, "required": ["order_id", "amount_minor", "description", "method"]},
                      risk_level=RiskLevel.SENSITIVE, tags=["bepaid", "оплата", "ерип"]),
            ActionDef("bepaid_get_status", "bepaid", "Статус тестового счёта",
                      "Сверка состояния заказа с bePaid без изменения платежа.",
                      {"type": "object", "properties": {"order_id": order}, "required": ["order_id"]}),
            ActionDef("bepaid_list_orders", "bepaid", "Последние тестовые счета",
                      "Последние 50 тестовых счетов для сводки по оплатам.",
                      {"type": "object", "properties": {}}),
        ]

    @staticmethod
    def _credentials(credentials: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
        extra = credentials.get("raw_data") or credentials
        shop = str(extra.get("shop_id") or "").strip()
        key = str(credentials.get("access_token") or "").strip()
        if not re.fullmatch(r"[0-9]{1,24}", shop) or not key:
            raise ValueError("Укажите Shop ID и Secret Key bePaid.")
        return shop, key, extra

    @staticmethod
    def _public_key(value: str) -> rsa.RSAPublicKey:
        raw = value.strip()
        if not raw.startswith("-----BEGIN"):
            raw = "-----BEGIN PUBLIC KEY-----\n" + raw + "\n-----END PUBLIC KEY-----"
        key = serialization.load_pem_public_key(raw.encode("ascii"))
        if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 2048:
            raise ValueError("Нужен публичный RSA-ключ магазина bePaid.")
        return key

    async def test_connection(self, account: ConnectedAccount, credentials: dict[str, Any]
                              ) -> tuple[bool, str, dict[str, Any]]:
        try:
            shop, secret, extra = self._credentials(credentials)
            self._public_key(str(extra.get("public_key") or ""))
            service = str(extra.get("erip_service_no") or "").strip()
            if service and not re.fullmatch(r"[0-9]{8}", service):
                raise ValueError("Код услуги ЕРИП должен содержать 8 цифр.")
            # A read-only merchant API is used: connection never creates a checkout.
            async with httpx.AsyncClient(transport=self._http_transport, timeout=8, trust_env=False) as client:
                result = await client.post(BALANCE, auth=(shop, secret), headers=HEADERS,
                                           json={"request": {"currency": "BYN"}})
                if result.status_code != 200 or result.json().get("status") != "successful":
                    return False, "bePaid не подтвердил доступ к балансу BYN. Проверьте ключи и права магазина.", {}
        except (ValueError, TypeError, AttributeError, httpx.HTTPError):
            return False, "Не удалось проверить bePaid: проверьте реквизиты, RSA-ключ и доступ к API баланса.", {}
        return True, "Подключение проверено. Jarvis создаёт только тестовые платежи.", {
            "verified_name": f"bePaid shop {shop}", "shop_id": shop, "test_only": True,
        }

    @staticmethod
    def _summary(row: sqlite3.Row) -> dict[str, Any]:
        return {"order_id": row["order_id"], "tracking_id": row["tracking_id"],
                "amount_minor": row["amount"], "currency": "BYN", "method": row["method"],
                "status": row["state"], "test": True, "created_at": row["created_at"]}

    @staticmethod
    def _callback(account_id: str) -> str:
        origin = urlsplit(os.getenv("JARVIS_BEPAID_WEBHOOK_ORIGIN", "").strip())
        if not origin.geturl():
            return ""
        if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
                or origin.path not in {"", "/"} or origin.query or origin.fragment):
            raise ValueError("JARVIS_BEPAID_WEBHOOK_ORIGIN должен быть HTTPS origin без пути.")
        return f"https://{origin.netloc}/hooks/bepaid/{account_id}"

    def _get(self, shop: str, order_id: str) -> sqlite3.Row | None:
        with self._connect() as db:
            return db.execute("SELECT * FROM orders WHERE shop=? AND order_id=?", (shop, order_id)).fetchone()

    async def execute_action(self, action_id: str, args: dict[str, Any], account: ConnectedAccount,
                             credentials: dict[str, Any]) -> Any:
        shop, secret, extra = self._credentials(credentials)
        if action_id == "bepaid_list_orders":
            with self._connect() as db:
                rows = db.execute("SELECT * FROM orders WHERE shop=? ORDER BY created_at DESC LIMIT 50", (shop,))
                return {"orders": [self._summary(row) for row in rows]}
        order_id = args.get("order_id")
        if not isinstance(order_id, str) or not re.fullmatch(ORDER_RE, order_id):
            raise ValueError("Недопустимый номер заказа.")
        if action_id == "bepaid_get_status":
            return await self._status(shop, secret, order_id)
        if action_id != "bepaid_create_checkout":
            raise ValueError("Неизвестное действие bePaid.")
        amount, desc, method = args.get("amount_minor"), args.get("description"), args.get("method")
        if type(amount) is not int or not 1 <= amount <= 99_999_999:
            raise ValueError("Сумма должна быть положительным целым числом копеек BYN.")
        if not isinstance(desc, str) or not 1 <= len(desc.strip()) <= 160 or method not in ("credit_card", "erip"):
            raise ValueError("Укажите способ оплаты и описание до 160 символов.")
        desc = desc.strip()
        tracking_id = uuid.uuid4().hex
        payment_method: dict[str, Any] = {"types": [method]}
        if method == "erip":
            service = str(extra.get("erip_service_no") or "").strip()
            if not re.fullmatch(r"[0-9]{8}", service):
                raise ValueError("Сначала задайте код услуги ЕРИП для магазина.")
            payment_method["erip"] = {"account_number": tracking_id, "service_no": int(service)}
        callback = self._callback(account.id)
        params: dict[str, Any] = {
            "test": True, "transaction_type": "payment", "payment_method": payment_method,
            "order": {"amount": amount, "currency": "BYN", "description": desc, "tracking_id": tracking_id},
        }
        if callback:
            params["settings"] = {"notification_url": callback}

        # Reserve before any provider call; retries after a crash never create a second checkout.
        with self._connect() as db:
            created = db.execute(
                "INSERT OR IGNORE INTO orders(shop,order_id,tracking_id,amount,description,method,state,created_at)"
                " VALUES(?,?,?,?,?,?,'reconciliation_required',?)",
                (shop, order_id, tracking_id, amount, desc, method, time.time()),
            ).rowcount
        if not created:
            row = self._get(shop, order_id)
            if row is None or (row["amount"], row["description"], row["method"]) != (amount, desc, method):
                raise ValueError("Этот номер заказа уже зарезервирован с другими параметрами.")
            result = self._summary(row)
            if row["checkout_data"] and row["state"] == "awaiting_payment":
                result["checkout_url"] = json.loads(self._secrets.decrypt(row["checkout_data"]))["url"]
            return result

        try:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=12, trust_env=False) as client:
                response = await client.post(CHECKOUTS, auth=(shop, secret), headers=HEADERS,
                                             json={"checkout": params})
                response.raise_for_status()
                checkout = response.json()["checkout"]
                token, url = checkout["token"], checkout["redirect_url"]
            parsed = urlsplit(url)
            if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,160}", token)
                    or parsed.scheme != "https" or parsed.netloc != "checkout.bepaid.by"):
                raise ValueError("Недопустимый ответ платёжной страницы.")
        except (httpx.HTTPError, TypeError, ValueError, KeyError):
            return {"order_id": order_id, "tracking_id": tracking_id, "status": "reconciliation_required",
                    "test": True, "message": "Исход неизвестен. Сверьте tracking_id в кабинете bePaid. Повтора не будет."}
        with self._connect() as db:
            db.execute("UPDATE orders SET state=CASE WHEN state='reconciliation_required' THEN 'awaiting_payment' ELSE state END,"
                       " checkout_data=? WHERE tracking_id=?",
                       (self._secrets.encrypt(json.dumps({"token": token, "url": url})), tracking_id))
        return {**self._summary(self._get(shop, order_id)), "checkout_url": url}

    async def _status(self, shop: str, secret: str, order_id: str) -> dict[str, Any]:
        row = self._get(shop, order_id)
        if row is None:
            raise ValueError("Тестовый счёт не найден.")
        if row["state"] == "paid" or not row["checkout_data"]:
            return self._summary(row)
        token = json.loads(self._secrets.decrypt(row["checkout_data"]))["token"]
        try:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=8, trust_env=False) as client:
                response = await client.get(f"{CHECKOUTS}/{token}", auth=(shop, secret), headers=HEADERS)
                if response.status_code == 200:
                    checkout = response.json().get("checkout", {})
                    self._apply_checkout_status(shop, checkout)
                    return self._summary(self._get(shop, order_id))
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            pass
        return {**self._summary(row), "provider_check": "unavailable"}

    def _apply_checkout_status(self, shop: str, checkout: dict[str, Any]) -> bool:
        if checkout.get("test") is not True or checkout.get("transaction_type") != "payment":
            return False
        order = checkout.get("order") or {}
        if checkout.get("expired") is True:
            with self._connect() as db:
                db.execute("UPDATE orders SET state='expired' WHERE shop=? AND tracking_id=? "
                           "AND amount=? AND ?='BYN' AND state!='paid'",
                           (shop, order.get("tracking_id"), order.get("amount"), order.get("currency")))
            return True
        if checkout.get("status") != "successful":
            return True
        payment = (checkout.get("gateway_response") or {}).get("payment") or {}
        return (payment.get("type") == "payment" and payment.get("status") == "successful"
                and payment.get("amount") == order.get("amount")
                and payment.get("currency") == order.get("currency")
                and self._mark_paid(shop, order.get("tracking_id"), order.get("amount"),
                                    order.get("currency"), payment.get("uid")))

    def _mark_paid(self, shop: str, tracking: Any, amount: Any, currency: Any, uid: Any) -> bool:
        if (not isinstance(tracking, str) or type(amount) is not int or currency != "BYN"
                or not isinstance(uid, str) or not 1 <= len(uid) <= 160):
            return False
        try:
            with self._connect() as db:
                return bool(db.execute(
                    "UPDATE orders SET state='paid', uid=? WHERE shop=? AND tracking_id=? AND amount=? "
                    "AND (uid IS NULL OR uid=?)",
                    (uid, shop, tracking, amount, uid),
                ).rowcount)
        except sqlite3.IntegrityError:
            return False

    def apply_webhook(self, credentials: dict[str, Any], raw: bytes, authorization: str, signature: str) -> bool:
        shop, secret, extra = self._credentials(credentials)
        try:
            scheme, encoded = authorization.split(" ", 1)
            basic = base64.b64decode(encoded, validate=True)
            if scheme.lower() != "basic" or not hmac.compare_digest(basic, f"{shop}:{secret}".encode()):
                return False
            self._public_key(str(extra.get("public_key") or "")).verify(
                base64.b64decode(signature, validate=True), raw, padding.PKCS1v15(), hashes.SHA256())
            payload = json.loads(raw)
            transaction = payload.get("transaction")
            if transaction is None:
                return self._apply_checkout_status(shop, payload.get("checkout") or payload)
            if transaction.get("test") is not True:
                return False
            if transaction.get("status") == "successful" and transaction.get("type") == "payment":
                return self._mark_paid(shop, transaction.get("tracking_id"), transaction.get("amount"),
                                       transaction.get("currency"), transaction.get("uid"))
            # Non-success and non-payment notifications never change the order.
            return True
        except (UnicodeError, AttributeError, ValueError, TypeError, InvalidSignature):
            return False
