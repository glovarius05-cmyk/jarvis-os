"""First-party HubSpot Integration Provider using HubSpot CRM v3 API."""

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

HUBSPOT_API_BASE = "https://api.hubapi.com/crm/v3"


class HubSpotProvider(BaseProvider):
    """Native HubSpot integration provider for CRM contacts, deals and pipeline management."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="hubspot",
            name="HubSpot",
            description="Управление сделками в воронке продаж, клиентами, контактами и компаниями в HubSpot CRM.",
            category="crm",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="Users",
            docs_url="https://developers.hubspot.com/docs/api/crm",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="hubspot_search_contacts",
                provider_id="hubspot",
                name="Поиск контактов в HubSpot",
                description="Поиск контактов и клиентов в CRM по имени, email или номеру телефона.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос (email, имя, фамилия или телефон)"},
                        "limit": {"type": "integer", "description": "Максимальное число возвращаемых контактов", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["hubspot", "contacts", "клиенты", "контакты", "поиск", "crm"],
            ),
            ActionDef(
                id="hubspot_list_deals",
                provider_id="hubspot",
                name="Список сделок в HubSpot",
                description="Получить список сделок в воронке продаж с этапами, суммами и датами закрытия.",
                parameters={
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Максимальное число сделок", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["hubspot", "deals", "сделки", "воронка", "продажи", "crm"],
            ),
            ActionDef(
                id="hubspot_create_deal",
                provider_id="hubspot",
                name="Создать сделку в HubSpot",
                description="Создать новую сделку в воронке продаж HubSpot с названием, суммой и этапом.",
                parameters={
                    "type": "object",
                    "properties": {
                        "dealname": {"type": "string", "description": "Название сделки (например 'Договор на поставку')"},
                        "amount": {"type": "number", "description": "Сумма сделки в базовой валюте"},
                        "pipeline": {"type": "string", "description": "ID воронки продаж", "default": "default"},
                        "dealstage": {"type": "string", "description": "Этап сделки в воронке", "default": "appointmentscheduled"},
                    },
                    "required": ["dealname", "amount"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["hubspot", "create_deal", "создать сделку", "продажа", "сделка"],
            ),
            ActionDef(
                id="hubspot_create_contact",
                provider_id="hubspot",
                name="Создать контакт в HubSpot",
                description="Создать нового клиента/контакт в базе CRM с email, телефоном и именем.",
                parameters={
                    "type": "object",
                    "properties": {
                        "email": {"type": "string", "description": "Email адрес контакта"},
                        "firstname": {"type": "string", "description": "Имя контакта", "default": ""},
                        "lastname": {"type": "string", "description": "Фамилия контакта", "default": ""},
                        "phone": {"type": "string", "description": "Телефон контакта", "default": ""},
                        "company": {"type": "string", "description": "Компания или организация", "default": ""},
                    },
                    "required": ["email"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["hubspot", "create_contact", "создать контакт", "клиент", "crm"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="hubspot",
            authorize_url="https://app.hubspot.com/oauth/authorize",
            token_url="https://api.hubapi.com/oauth/v1/token",
        )

    def _resolve_token(self, credentials: dict[str, Any], settings: dict[str, Any] | None = None) -> str:
        tok = str(credentials.get("access_token") or credentials.get("api_key") or "").strip()
        if not tok and settings:
            tok = str(settings.get("hubspot_api_token") or "").strip()
        if not tok:
            tok = os.getenv("HUBSPOT_API_TOKEN", "").strip()
        return tok

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token = self._resolve_token(credentials)
        if not token:
            return False, "HubSpot API токен не указан", {}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                f"{HUBSPOT_API_BASE}/objects/contacts?limit=1",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                return True, "Подключение к HubSpot CRM успешно", {"service": "HubSpot CRM v3"}
            return False, f"Ошибка HubSpot API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token = self._resolve_token(credentials)
        if not token:
            raise ValueError("HubSpot токен не настроен")

        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "hubspot_search_contacts":
                query = str(args["query"]).strip()
                limit = int(args.get("limit") or 10)
                payload = {
                    "query": query,
                    "limit": limit,
                    "properties": ["email", "firstname", "lastname", "phone", "company"],
                }
                resp = await client.post(f"{HUBSPOT_API_BASE}/objects/contacts/search", headers=headers, json=payload)
                if resp.status_code >= 400:
                    raise RuntimeError(f"HubSpot API Error ({resp.status_code}): {resp.text[:200]}")

                results = resp.json().get("results", [])
                contacts = []
                for r in results:
                    props = r.get("properties", {})
                    contacts.append({
                        "id": r.get("id"),
                        "email": props.get("email"),
                        "name": f"{props.get('firstname', '')} {props.get('lastname', '')}".strip(),
                        "phone": props.get("phone"),
                        "company": props.get("company"),
                    })
                return {"count": len(contacts), "contacts": contacts}

            if action_id == "hubspot_list_deals":
                limit = int(args.get("limit") or 20)
                params = {
                    "limit": str(limit),
                    "properties": "dealname,amount,pipeline,dealstage,closedate",
                }
                resp = await client.get(f"{HUBSPOT_API_BASE}/objects/deals", headers=headers, params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(f"HubSpot API Error ({resp.status_code}): {resp.text[:200]}")

                results = resp.json().get("results", [])
                deals = []
                for r in results:
                    props = r.get("properties", {})
                    deals.append({
                        "id": r.get("id"),
                        "dealname": props.get("dealname"),
                        "amount": props.get("amount"),
                        "stage": props.get("dealstage"),
                        "pipeline": props.get("pipeline"),
                        "closedate": props.get("closedate"),
                    })
                return {"count": len(deals), "deals": deals}

            if action_id == "hubspot_create_deal":
                payload = {
                    "properties": {
                        "dealname": args["dealname"],
                        "amount": str(args["amount"]),
                        "pipeline": args.get("pipeline", "default"),
                        "dealstage": args.get("dealstage", "appointmentscheduled"),
                    }
                }
                resp = await client.post(f"{HUBSPOT_API_BASE}/objects/deals", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    res = resp.json()
                    return {
                        "ok": True,
                        "id": res.get("id"),
                        "dealname": args["dealname"],
                        "amount": args["amount"],
                        "stage": args.get("dealstage", "appointmentscheduled"),
                    }
                raise RuntimeError(f"HubSpot API Error ({resp.status_code}): {resp.text[:200]}")

            if action_id == "hubspot_create_contact":
                props = {"email": args["email"]}
                if args.get("firstname"):
                    props["firstname"] = args["firstname"]
                if args.get("lastname"):
                    props["lastname"] = args["lastname"]
                if args.get("phone"):
                    props["phone"] = args["phone"]
                if args.get("company"):
                    props["company"] = args["company"]

                resp = await client.post(
                    f"{HUBSPOT_API_BASE}/objects/contacts",
                    headers=headers,
                    json={"properties": props},
                )
                if resp.status_code in (200, 201):
                    res = resp.json()
                    return {
                        "ok": True,
                        "id": res.get("id"),
                        "email": args["email"],
                        "name": f"{args.get('firstname', '')} {args.get('lastname', '')}".strip(),
                    }
                raise RuntimeError(f"HubSpot API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for HubSpot provider")
