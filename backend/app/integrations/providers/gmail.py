"""First-party Gmail Integration Provider using official Google Gmail REST API v1."""

from __future__ import annotations

import base64
from email.mime.text import MIMEText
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
from app.integrations.policy import sanitize_untrusted_content
from app.integrations.providers.base import BaseProvider
from app.integrations.providers.google_base import build_google_oauth_config, parse_google_api_error

GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"

DEFAULT_GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]
_SEND = "https://www.googleapis.com/auth/gmail.send"
_COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
# Google grants send with compose. Never request modify or full mailbox access on new connections.
GMAIL_SCOPES = [*DEFAULT_GMAIL_SCOPES, _SEND, _COMPOSE]
GMAIL_PRESETS = {
    "read": DEFAULT_GMAIL_SCOPES,
    "send": [*DEFAULT_GMAIL_SCOPES, _SEND],
    "compose": [*DEFAULT_GMAIL_SCOPES, _COMPOSE],
}
_DRAFT_SCOPES = {_COMPOSE, "https://www.googleapis.com/auth/gmail.modify", "https://mail.google.com/"}
_SEND_SCOPES = _DRAFT_SCOPES | {_SEND}


def _mail_fields(args: dict[str, Any]) -> tuple[str, str, str]:
    # Use the exact approved strings; no remote draft lookup or hidden recipient fields.
    if any(not isinstance(args.get(key), str) or not args[key].strip() for key in ("to", "subject", "body")):
        raise ValueError("Укажите адресата, тему и текст письма.")
    if any(c in args[key] for key in ("to", "subject") for c in ("\r", "\n", "\x00")):
        raise ValueError("Получатель и тема должны быть в одну строку.")
    return args["to"], args["subject"], args["body"]


class GmailProvider(BaseProvider):
    """Native Gmail integration provider."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="gmail",
            name="Gmail",
            description="Поиск, чтение писем, создание черновиков и безопасная отправка через официальный Google API.",
            category="email",
            auth_type=AuthType.OAUTH2,
            supported_scopes=GMAIL_SCOPES,
            default_scopes=DEFAULT_GMAIL_SCOPES,
            icon="Mail",
            docs_url="https://developers.google.com/gmail/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="gmail_get_profile",
                provider_id="gmail",
                name="Профиль Gmail",
                description="Получить email адрес, количество писем и статус почтового ящика.",
                parameters={"type": "object", "properties": {}},
                risk_level=RiskLevel.READ,
                tags=["email", "profile", "read"],
            ),
            ActionDef(
                id="gmail_search_messages",
                provider_id="gmail",
                name="Поиск писем в Gmail",
                description="Поиск писем по запросу (from, to, subject, label, ключевые слова).",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос (например: 'from:boss is:unread', 'клиент договор')"},
                        "max_results": {"type": "integer", "description": "Максимальное количество писем (по умолчанию 10)", "default": 10},
                    },
                    "required": ["query"],
                },
                risk_level=RiskLevel.READ,
                tags=["email", "search", "read", "поиск", "найти", "письмо", "письма", "писем", "сообщения"],
            ),
            ActionDef(
                id="gmail_get_message",
                provider_id="gmail",
                name="Чтение письма Gmail",
                description="Получить тему, отправителя, дату и текст конкретного письма по его ID.",
                parameters={
                    "type": "object",
                    "properties": {
                        "message_id": {"type": "string", "description": "ID сообщения в Gmail"},
                    },
                    "required": ["message_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["email", "read"],
            ),
            ActionDef(
                id="gmail_list_threads",
                provider_id="gmail",
                name="Список цепочек писем (Threads)",
                description="Получить цепочки переписок по запросу.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Поисковый запрос"},
                        "max_results": {"type": "integer", "description": "Максимальное количество цепочек", "default": 5},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["email", "threads", "read"],
            ),
            ActionDef(
                id="gmail_create_draft",
                provider_id="gmail",
                name="Создать черновик письма",
                description="Создать черновик ответа или нового письма в Gmail без его отправки.",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Email получателя (или список через запятую)"},
                        "subject": {"type": "string", "description": "Тема письма"},
                        "body": {"type": "string", "description": "Текст сообщения"},
                        "thread_id": {"type": "string", "description": "ID цепочки для ответа (необязательно)"},
                    },
                    "required": ["to", "subject", "body"],
                },
                risk_level=RiskLevel.DRAFT,
                tags=["email", "draft", "write"],
            ),
            ActionDef(
                id="gmail_send_draft",
                provider_id="gmail",
                name="Отправить проверенное письмо",
                description="После подтверждения отправляет только показанные адрес, тему и текст. Не принимает ID черновика Gmail.",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string", "description": "Email получателя"},
                        "subject": {"type": "string", "description": "Тема письма"},
                        "body": {"type": "string", "description": "Текст письма"},
                    },
                    "required": ["to", "subject", "body"],
                },
                risk_level=RiskLevel.SENSITIVE,
                tags=["email", "send", "sensitive"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return build_google_oauth_config("gmail", settings)

    async def test_connection(
        self,
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> tuple[bool, str, dict[str, Any]]:
        access_token = credentials.get("access_token", "")
        if not access_token:
            return False, "Access token отсутствует.", {}

        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=10.0, transport=self._http_transport) as client:
                res = await client.get(f"{GMAIL_API_BASE}/profile", headers=headers)
                if res.status_code == 200:
                    prof = res.json()
                    email_addr = str(prof.get("emailAddress") or account.account_identifier)
                    meta = {
                        "email": email_addr,
                        "messages_total": prof.get("messagesTotal", 0),
                        "threads_total": prof.get("threadsTotal", 0),
                    }
                    return True, f"Gmail подключен успешно ({email_addr})", meta
                err_msg = parse_google_api_error(res, "Gmail")
                return False, err_msg, {}
        except Exception as exc:
            return False, f"Ошибка соединения с Gmail: {exc}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

        if action_id == "gmail_create_draft" and _DRAFT_SCOPES.isdisjoint(account.scopes):
            raise ValueError("Для создания черновиков переподключите Gmail с правом на черновики и отправку.")
        if action_id == "gmail_send_draft":
            if args.get("draft_id") not in (None, ""):
                raise ValueError(
                    "Черновик в Gmail мог измениться. Проверьте получателя, тему и текст "
                    "и подтвердите новое письмо без draft_id. Ничего не отправлено."
                )
            if _SEND_SCOPES.isdisjoint(account.scopes):
                raise ValueError("Для отправки переподключите Gmail с правом отправки.")

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            if action_id == "gmail_get_profile":
                res = await client.get(f"{GMAIL_API_BASE}/profile", headers=headers)
                self._check_response(res, "gmail_get_profile")
                return res.json()

            elif action_id == "gmail_search_messages":
                query = str(args.get("query") or "").strip()
                max_results = min(max(1, int(args.get("max_results") or 10)), 50)
                params = {"q": query, "maxResults": max_results}
                res = await client.get(f"{GMAIL_API_BASE}/messages", headers=headers, params=params)
                self._check_response(res, "gmail_search_messages")
                data = res.json()
                msg_ids = [m["id"] for m in data.get("messages", []) if "id" in m]
                if not msg_ids:
                    return {"total": 0, "messages": [], "message": f"По запросу '{query}' писем не найдено."}

                # Batch retrieve message snippet/headers for search results
                snippets = []
                for mid in msg_ids[:max_results]:
                    m_res = await client.get(
                        f"{GMAIL_API_BASE}/messages/{mid}",
                        headers=headers,
                        params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
                    )
                    if m_res.status_code == 200:
                        m_obj = m_res.json()
                        headers_map = {
                            h.get("name", "").lower(): h.get("value", "")
                            for h in m_obj.get("payload", {}).get("headers", [])
                        }
                        snippets.append(
                            {
                                "id": mid,
                                "thread_id": m_obj.get("threadId"),
                                "snippet": sanitize_untrusted_content(m_obj.get("snippet", "")),
                                "from": headers_map.get("from", ""),
                                "subject": headers_map.get("subject", ""),
                                "date": headers_map.get("date", ""),
                            }
                        )
                return {"total": len(snippets), "messages": snippets}

            elif action_id == "gmail_get_message":
                mid = str(args.get("message_id") or "").strip()
                if not mid:
                    raise ValueError("'message_id' обязателен для чтения письма.")
                res = await client.get(f"{GMAIL_API_BASE}/messages/{mid}", headers=headers, params={"format": "full"})
                self._check_response(res, "gmail_get_message")
                raw_msg = res.json()

                headers_map = {
                    h.get("name", "").lower(): h.get("value", "")
                    for h in raw_msg.get("payload", {}).get("headers", [])
                }
                body_text = self._extract_body(raw_msg.get("payload", {}))
                return {
                    "id": mid,
                    "thread_id": raw_msg.get("threadId"),
                    "from": headers_map.get("from", ""),
                    "to": headers_map.get("to", ""),
                    "subject": headers_map.get("subject", ""),
                    "date": headers_map.get("date", ""),
                    "snippet": raw_msg.get("snippet", ""),
                    "body": sanitize_untrusted_content(body_text),
                }

            elif action_id == "gmail_list_threads":
                query = str(args.get("query") or "").strip()
                max_results = min(max(1, int(args.get("max_results") or 5)), 25)
                params = {"maxResults": max_results}
                if query:
                    params["q"] = query
                res = await client.get(f"{GMAIL_API_BASE}/threads", headers=headers, params=params)
                self._check_response(res, "gmail_list_threads")
                return res.json()

            elif action_id == "gmail_create_draft":
                to, subject, body = _mail_fields(args)
                thread_id = str(args.get("thread_id") or "").strip()

                msg = MIMEText(body, "plain", "utf-8")
                msg["To"] = to
                msg["Subject"] = subject
                raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

                draft_payload: dict[str, Any] = {"message": {"raw": raw_b64}}
                if thread_id:
                    draft_payload["message"]["threadId"] = thread_id

                res = await client.post(
                    f"{GMAIL_API_BASE}/drafts",
                    headers={"Content-Type": "application/json", **headers},
                    json=draft_payload,
                )
                self._check_response(res, "gmail_create_draft")
                draft_data = res.json()
                return {
                    "success": True,
                    "draft_id": draft_data.get("id"),
                    "message_id": draft_data.get("message", {}).get("id"),
                    "to": to,
                    "subject": subject,
                    "note": "Черновик успешно сохранен в Gmail. Отправка требует подтверждения.",
                }

            elif action_id == "gmail_send_draft":
                to, subject, body = _mail_fields(args)
                msg = MIMEText(body, "plain", "utf-8")
                msg["To"] = to
                msg["Subject"] = subject
                raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
                res = await client.post(
                    f"{GMAIL_API_BASE}/messages/send",
                    headers={"Content-Type": "application/json", **headers},
                    json={"raw": raw_b64},
                )

                self._check_response(res, "gmail_send_draft")
                sent_data = res.json()
                return {
                    "success": True,
                    "sent": True,
                    "id": sent_data.get("id"),
                    "thread_id": sent_data.get("threadId"),
                    "to": to,
                    "subject": subject,
                }

            else:
                raise ValueError(f"Неизвестное действие Gmail: '{action_id}'")

    def _check_response(self, resp: httpx.Response, action_label: str) -> None:
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Gmail API error in {action_label} (HTTP {resp.status_code}): {resp.text[:300]}"
            )

    def _extract_body(self, payload: dict[str, Any]) -> str:
        """Recursively extract plain text body from Gmail message MIME structure."""
        mime_type = payload.get("mimeType", "")
        body_data = payload.get("body", {}).get("data", "")
        if body_data:
            try:
                decoded = base64.urlsafe_b64decode(body_data.encode("ascii")).decode("utf-8", errors="replace")
                if "text/plain" in mime_type or not payload.get("parts"):
                    return decoded
            except Exception:
                pass

        parts = payload.get("parts", [])
        plain_parts = []
        for part in parts:
            p_mime = part.get("mimeType", "")
            if p_mime == "text/plain":
                p_data = part.get("body", {}).get("data", "")
                if p_data:
                    try:
                        plain_parts.append(
                            base64.urlsafe_b64decode(p_data.encode("ascii")).decode("utf-8", errors="replace")
                        )
                    except Exception:
                        pass
            elif "multipart" in p_mime:
                sub_body = self._extract_body(part)
                if sub_body:
                    plain_parts.append(sub_body)

        return "\n".join(plain_parts) if plain_parts else payload.get("snippet", "")
