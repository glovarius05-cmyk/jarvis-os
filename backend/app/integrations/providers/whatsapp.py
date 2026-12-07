"""First-party WhatsApp Integration Provider using official WhatsApp Business Cloud API."""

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
from app.integrations.whatsapp_contacts import apply_meta_test_recipient_alias

WHATSAPP_API_BASE = "https://graph.facebook.com/v25.0"


def _message_error(response: httpx.Response) -> RuntimeError:
    try:
        raw = response.json()
        payload = raw.get("error", {}) if isinstance(raw, dict) else {}
        payload = payload if isinstance(payload, dict) else {}
    except ValueError:
        payload = {}
    code = payload.get("code")
    message = str(payload.get("message", "")).casefold()
    if code == 10 and "paid message account" in message:
        reason = ("Контакт найден, но Meta запретила отправку: у подключения нет доступа к аккаунту "
                  "обмена сообщениями этого номера. Проверьте доступ и привязку номера в Meta. "
                  "Для ручной отправки откройте контакт в адресной книге кнопкой «Открыть WhatsApp».")
    elif code in (10, 200):
        reason = "Meta не разрешила этому подключению отправлять сообщения. Проверьте право whatsapp_business_messaging."
    elif code == 131030:
        reason = "Получатель не разрешён для тестового номера. Добавьте его в список тестовых получателей Meta."
    elif code == 131047:
        reason = "Свободный текст недоступен после 24-часового окна. Нужен входящий ответ или одобренный шаблон."
    elif code == 131042:
        reason = "Meta сообщила о проблеме с оплатой аккаунта WhatsApp Business. Проверьте настройки Meta."
    elif code == 190:
        reason = "Meta отклонила токен. Проверьте авторизацию подключения WhatsApp."
    else:
        reason = "Meta не приняла запрос на отправку."
    diagnostic = f"Meta WhatsApp HTTP {response.status_code}"
    if type(code) is int:
        diagnostic += f", код #{code}"
    return RuntimeError(f"{diagnostic}. {reason}")


class WhatsAppProvider(BaseProvider):
    """Native WhatsApp Business integration provider for messaging, templates, and document dispatch."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="whatsapp",
            name="WhatsApp Business",
            description="Отправка сообщений, шаблонов, документов и уведомлений клиентам через WhatsApp Cloud API.",
            category="comms",
            auth_type=AuthType.API_KEY,
            supported_scopes=[],
            default_scopes=[],
            icon="MessageSquare",
            docs_url="https://developers.facebook.com/docs/whatsapp/cloud-api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="whatsapp_send_message",
                provider_id="whatsapp",
                name="Отправить сообщение в WhatsApp",
                description="Отправить текст с подтверждением. Для запроса по имени передайте имя в recipient_name: искать номер вручную не нужно. Укажите ровно одно: номер (to), точное сохранённое имя (recipient_name) или ID контакта, выбранного пользователем (recipient_contact_id). При нескольких совпадениях спросите пользователя; не угадывайте.",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Номер телефона получателя в международном формате без плюса (например 79991234567)"},
                        "recipient_name": {"type": "string", "description": "Имя, как его указал пользователь. Jarvis сам проверит адресную книгу."},
                        "recipient_contact_id": {"type": "string", "description": "ID контакта, только после выбора пользователем"},
                        "text": {"type": "string", "description": "Текст сообщения для отправки"},
                        "preview_url": {"type": "boolean", "description": "Включить предпросмотр веб-ссылок", "default": False},
                    },
                    "required": ["text"],
                },
                risk_level=RiskLevel.SENSITIVE,
                tags=["whatsapp", "message", "send", "ватсап", "сообщение", "отправить"],
            ),
            ActionDef(
                id="whatsapp_send_template",
                provider_id="whatsapp",
                name="Отправить шаблонное сообщение в WhatsApp",
                description="Отправить зарегистрированный бизнес-шаблон WhatsApp клиенту (для начала диалога или уведомлений).",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Номер телефона получателя"},
                        "template_name": {"type": "string", "description": "Системное название шаблона в WhatsApp Business Manager"},
                        "language_code": {"type": "string", "description": "Код языка шаблона (например 'ru' или 'en')", "default": "ru"},
                    },
                    "required": ["to", "template_name"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["whatsapp", "template", "шаблон", "рассылка", "уведомление"],
            ),
            ActionDef(
                id="whatsapp_send_document",
                provider_id="whatsapp",
                name="Отправить документ в WhatsApp",
                description="Отправить PDF-файл, счет или документ клиенту в чат WhatsApp по прямой ссылке.",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Номер телефона получателя"},
                        "document_url": {"type": "string", "description": "Прямой URL файла или документа (PDF, DOCX и т.д.)"},
                        "filename": {"type": "string", "description": "Отображаемое имя файла (например 'Счет_на_оплату.pdf')", "default": "document.pdf"},
                        "caption": {"type": "string", "description": "Подпись к документу", "default": ""},
                    },
                    "required": ["to", "document_url"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["whatsapp", "document", "файл", "документ", "счет", "отправить"],
            ),
            ActionDef(
                id="whatsapp_get_business_profile",
                provider_id="whatsapp",
                name="Получить профиль WhatsApp Business",
                description="Получить информацию о подключенном бизнес-аккаунте WhatsApp (название, описание, email, веб-сайт).",
                parameters={
                    "type": "object",
                    "properties": {},
                },
                risk_level=RiskLevel.READ,
                tags=["whatsapp", "profile", "бизнес", "профиль", "инфо"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return OAuthClientConfig(
            provider_id="whatsapp",
            authorize_url="",
            token_url="",
        )

    def _resolve_connection_params(
        self,
        credentials: dict[str, Any],
        settings: dict[str, Any] | None = None,
        account: ConnectedAccount | None = None,
    ) -> tuple[str, str]:
        """Resolves (access_token, phone_number_id)."""
        raw_data = credentials.get("raw_data") if isinstance(credentials.get("raw_data"), dict) else {}
        meta = account.metadata if (account and isinstance(account.metadata, dict)) else {}

        token = str(
            credentials.get("access_token")
            or credentials.get("api_key")
            or (settings.get("whatsapp_access_token") if settings else None)
            or os.getenv("WHATSAPP_ACCESS_TOKEN", "")
        ).strip()

        phone_id = str(
            credentials.get("phone_number_id")
            or raw_data.get("phone_number_id")
            or meta.get("phone_number_id")
            or (settings.get("whatsapp_phone_number_id") if settings else None)
            or os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
        ).strip()

        return token, phone_id

    def prepare_text_recipient(
        self, args: dict[str, Any], account: ConnectedAccount, credentials: dict[str, Any],
    ) -> dict[str, Any]:
        config = os.getenv("JARVIS_WHATSAPP_META_TEST_RECIPIENT", "")
        if not config:
            return args
        _, phone_id = self._resolve_connection_params(credentials, account=account)
        return apply_meta_test_recipient_alias(args, account_id=account.id, phone_id=phone_id, config=config)

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        token, phone_id = self._resolve_connection_params(credentials, account=account)
        if not token:
            return False, "WhatsApp Access Token не указан", {}

        target_endpoint = f"{WHATSAPP_API_BASE}/{phone_id}" if phone_id else f"{WHATSAPP_API_BASE}/me"

        async with httpx.AsyncClient(transport=self._http_transport, timeout=10.0) as client:
            resp = await client.get(
                target_endpoint,
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                verified_name = data.get("verified_name") or data.get("name") or phone_id or "Business Account"
                return True, f"WhatsApp Business подключен ({verified_name})", {
                    "phone_number_id": phone_id,
                    "verified_name": verified_name,
                }
            return False, f"Ошибка WhatsApp Cloud API ({resp.status_code}): {resp.text[:150]}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        token, phone_id = self._resolve_connection_params(credentials, account=account)
        if not token:
            raise ValueError("WhatsApp Access Token не настроен")
        if not phone_id:
            raise ValueError("WhatsApp Phone Number ID не настроен")

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(transport=self._http_transport, timeout=15.0) as client:
            if action_id == "whatsapp_send_message":
                to_num = str(args["to"]).strip().replace("+", "")
                text = str(args["text"]).strip()
                payload = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_num,
                    "type": "text",
                    "text": {
                        "preview_url": bool(args.get("preview_url", False)),
                        "body": text,
                    },
                }

                resp = await client.post(f"{WHATSAPP_API_BASE}/{phone_id}/messages", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    messages = data.get("messages", [])
                    msg_id = messages[0].get("id") if messages else "sent"
                    return {
                        "ok": True,
                        "message_id": msg_id,
                        "to": to_num,
                        "status": "отправлено",
                    }
                raise _message_error(resp)

            if action_id == "whatsapp_send_template":
                to_num = str(args["to"]).strip().replace("+", "")
                template_name = str(args["template_name"]).strip()
                lang = str(args.get("language_code", "ru")).strip()

                payload = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_num,
                    "type": "template",
                    "template": {
                        "name": template_name,
                        "language": {"code": lang},
                    },
                }

                resp = await client.post(f"{WHATSAPP_API_BASE}/{phone_id}/messages", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    messages = data.get("messages", [])
                    msg_id = messages[0].get("id") if messages else "sent"
                    return {
                        "ok": True,
                        "message_id": msg_id,
                        "to": to_num,
                        "template": template_name,
                    }
                raise _message_error(resp)

            if action_id == "whatsapp_send_document":
                to_num = str(args["to"]).strip().replace("+", "")
                doc_url = str(args["document_url"]).strip()
                caption = str(args.get("caption") or "").strip()
                filename = str(args.get("filename") or "document.pdf").strip()

                payload = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": to_num,
                    "type": "document",
                    "document": {
                        "link": doc_url,
                        "caption": caption,
                        "filename": filename,
                    },
                }

                resp = await client.post(f"{WHATSAPP_API_BASE}/{phone_id}/messages", headers=headers, json=payload)
                if resp.status_code in (200, 201):
                    data = resp.json()
                    messages = data.get("messages", [])
                    msg_id = messages[0].get("id") if messages else "sent"
                    return {
                        "ok": True,
                        "message_id": msg_id,
                        "to": to_num,
                        "filename": filename,
                    }
                raise _message_error(resp)

            if action_id == "whatsapp_get_business_profile":
                resp = await client.get(
                    f"{WHATSAPP_API_BASE}/{phone_id}/whatsapp_business_profile?fields=about,address,description,email,profile_picture_url,websites,vertical",
                    headers=headers,
                )
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    prof = data[0] if data else {}
                    return {
                        "phone_number_id": phone_id,
                        "description": prof.get("description", ""),
                        "email": prof.get("email", ""),
                        "websites": prof.get("websites", []),
                        "vertical": prof.get("vertical", ""),
                    }
                raise RuntimeError(f"WhatsApp API Error ({resp.status_code}): {resp.text[:200]}")

            raise NotImplementedError(f"Action {action_id} not implemented for WhatsApp provider")
