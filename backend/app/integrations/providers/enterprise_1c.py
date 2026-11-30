"""First-party 1C:Enterprise (1С:Предприятие) Integration Provider using standard OData REST API."""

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


class Enterprise1CProvider(BaseProvider):
    """Native 1C:Enterprise integration provider for ERP, accounting, counterparties and invoices."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="1c",
            name="1C:Enterprise",
            description="Интеграция с 1С:Предприятие через OData: контрагенты, счета покупателям, остатки на счетах и выставление счетов.",
            category="crm",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="Building2",
            docs_url="https://its.1c.ru/db/v83doc#bookmark:dev:TI000001358",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="1c_get_counterparties",
                provider_id="1c",
                name="Получить контрагентов из 1С",
                description="Получить список контрагентов (клиентов, поставщиков): наименование, ИНН, КПП, телефон.",
                parameters={
                    "type": "object",
                    "properties": {
                        "search": {"type": "string", "description": "Поиск по наименованию контрагента", "default": ""},
                        "inn": {"type": "string", "description": "Поиск по точному ИНН контрагента", "default": ""},
                        "top": {"type": "integer", "description": "Максимальное число возвращаемых записей", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["1c", "1с", "counterparties", "контрагенты", "клиенты", "инн"],
            ),
            ActionDef(
                id="1c_get_invoices",
                provider_id="1c",
                name="Получить счета покупателям из 1С",
                description="Список счетов на оплату покупателям: номер документа, дата, сумма, контрагент, статус оплаты.",
                parameters={
                    "type": "object",
                    "properties": {
                        "counterparty_inn": {"type": "string", "description": "Фильтр по ИНН контрагента", "default": ""},
                        "status": {"type": "string", "description": "Статус оплаты или проведения", "default": ""},
                        "top": {"type": "integer", "description": "Максимальное число записей", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["1c", "1с", "invoices", "счета", "оплата", "документы"],
            ),
            ActionDef(
                id="1c_get_bank_balance",
                provider_id="1c",
                name="Получить остатки по счетам из 1С",
                description="Получить текущие остатки денежных средств по банковским расчетным счетам организации.",
                parameters={
                    "type": "object",
                    "properties": {
                        "organization": {"type": "string", "description": "Наименование или ИНН организации (опционально)", "default": ""},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["1c", "1с", "balance", "банк", "остатки", "счета", "деньги"],
            ),
            ActionDef(
                id="1c_create_invoice",
                provider_id="1c",
                name="Создать счет на оплату в 1С",
                description="Создать новый документ 'Счет на оплату покупателю' в базе 1С.",
                parameters={
                    "type": "object",
                    "properties": {
                        "counterparty_name": {"type": "string", "description": "Наименование контрагента (покупателя)"},
                        "amount": {"type": "number", "description": "Общая сумма счета в рублях"},
                        "currency": {"type": "string", "description": "Валюта документа", "default": "RUB"},
                        "comment": {"type": "string", "description": "Комментарий к счету или назначение платежа", "default": ""},
                        "items": {
                            "type": "array",
                            "description": "Список позиций (товары или услуги)",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "description": "Наименование товара или услуги"},
                                    "quantity": {"type": "number", "description": "Количество", "default": 1},
                                    "price": {"type": "number", "description": "Цена за единицу"},
                                    "sum": {"type": "number", "description": "Сумма по позиции"},
                                },
                                "required": ["name", "price"],
                            },
                        },
                    },
                    "required": ["counterparty_name", "amount"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["1c", "1с", "create_invoice", "создать счет", "выставить счет"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="1c",
            authorize_url="",
            token_url="",
        )

    def _resolve_connection_params(
        self,
        credentials: dict[str, Any],
        settings: dict[str, Any] | None = None,
    ) -> tuple[str, str, str]:
        """Resolves (base_url, username, password/token)."""
        base_url = (
            credentials.get("base_url")
            or (settings.get("onec_base_url") if settings else None)
            or os.getenv("ONEC_BASE_URL", "http://127.0.0.1:8080/base/odata/standard.odata")
        ).strip().rstrip("/")

        username = str(
            credentials.get("username")
            or (settings.get("onec_username") if settings else None)
            or os.getenv("ONEC_USERNAME", "")
        ).strip()

        password = str(
            credentials.get("password")
            or credentials.get("access_token")
            or credentials.get("api_key")
            or (settings.get("onec_password") if settings else None)
            or os.getenv("ONEC_PASSWORD", "")
        ).strip()

        return base_url, username, password

    def _build_auth_headers(self, username: str, password: str) -> dict[str, Any]:
        headers: dict[str, str] = {"Accept": "application/json"}
        auth: Any = None
        if username and password:
            auth = (username, password)
        elif password:
            headers["Authorization"] = f"Bearer {password}"
        return {"headers": headers, "auth": auth}

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        base_url, username, password = self._resolve_connection_params(credentials)
        if not base_url:
            return False, "URL OData 1С не указан", {}

        auth_opts = self._build_auth_headers(username, password)

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{base_url}/$metadata",
                headers=auth_opts["headers"],
                auth=auth_opts["auth"],
            )
            if resp.status_code in (200, 201):
                return True, "Подключение к 1С:Предприятие OData успешно", {
                    "base_url": base_url,
                    "username": username or "anon",
                }
            return False, f"Ошибка 1С OData ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        base_url, username, password = self._resolve_connection_params(credentials)
        if not base_url:
            raise ValueError("URL OData 1С не настроен")

        auth_opts = self._build_auth_headers(username, password)

        async with httpx.AsyncClient(transport=self._http_transport, timeout=20.0) as client:
            if action_id == "1c_get_counterparties":
                search = str(args.get("search") or "").strip()
                inn = str(args.get("inn") or "").strip()
                top = int(args.get("top") or 20)

                filters: list[str] = []
                if search:
                    filters.append(f"substringof('{search}', Description)")
                if inn:
                    filters.append(f"ИНН eq '{inn}'")

                url = f"{base_url}/Catalog_Контрагенты?$format=json&$top={top}"
                if filters:
                    url += f"&$filter={' and '.join(filters)}"

                resp = await client.get(url, headers=auth_opts["headers"], auth=auth_opts["auth"])
                if resp.status_code >= 400:
                    raise RuntimeError(f"1C API Error ({resp.status_code}): {resp.text[:200]}")

                data = resp.json()
                items = data.get("value", [])
                result = []
                for it in items:
                    result.append({
                        "id": it.get("Ref_Key") or it.get("Description"),
                        "name": it.get("Description", ""),
                        "inn": it.get("ИНН", ""),
                        "kpp": it.get("КПП", ""),
                        "phone": it.get("ОсновнойТелефон", "") or it.get("Телефон", ""),
                        "is_buyer": it.get("Покупатель", True),
                    })
                return {"count": len(result), "counterparties": result}

            if action_id == "1c_get_invoices":
                top = int(args.get("top") or 20)
                inn = str(args.get("counterparty_inn") or "").strip()
                status = str(args.get("status") or "").strip()

                url = f"{base_url}/Document_СчетНаОплатуПокупателю?$format=json&$top={top}&$orderby=Date desc"
                filters = []
                if inn:
                    filters.append(f"Контрагент/ИНН eq '{inn}'")
                if status:
                    filters.append(f"СтатусОплаты eq '{status}'")
                if filters:
                    url += f"&$filter={' and '.join(filters)}"

                resp = await client.get(url, headers=auth_opts["headers"], auth=auth_opts["auth"])
                if resp.status_code >= 400:
                    raise RuntimeError(f"1C API Error ({resp.status_code}): {resp.text[:200]}")

                data = resp.json()
                items = data.get("value", [])
                invoices = []
                for it in items:
                    invoices.append({
                        "number": it.get("Number", ""),
                        "date": it.get("Date", ""),
                        "amount": it.get("СуммаДокумента", 0),
                        "currency": it.get("ВалютаДокумента_Key", "RUB"),
                        "counterparty": it.get("Контрагент_Key", ""),
                        "status": it.get("СтатусОплаты", "НеОплачен"),
                        "comment": it.get("Комментарий", ""),
                    })
                return {"count": len(invoices), "invoices": invoices}

            if action_id == "1c_get_bank_balance":
                org = str(args.get("organization") or "").strip()
                url = f"{base_url}/AccumulationRegister_БезналичныеДенежныеСредства/Balance?$format=json"
                if org:
                    url += f"&$filter=substringof('{org}', Организация/Description)"

                resp = await client.get(url, headers=auth_opts["headers"], auth=auth_opts["auth"])
                if resp.status_code >= 400:
                    # Fallback to general BankAccounts catalog
                    fallback_url = f"{base_url}/Catalog_БанковскиеСчета?$format=json&$top=10"
                    resp = await client.get(fallback_url, headers=auth_opts["headers"], auth=auth_opts["auth"])
                    if resp.status_code >= 400:
                        raise RuntimeError(f"1C API Error ({resp.status_code}): {resp.text[:200]}")

                data = resp.json()
                items = data.get("value", [])
                return {"balance_records": items, "count": len(items)}

            if action_id == "1c_create_invoice":
                payload = {
                    "Date": "",
                    "СуммаДокумента": args.get("amount", 0),
                    "Комментарий": args.get("comment", ""),
                    "Контрагент": {"Description": args.get("counterparty_name", "")},
                }
                items = args.get("items")
                if items and isinstance(items, list):
                    payload["Товары"] = [
                        {
                            "Номенклатура": {"Description": it.get("name", "")},
                            "Количество": it.get("quantity", 1),
                            "Цена": it.get("price", 0),
                            "Сумма": it.get("sum", it.get("price", 0) * it.get("quantity", 1)),
                        }
                        for it in items
                    ]

                url = f"{base_url}/Document_СчетНаОплатуПокупателю?$format=json"
                resp = await client.post(url, json=payload, headers=auth_opts["headers"], auth=auth_opts["auth"])
                if resp.status_code in (200, 201):
                    res_data = resp.json()
                    return {
                        "ok": True,
                        "invoice_number": res_data.get("Number", "NEW"),
                        "amount": res_data.get("СуммаДокумента", args.get("amount")),
                        "counterparty": args.get("counterparty_name"),
                        "status": "Черновик создан в 1С",
                    }
                raise RuntimeError(f"1C API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for 1C provider")
