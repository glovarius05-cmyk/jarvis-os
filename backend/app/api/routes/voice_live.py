"""Gemini Multimodal Live API WebSocket bridge for full-duplex real-time voice Q&A."""

from __future__ import annotations

from app.voice.language import reply_instruction

import asyncio
import base64
import binascii
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
import websockets

from app.api.deps import get_container
from app.container import AppContainer
from app.voice.media_commands import SPOTIFY_LINK_TOOL, explicit_spotify_search_link, spotify_search_link
from app.voice.radio_commands import RADIO_LIST_TOOL, gemini_radio_declarations, read_radio_catalog
from app.hub.permissions import ExecutionContext
from app.security.auth import extract_request_session_token
from app.security.middleware import is_websocket_origin_allowed
from app.security.redaction import redact_payload, redact_text

logger = logging.getLogger("jarvis.voice_live")

router = APIRouter(tags=["voice_live"])

DEFAULT_GEMINI_LIVE_MODEL = "models/gemini-2.5-flash-native-audio-preview-12-2025"
GEMINI_LIVE_WS_BASE = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)


# The legacy Expo APK starts a new WAV player after 64 WebSocket audio messages.
# Keep typical answers in one message, without changing low-latency web playback.
_LEGACY_PCM_LIMIT = 3 * 1024 * 1024


class _LegacyMobileAudio:
    def __init__(self) -> None:
        self.pcm = bytearray()
        self.rate = 24000
        self.streaming = False

    def _take(self) -> dict[str, Any] | None:
        if not self.pcm:
            return None
        packet = {"type": "audio", "data": base64.b64encode(self.pcm).decode("ascii"), "rate": self.rate}
        self.pcm.clear()
        return packet

    def reset(self) -> None:
        self.pcm.clear()
        self.streaming = False

    def finish(self) -> dict[str, Any] | None:
        packet = self._take()
        self.reset()
        return packet

    def add(self, frame: dict[str, Any]) -> list[dict[str, Any]]:
        if self.streaming:
            return [frame]
        try:
            data = base64.b64decode(frame["data"], validate=True)
        except (binascii.Error, TypeError, ValueError):
            return []
        if not data or len(data) % 2:
            return []
        rate = frame["rate"]
        if self.pcm and rate != self.rate:
            # The APK cannot mix sample rates inside one WAV. Gemini normally sends 24 kHz.
            return []
        if len(self.pcm) + len(data) > _LEGACY_PCM_LIMIT:
            prefix = self._take()
            self.streaming = True
            return [prefix, frame] if prefix is not None else [frame]
        self.rate = rate
        self.pcm.extend(data)
        return []


def _resolve_gemini_key(container: AppContainer) -> str:
    cfg = container.settings.load()
    return str(cfg.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()


_VOICE_STOP_PHRASES = (
    "закончим разговор",
    "заканчиваем разговор",
    "заверши разговор",
    "завершаем разговор",
    "завершить разговор",
    "прекратим разговор",
    "стоп разговор",
    "конец связи",
    "хватит на сегодня",
    "отбой джарвис",
    "пока джарвис",
    "stop conversation",
    "end conversation",
    "goodbye jarvis",
)


def _is_voice_stop_phrase(text: str) -> bool:
    norm = re.sub(r"[^\w\s]", " ", text.lower().replace("ё", "е"))
    norm = re.sub(r"\s+", " ", norm).strip()
    if not norm:
        return False
    return any(p in norm for p in _VOICE_STOP_PHRASES)


_FEMALE_LIVE_VOICES = {
    "aoede",
    "kore",
    "leda",
    "zephyr",
    "despina",
    "autonoe",
    "erinome",
    "callirrhoe",
}

_VOICE_ALIAS_TO_GEMINI: dict[str, str] = {
    "charon": "Charon",
    "orus": "Orus",
    "fenrir": "Fenrir",
    "puck": "Puck",
    "umbriel": "Umbriel",
    "aoede": "Aoede",
    "kore": "Kore",
    "leda": "Leda",
    "zephyr": "Zephyr",
    "despina": "Despina",
    "autonoe": "Autonoe",
    "erinome": "Erinome",
    "callirrhoe": "Callirrhoe",
    "ru-ru-dmitryneural": "Charon",
    "ru-ru-svetlananeural": "Aoede",
    "ru-ru-dariyaneural": "Despina",
    "browser-female": "Aoede",
    "browser-male": "Charon",
}


def _resolve_live_voice(requested_voice: str) -> str:
    key = (requested_voice or "").strip().lower()
    if key in _VOICE_ALIAS_TO_GEMINI:
        return _VOICE_ALIAS_TO_GEMINI[key]
    if "svetlana" in key or "dariya" in key or "female" in key:
        return "Aoede"
    return "Charon"


def _build_live_system_instruction(
    container: AppContainer,
    brain: str,
    voice_name: str = "Charon",
    with_tools: bool = True,
    language: str = "",
) -> str:
    now_utc = datetime.now(timezone.utc)
    now_msk = now_utc.astimezone(timezone(timedelta(hours=3)))
    is_female = voice_name.lower() in _FEMALE_LIVE_VOICES
    persona_line = (
        "Ты Jarvis - персональный голосовой ИИ-ассистент с женским голосом; говори о себе в женском роде («я нашла», «я готова», «рада помочь»)."
        if is_female
        else "Ты Jarvis - персональный голосовой ИИ-ассистент; говори о себе в мужском роде («я нашёл», «я готов», «рад помочь»)."
    )
    parts = [
        persona_line,
        f"Текущая дата и время: {now_msk.strftime('%Y-%m-%d %H:%M')} (MSK, UTC+3) / {now_utc.strftime('%Y-%m-%d %H:%M')} UTC.",
        "Отвечай естественно, кратко и по делу (1-3 предложения, если пользователь не просит подробностей).",
        reply_instruction(language) or "Говори на языке пользователя (обычно на русском).",
        "Для явной фразы «найди [песня или исполнитель] в Spotifast (Спотифасте)», включая расшифровки Spotifyfast и Spotify Fast, "
        "или «открой плеер на Mac и найди [группу, исполнителя или песню]», переходом занимается Jarvis на Mac. "
        "Вторая фраза означает нативный Spotifast, даже без названия приложения. Не вызывай для неё jarvis_spotify_search_link "
        "и не давай веб-ссылку. Если названия песни или группы нет, уточни, что искать. "
        "Ты не видишь ни разрешение браузера, ни запуск приложения: "
        "никогда не сообщай, что запуск удался, был заблокирован или что произошла ошибка, даже если пользователь сказал «подтверждаю». "
        "Не проси голосового подтверждения: если Comet показывает системное окно, в нём нужно нажать «Открыть Spotifast.app», "
        "а если окно не появилось, пользователь может нажать «Открыть в Spotifast» в Jarvis. "
        "Не подменяй Spotifast поиском в браузере и не обещай воспроизведение.",
    ]
    if with_tools:
        parts.extend(
            [
                "Если вопрос касается актуальных событий, новостей, курсов или информации в сети на сегодня - ОБЯЗАТЕЛЬНО вызови web_search / web_fetch / jarvis_browser_navigate / jarvis_browser_task.",
                "Для погоды используй jarvis_weather. Для задач Kanban используй jarvis_task (op='list' или op='add').",
                "Для работы с подключёнными сервисами пользователя (Zoom, Gmail, Google Calendar, Slack, Drive и др.) "
                "ОБЯЗАТЕЛЬНО используй прямые инструменты Jarvis Integration Engine: zoom_list_meetings, zoom_create_meeting, "
                "zoom_delete_meeting, gmail_search_messages, gmail_get_message, gmail_create_draft, integration_search_tools и integration_execute_tool. "
                "Для удаления встречи в Zoom сначала найди meeting_id через zoom_list_meetings, затем вызови zoom_delete_meeting(meeting_id='...').",
                "Чтобы создать отдельный файл Google Sheets по прямой просьбе пользователя, вызови integration_execute_tool "
                "с action_id='sheets_create_spreadsheet'. В arguments_json передай title и, если названы колонки, headers. "
                "Не заменяй создание браузером. Сообщай об успехе только когда инструмент вернул ID созданного файла. "
                "Если заголовки не подтверждены, скажи об этом; не повторяй создание автоматически. URL вслух не читай.",
                "Если пользователь просит записать заметку, идею или найти/прочитать заметки во Втором мозге (Obsidian Vault) - ОБЯЗАТЕЛЬНО вызови vault_create_note для новых заметок, vault_edit для существующих, либо vault_search, vault_read или vault_list для чтения.",
                "Если пользователь явно просит поиск в веб-Spotify (не в плеере на Mac или Spotifast), вызови jarvis_spotify_search_link "
                "с названием песни и исполнителем, если назван. Это даёт ссылку на поиск; не отказывай, "
                "не обещай найти точную запись в каталоге и не запускай воспроизведение. "
                "После вызова скажи, что ссылка на поиск на экране; не читай URL вслух.",
                "Для ясной явной команды включить радиостанцию на Mac или Android сразу вызови "
                "mcp__music_assistant__radio_play с названием и устройством, без повторного подтверждения. "
                "Не заменяй запуск показом каталога. Не говори «включаю», пока инструмент не подтвердит команду. "
                "Если плеер недоступен или поиск не нашёл станцию, сообщи результат инструмента. ",
                "КРИТИЧЕСКИ ВАЖНО: Никогда не говори, что проверил почту/календарь/сервис или записал заметку, если ты реально не вызвал инструмент и не получил результат от него!",
                "Если пользователь просит закончить или завершить голосовой разговор (например, 'закончим разговор', 'завершить', 'отбой', 'пока'), сразу вызови инструмент end_voice_conversation.",
            ]
        )
        try:
            if getattr(container, "integrations", None) is not None:
                direct_accs = [
                    a for a in container.integrations.list_accounts() if a.get("status") == "connected"
                ]
                if direct_accs:
                    direct_labels = [
                        f"{a.get('provider_id')} ({a.get('account_identifier') or a.get('account_name') or a.get('id')})"
                        for a in direct_accs
                    ]
                    parts.append(f"Подключённые прямые сервисы пользователя (Jarvis Integration Engine): {', '.join(direct_labels)}.")
        except Exception:  # noqa: BLE001
            pass
        try:
            cfg = container.settings.load()
            if cfg.get("composio_enabled", False) and os.getenv("JARVIS_DISABLE_COMPOSIO", "").strip() != "1":
                connected_apps = cfg.get("composio_connected_apps") or []
                account_emails = cfg.get("composio_account_emails") or {}
                has_composio_key = bool(str(cfg.get("composio_api_key") or "").strip())
                if connected_apps:
                    app_labels = [
                        f"{a} ({account_emails[a]})" if a in account_emails and account_emails[a] else str(a)
                        for a in connected_apps
                    ]
                    parts.append(f"Подключённые Composio-сервисы пользователя: {', '.join(app_labels)}.")
                elif has_composio_key:
                    parts.append("Composio API подключён; при вопросе про сервисы вызови composio_status для проверки аккаунтов.")
        except Exception:  # noqa: BLE001
            pass
    else:
        parts.append(
            "ВНИМАНИЕ: Инструменты (поиск, Composio-сервисы, браузер, запись заметок в Obsidian) в этом сеансе отключены. Честно предупреждай об этом и НИКОГДА не выдумывай, что проверил сервис или записал заметку."
        )
    try:
        core_mem = container.core_memory.render(brain)
        if core_mem and core_mem.strip():
            parts.append(f"\nКонтекст памяти пользователя:\n{core_mem[:2000]}")
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(parts)


_OFFICE_TOOL = "mcp__libreoffice__write_text_document"
_OFFICE_URL = re.compile(r"/api/brain/raw\?path=attachments%2Foffice-exports%2Fdocument-[0-9a-f]{32}\.(?:pdf|docx|odt)&brain=Brain\+Default&download=true")

def _office_download(result: str) -> str:
    try:
        url = json.loads(result).get("download_url", "")
    except (ValueError, TypeError, AttributeError):
        return ""
    return url if isinstance(url, str) and _OFFICE_URL.fullmatch(url) else ""


def _sheets_created_link(name: str, args: dict[str, Any], result: str) -> str:
    # Never turn model-provided URLs or unrelated tool output into a link.
    if name != "integration_execute_tool" or args.get("action_id") != "sheets_create_spreadsheet":
        return ""
    try:
        data = json.loads(result)
    except (ValueError, TypeError):
        return ""
    if not isinstance(data, dict) or data.get("status") not in (None, "success", "partial"):
        return ""
    file_id = data.get("spreadsheet_id")
    if not isinstance(file_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", file_id):
        return ""
    expected = f"https://docs.google.com/spreadsheets/d/{file_id}/edit"
    return expected if data.get("url") == expected else ""


def _build_live_tools(*, include_composio: bool = False, include_office: bool = False) -> list[dict[str, Any]]:
    decls: list[dict[str, Any]] = [
                {
                    "name": "web_search",
                    "description": "Search the public web for up-to-date information, news, weather, prices, and events.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Search query"},
                        },
                        "required": ["query"],
                    },
                },
                {
                    "name": "web_fetch",
                    "description": "Fetch a public webpage URL and return readable text.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "url": {"type": "STRING", "description": "Webpage URL to read"},
                        },
                        "required": ["url"],
                    },
                },
                {
                    "name": "jarvis_browser_navigate",
                    "description": "Open a specific webpage URL in the browser agent and extract its title and content.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "url": {"type": "STRING", "description": "Target webpage URL to visit"},
                        },
                        "required": ["url"],
                    },
                },
                {
                    "name": "jarvis_browser_task",
                    "description": "Autonomous browser agent for multi-step interactive web tasks.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "task": {"type": "STRING", "description": "Goal or instruction for the browser agent"},
                            "url": {"type": "STRING", "description": "Initial target website URL"},
                        },
                        "required": ["task"],
                    },
                },
                {
                    "name": "vault_list",
                    "description": "List files and directories inside the Second Brain (Obsidian Vault).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "path": {"type": "STRING", "description": "Relative directory path (empty string for root)"},
                        },
                        "required": ["path"],
                    },
                },
                {
                    "name": "vault_search",
                    "description": "Search text across notes in the Second Brain (Obsidian Vault).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Text to search for in notes"},
                        },
                        "required": ["query"],
                    },
                },
                {
                    "name": "vault_read",
                    "description": "Read content from a Markdown note in the Second Brain (Obsidian Vault).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "path": {"type": "STRING", "description": "Relative file path (e.g. wiki/notes/idea.md)"},
                        },
                        "required": ["path"],
                    },
                },
                {
                    "name": "vault_create_note",
                    "description": "Create a new personal Markdown note in wiki/notes without overwriting an existing note.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "title": {"type": "STRING", "description": "Note title, not a file path"},
                            "content": {"type": "STRING", "description": "Markdown content of the note"},
                        },
                        "required": ["title", "content"],
                    },
                },
                {
                    "name": "vault_edit",
                    "description": "Replace an exact text snippet inside an existing note in the Second Brain.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "path": {"type": "STRING", "description": "Relative file path"},
                            "old_text": {"type": "STRING", "description": "Exact existing snippet to replace"},
                            "new_text": {"type": "STRING", "description": "Replacement text"},
                        },
                        "required": ["path", "old_text", "new_text"],
                    },
                },
                {
                    "name": "zoom_list_meetings",
                    "description": "List upcoming or scheduled Zoom meetings via direct Jarvis Integration Engine.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "type": {"type": "STRING", "description": "'upcoming' or 'scheduled'"},
                            "page_size": {"type": "INTEGER", "description": "Max meetings to return"},
                        },
                    },
                },
                {
                    "name": "zoom_create_meeting",
                    "description": "Create a scheduled Zoom meeting via direct Jarvis Integration Engine.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "topic": {"type": "STRING", "description": "Meeting topic/title"},
                            "start_time": {"type": "STRING", "description": "ISO 8601 start time"},
                            "duration": {"type": "INTEGER", "description": "Duration in minutes"},
                            "timezone": {"type": "STRING", "description": "Timezone (e.g. Europe/Moscow or UTC)"},
                            "agenda": {"type": "STRING", "description": "Optional meeting agenda"},
                        },
                        "required": ["topic"],
                    },
                },
                {
                    "name": "zoom_delete_meeting",
                    "description": "Delete a scheduled Zoom meeting by meeting_id via direct Jarvis Integration Engine.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "meeting_id": {"type": "STRING", "description": "Zoom Meeting ID"},
                        },
                        "required": ["meeting_id"],
                    },
                },
                {
                    "name": "gmail_search_messages",
                    "description": "Search Gmail messages via direct Jarvis Integration Engine.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Gmail search query (e.g. 'in:inbox')"},
                            "max_results": {"type": "INTEGER", "description": "Max messages to return"},
                        },
                    },
                },
                {
                    "name": "gmail_get_message",
                    "description": "Read a specific Gmail message by message_id.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "message_id": {"type": "STRING", "description": "Gmail message ID"},
                        },
                        "required": ["message_id"],
                    },
                },
                {
                    "name": "gmail_create_draft",
                    "description": "Create a Gmail draft email.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "to": {"type": "STRING", "description": "Recipient email"},
                            "subject": {"type": "STRING", "description": "Email subject"},
                            "body": {"type": "STRING", "description": "Email body"},
                        },
                        "required": ["to", "subject", "body"],
                    },
                },
                {
                    "name": "integration_search_tools",
                    "description": "Discover available direct Jarvis Integration Engine actions (Calendar, Drive, Slack, Zoom, Gmail, etc.).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "query": {"type": "STRING", "description": "Task or service name"},
                            "category": {"type": "STRING", "description": "Optional category"},
                        },
                        "required": ["query"],
                    },
                },
                {
                    "name": "integration_execute_tool",
                    "description": "Execute any direct Jarvis Integration Engine action by action_id.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "action_id": {"type": "STRING", "description": "Exact action_id (e.g. 'calendar_list_events')"},
                            "arguments_json": {"type": "STRING", "description": "JSON-encoded arguments object string, e.g. '{}'"},
                            "account_id": {"type": "STRING", "description": "Optional connected account_id"},
                        },
                        "required": ["action_id"],
                    },
                },
                {
                    "name": "jarvis_weather",
                    "description": "Get live weather and forecast for any city via Open-Meteo.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "location": {"type": "STRING", "description": "City name (e.g. Moscow, Minsk, Warsaw)"},
                            "days": {"type": "INTEGER", "description": "Forecast days (1-7)"},
                        },
                        "required": ["location"],
                    },
                },
                {
                    "name": "jarvis_task",
                    "description": "Manage autonomous Kanban background tasks (list tasks or add a new background task).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "op": {"type": "STRING", "enum": ["list", "add"], "description": "Operation: list or add"},
                            "title": {"type": "STRING", "description": "Task title (for op=add)"},
                            "description": {"type": "STRING", "description": "Task instructions (for op=add)"},
                        },
                        "required": ["op"],
                    },
                },
                {
                    "name": "end_voice_conversation",
                    "description": "End the live voice conversation when the user asks to stop or finish talking.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "reason": {"type": "STRING", "description": "Short reason why conversation ended"},
                        },
                        "required": ["reason"],
                    },
                },
    ]
    if include_composio:
        decls.extend(
            [
                {
                    "name": "composio_status",
                    "description": "Check Composio API configuration and list all connected cloud accounts (Gmail, Calendar, GitHub, Notion, Drive, Slack, etc.).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "filter": {"type": "STRING", "description": "Optional app name filter or empty string"},
                        },
                    },
                },
                {
                    "name": "composio_gmail",
                    "description": "Interact with Gmail via Composio: profile, list/search/read emails, send an email, move emails to trash (delete), or restore from trash.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "action": {
                                "type": "STRING",
                                "enum": ["profile", "list", "search", "read", "send", "trash", "delete", "untrash"],
                                "description": "Action to perform in Gmail (use 'trash' or 'delete' to move email to Trash cleanly; set permanent=true only to bypass Trash)",
                            },
                            "query": {"type": "STRING", "description": "Search query (e.g. is:unread newer_than:1d)"},
                            "limit": {"type": "INTEGER", "description": "Max emails to retrieve"},
                            "message_id": {"type": "STRING", "description": "Email message ID for action=read/trash/delete/untrash"},
                            "message_ids": {
                                "type": "ARRAY",
                                "items": {"type": "STRING"},
                                "description": "List of Gmail message IDs to trash/delete/untrash together",
                            },
                            "thread_id": {"type": "STRING", "description": "Gmail thread ID to trash/delete/untrash"},
                            "permanent": {"type": "BOOLEAN", "description": "True only to permanently delete bypassing Trash (default false)"},
                            "to": {"type": "STRING", "description": "Recipient email for action=send"},
                            "subject": {"type": "STRING", "description": "Subject for action=send"},
                            "body": {"type": "STRING", "description": "Email body for action=send"},
                        },
                        "required": ["action"],
                    },
                },
                {
                    "name": "composio_calendar",
                    "description": "Interact with Google Calendar via Composio: list upcoming meetings or create a new event.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "action": {
                                "type": "STRING",
                                "enum": ["list", "create"],
                                "description": "Action: list events or create event",
                            },
                            "limit": {"type": "INTEGER", "description": "Max events to return"},
                            "time_min": {"type": "STRING", "description": "ISO start time filter"},
                            "summary": {"type": "STRING", "description": "Event title for action=create"},
                            "start_time": {"type": "STRING", "description": "ISO start time for action=create"},
                            "end_time": {"type": "STRING", "description": "ISO end time for action=create"},
                        },
                        "required": ["action"],
                    },
                },
                {
                    "name": "composio_github",
                    "description": "Interact with GitHub via Composio: profile, repos, issues, pulls, create_issue.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "action": {
                                "type": "STRING",
                                "enum": ["profile", "repos", "issues", "pulls", "create_issue"],
                                "description": "GitHub action",
                            },
                            "repo": {"type": "STRING", "description": "Repository in owner/repo format"},
                            "limit": {"type": "INTEGER", "description": "Max items"},
                            "title": {"type": "STRING", "description": "Issue title"},
                            "body": {"type": "STRING", "description": "Issue body"},
                        },
                        "required": ["action"],
                    },
                },
                {
                    "name": "composio_zoom",
                    "description": "Create, schedule, list, or delete Zoom meetings via Composio with auto-sync to Google Calendar and Obsidian.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "action": {
                                "type": "STRING",
                                "enum": ["create", "list", "get", "delete", "status", "connect"],
                                "description": "Action: create, list, get, delete, status, or connect",
                            },
                            "topic": {"type": "STRING", "description": "Meeting topic/title for create"},
                            "start_time": {"type": "STRING", "description": "Start time ISO or 'YYYY-MM-DD HH:MM' or 'now'"},
                            "duration": {"type": "INTEGER", "description": "Duration in minutes (default 45)"},
                            "agenda": {"type": "STRING", "description": "Meeting agenda/description"},
                            "meeting_id": {"type": "STRING", "description": "Meeting ID for get or delete"},
                        },
                        "required": ["action"],
                    },
                },
                {
                    "name": "composio_feed",
                    "description": "Fetch recent items/files/messages from ANY connected Composio app (googledrive, googledocs, googlesheets, googlephotos, notion, slack, zoom, stripe, airtable, cloudflare, whatsapp, huggingface, twitter, linkedin).",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "platform": {"type": "STRING", "description": "Platform slug (e.g. googledrive, notion, slack, stripe, zoom)"},
                            "limit": {"type": "INTEGER", "description": "Max items to return"},
                            "query": {"type": "STRING", "description": "Optional search/filter query"},
                        },
                        "required": ["platform"],
                    },
                },
                {
                    "name": "composio_search",
                    "description": "Discover available Composio actions/tool slugs for a connected app.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "app": {"type": "STRING", "description": "App slug (e.g. notion, slack, googledrive, stripe)"},
                            "query": {"type": "STRING", "description": "Keyword for searching actions"},
                        },
                        "required": ["app"],
                    },
                },
                {
                    "name": "composio_action",
                    "description": "Execute ANY Composio action on a connected app. Use composio_search first if exact action_name is unknown.",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {
                            "app": {"type": "STRING", "description": "App slug"},
                            "action_name": {"type": "STRING", "description": "Exact Composio action slug"},
                            "arguments_json": {"type": "STRING", "description": "Optional JSON-encoded arguments object string, e.g. '{}'"},
                        },
                        "required": ["action_name"],
                    },
                },
            ]
        )

    decls.extend(gemini_radio_declarations())
    decls.append({
        "name": SPOTIFY_LINK_TOOL,
        "description": "When the user asks to find music in Spotify, use this tool to show a clickable Spotify search link. Pass only the user's song title and artist if mentioned. This is a link creator, not an audio or catalog integration; never use it to claim playback.",
        "parameters": {"type": "OBJECT", "properties": {"query": {"type": "STRING"}}, "required": ["query"]},
    })
    if include_office:
        decls.append({
            "name": _OFFICE_TOOL,
            "description": (
                "Create a new LibreOffice Writer document ONLY when the current user explicitly asks to create a file, "
                "such as «создай PDF», «utwórz PDF» or 'create a PDF'. Pass the actual content requested by the user, "
                "not their command. Ask what to put in the file if unclear. Do not read, replace, or edit existing files. "
                "Only confirm success after the tool succeeds. The interface displays the download link; do not read URLs aloud."
            ),
            "parameters": {
                "type": "OBJECT",
                "properties": {"text": {"type": "STRING", "description": "Plain document text, at most 20,000 characters"},
                               "format": {"type": "STRING", "enum": ["pdf", "docx", "odt"]}},
                "required": ["text", "format"],
            },
        })
    return [{"functionDeclarations": decls}]


@router.get("/api/voice/live/status")
def voice_live_status(container: AppContainer = Depends(get_container)) -> dict[str, Any]:
    key = _resolve_gemini_key(container)
    return {
        "configured": bool(key),
        "provider": "gemini-live",
        "model": DEFAULT_GEMINI_LIVE_MODEL,
    }


@router.websocket("/ws/voice/live")
async def ws_voice_live(websocket: WebSocket) -> None:
    container: AppContainer = websocket.app.state.container

    if not is_websocket_origin_allowed(websocket):
        await websocket.close(code=4403, reason="WebSocket origin rejected")
        return

    if container.auth.login_required():
        token = extract_request_session_token(
            websocket.headers,
            websocket.cookies,
            websocket.query_params,
        )
        if not container.auth.validate_session(token):
            await websocket.close(code=4401, reason="Authentication required")
            return

    await websocket.accept()

    api_key = _resolve_gemini_key(container)
    if not api_key:
        await websocket.send_json({"type": "error", "message": "Gemini API key не настроен в Models."})
        await websocket.close(code=4400, reason="Gemini API key missing")
        return

    session_id = str(websocket.query_params.get("session_id") or "").strip()
    language = str(websocket.query_params.get("language") or "")
    saved_voice = str((container.settings.load().get("voice") or {}).get("tts_voice") or "")
    requested_voice = str(websocket.query_params.get("voice") or saved_voice or "Charon").strip()
    voice_name = _resolve_live_voice(requested_voice)
    model = str(websocket.query_params.get("model") or DEFAULT_GEMINI_LIVE_MODEL).strip()
    if not model.startswith("models/"):
        model = f"models/{model}"

    active_brain = container.settings.load_public().get("active_brain", "Brain Default")
    raw_cfg = container.settings.load()
    voice_cfg = raw_cfg.get("voice") if isinstance(raw_cfg.get("voice"), dict) else {}
    requested_mode = str(
        websocket.query_params.get("mode")
        or voice_cfg.get("run_mode")
        or raw_cfg.get("default_run_mode")
        or "auto"
    ).strip()
    voice_ctx = ExecutionContext.from_params(
        identity="owner",
        session_id=session_id or "voice-live",
        brain=active_brain,
        source="voice_live",
        run_mode=requested_mode,
    )
    ws_url = f"{GEMINI_LIVE_WS_BASE}?key={quote(api_key, safe='')}"

    # The APK can connect without a query token; its WebSocket uses Android's
    # OkHttp/Dalvik stack. This selects playback only, after normal authentication.
    native_android = bool(re.match(r"(?:okhttp|dalvik)/", websocket.headers.get("user-agent", "").strip(), re.I))
    legacy_mobile = (
        (native_android or bool(websocket.query_params.get("token")))
        and "mode" not in websocket.query_params
        and websocket.query_params.get("audio_delivery") != "stream"
    )
    mobile_audio = _LegacyMobileAudio() if legacy_mobile else None
    batched_replies = 0
    mobile_interruptions = 0
    if native_android:
        logger.info("Voice Live Android connected audio_delivery=%s", "turn" if legacy_mobile else "stream")

    async def _finish_mobile_audio() -> bool:
        nonlocal batched_replies
        if mobile_audio is None:
            return False
        had_streamed = mobile_audio.streaming
        packet = mobile_audio.finish()
        if packet is not None:
            await websocket.send_json(packet)
            batched_replies += 1
        return packet is not None or had_streamed

    user_buf: list[str] = []
    assistant_buf: list[str] = []

    def _flush_transcripts() -> None:
        u_text = "".join(user_buf).strip()
        a_text = "".join(assistant_buf).strip()
        user_buf.clear()
        assistant_buf.clear()
        if not session_id:
            return
        try:
            if u_text:
                container.sessions.add_message(session_id, "user", u_text, provider="gemini-live", model=model)
            if a_text:
                container.sessions.add_message(session_id, "assistant", a_text, provider="gemini-live", model=model)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to persist live voice transcript: %s", exc)

    try:
        setup_complete = False
        for with_tools in (True, False):
            if mobile_audio is not None:
                mobile_audio.reset()
            setup_complete = False
            tool_pending = False
            system_prompt = _build_live_system_instruction(
                container,
                active_brain,
                voice_name=voice_name,
                with_tools=with_tools,
                language=language,
            )
            async with websockets.connect(ws_url, max_size=8 * 1024 * 1024) as gemini_ws:
                setup_inner: dict[str, Any] = {
                    "model": model,
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                        "speechConfig": {
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {
                                    "voiceName": voice_name,
                                }
                            }
                        },
                    },
                    "systemInstruction": {
                        "parts": [{"text": system_prompt}],
                    },
                    "inputAudioTranscription": {},
                    "outputAudioTranscription": {},
                }
                if with_tools:
                    use_composio = (
                        bool(raw_cfg.get("composio_enabled", False))
                        and os.getenv("JARVIS_DISABLE_COMPOSIO", "").strip() != "1"
                    )
                    setup_inner["tools"] = _build_live_tools(include_composio=use_composio, include_office=not (native_android or legacy_mobile))
                await gemini_ws.send(json.dumps({"setup": setup_inner}))

                async def _browser_to_gemini() -> None:
                    while True:
                        raw = await websocket.receive_text()
                        msg = json.loads(raw)
                        mtype = msg.get("type")
                        if mtype == "audio":
                            if tool_pending:
                                continue
                            b64 = msg.get("data") or ""
                            if b64:
                                await gemini_ws.send(
                                    json.dumps(
                                        {
                                            "realtimeInput": {
                                                "mediaChunks": [
                                                    {
                                                        "mimeType": "audio/pcm;rate=16000",
                                                        "data": b64,
                                                    }
                                                ]
                                            }
                                        }
                                    )
                                )
                        elif mtype == "text":
                            text = str(msg.get("text") or "").strip()
                            if text:
                                await gemini_ws.send(
                                    json.dumps(
                                        {
                                            "clientContent": {
                                                "turns": [{"role": "user", "parts": [{"text": text}]}],
                                                "turnComplete": True,
                                            }
                                        }
                                    )
                                )
                        elif mtype == "ping":
                            await websocket.send_json({"type": "pong"})
                        elif mtype == "stop":
                            break

                async def _gemini_to_browser() -> None:
                    nonlocal setup_complete, tool_pending, mobile_interruptions
                    mobile_playback_started = False
                    spotify_turn_link = None
                    async for raw in gemini_ws:
                        data = json.loads(raw)
                        if "setupComplete" in data:
                            setup_complete = True
                            await websocket.send_json({"type": "ready", "tools_enabled": with_tools})
                            continue

                        tool_call = data.get("toolCall")
                        if isinstance(tool_call, dict):
                            tool_pending = True
                            try:
                                fcalls = tool_call.get("functionCalls") or []
                                responses: list[dict[str, Any]] = []
                                for fc in fcalls:
                                    if not isinstance(fc, dict):
                                        continue
                                    fc_id = str(fc.get("id") or "")
                                    fc_name = str(fc.get("name") or "")
                                    fc_args = dict(fc.get("args")) if isinstance(fc.get("args"), dict) else {}
                                    if fc_name in ("composio_action", "integration_execute_tool") and "arguments_json" in fc_args and "arguments" not in fc_args:
                                        raw_aj = str(fc_args.pop("arguments_json") or "").strip()
                                        if raw_aj:
                                            try:
                                                parsed_aj = json.loads(raw_aj)
                                                if isinstance(parsed_aj, dict):
                                                    fc_args["arguments"] = parsed_aj
                                            except Exception:  # noqa: BLE001
                                                fc_args["arguments"] = {}
                                    logger.info(
                                        "Gemini Live toolCall: %s args_keys=%s",
                                        fc_name,
                                        sorted(redact_payload(fc_args).keys()),
                                    )
                                    if fc_name == "end_voice_conversation":
                                        await _finish_mobile_audio()
                                        _flush_transcripts()
                                        await websocket.send_json({"type": "end_conversation", "reason": "tool_call"})
                                        return
                                    await websocket.send_json({"type": "tool", "name": fc_name, "status": "running"})
                                    spotify_link = None
                                    try:
                                        if fc_name == SPOTIFY_LINK_TOOL:
                                            spotify_link = spotify_search_link(fc_args.get("query"), language) if with_tools and set(fc_args) == {"query"} else None
                                            if spotify_link:
                                                spotify_turn_link = spotify_link
                                            result = spotify_link["message"] if spotify_link else "A valid song or artist name is required."
                                        elif fc_name == _OFFICE_TOOL and (native_android or legacy_mobile or not with_tools):
                                            raise ValueError("LibreOffice is not enabled for this voice session")
                                        else:
                                            result = await container.hub.call_tool(
                                                brain=active_brain, name=fc_name, args=fc_args, run_mode=voice_ctx.run_mode,
                                                session_id=voice_ctx.session_id, context=voice_ctx, source="voice_live",
                                            )
                                    except Exception as exc:  # noqa: BLE001
                                        result = f"Tool error: {exc}"
                                    # The client receives a fixed, clickable search link rather than raw tool output.
                                    if spotify_link:
                                        await websocket.send_json({"type": "spotify_search_link", **spotify_link})
                                    logger.info(
                                        "Gemini Live toolResult: %s len=%d",
                                        fc_name,
                                        len(redact_text(str(result))),
                                    )
                                    await websocket.send_json(
                                        {
                                            "type": "tool",
                                            "name": fc_name,
                                            "status": "done",
                                            "result": str(result)[:200],
                                            **({"download_url": _office_download(result)} if fc_name == _OFFICE_TOOL else {}),
                                            **({"radio_catalog": read_radio_catalog(result)} if fc_name == RADIO_LIST_TOOL else {}),
                                        }
                                    )
                                    sheets_url = _sheets_created_link(fc_name, fc_args, result) if with_tools else ""
                                    if sheets_url:
                                        # Existing consumers display assistant transcript links; no new client protocol.
                                        link_text = f"\n\n{sheets_url}\n\n"
                                        assistant_buf.append(link_text)
                                        await websocket.send_json({"type": "transcript", "role": "assistant", "text": link_text})
                                    responses.append(
                                        {
                                            "id": fc_id,
                                            "name": fc_name,
                                            "response": {"output": str(result)[:12000]},
                                        }
                                    )
                                if responses:
                                    await gemini_ws.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
                            finally:
                                tool_pending = False
                            continue

                        sc = data.get("serverContent")
                        if not isinstance(sc, dict):
                            continue

                        interrupted = bool(sc.get("interrupted"))
                        if interrupted:
                            spotify_turn_link = None
                            if mobile_audio is not None:
                                mobile_interruptions += 1
                                mobile_audio.reset()
                            _flush_transcripts()
                            await websocket.send_json({"type": "interrupted"})

                        in_tr = sc.get("inputTranscription")
                        if isinstance(in_tr, dict) and in_tr.get("text"):
                            txt = str(in_tr["text"])
                            user_buf.append(txt)
                            await websocket.send_json({"type": "transcript", "role": "user", "text": txt})
                            if _is_voice_stop_phrase("".join(user_buf)):
                                if mobile_audio is not None:
                                    mobile_audio.reset()
                                _flush_transcripts()
                                await websocket.send_json({"type": "end_conversation", "reason": "voice_stop"})
                                return

                        out_tr = sc.get("outputTranscription")
                        if isinstance(out_tr, dict) and out_tr.get("text"):
                            txt = str(out_tr["text"])
                            assistant_buf.append(txt)
                            await websocket.send_json({"type": "transcript", "role": "assistant", "text": txt})

                        mt = sc.get("modelTurn")
                        if isinstance(mt, dict) and not (interrupted and mobile_audio is not None):
                            for part in mt.get("parts") or []:
                                inline = part.get("inlineData") if isinstance(part, dict) else None
                                if isinstance(inline, dict) and inline.get("data"):
                                    mime = str(inline.get("mimeType") or "audio/pcm;rate=24000")
                                    rate = 24000
                                    if "rate=" in mime:
                                        try:
                                            rate = int(mime.split("rate=")[1].split(";")[0])
                                        except ValueError:
                                            rate = 24000
                                    frame = {"type": "audio", "data": inline["data"], "rate": rate}
                                    if mobile_audio is None:
                                        await websocket.send_json(frame)
                                    else:
                                        for packet in mobile_audio.add(frame):
                                            await websocket.send_json(packet)

                        if sc.get("turnComplete"):
                            parsed_link = explicit_spotify_search_link("".join(user_buf), language)
                            link = parsed_link or spotify_turn_link
                            if link:
                                if link != spotify_turn_link:
                                    await websocket.send_json({"type": "spotify_search_link", **link})
                                # Keep the verified link instead of a contradictory generated reply.
                                assistant_buf[:] = [f"{link['message']} [{link['label']}]({link['open_url']})"]
                            spotify_turn_link = None
                            has_tail = await _finish_mobile_audio()
                            _flush_transcripts()
                            if not mobile_playback_started or has_tail:
                                await websocket.send_json({"type": "turn_complete"})
                            mobile_playback_started = False
                        elif sc.get("generationComplete") and await _finish_mobile_audio():
                            # Native player starts at this existing marker. Gemini can delay
                            # turnComplete until the expected real-time playback duration.
                            await websocket.send_json({"type": "turn_complete"})
                            mobile_playback_started = True

                try:
                    t_in = asyncio.create_task(_browser_to_gemini())
                    t_out = asyncio.create_task(_gemini_to_browser())
                    done, pending = await asyncio.wait({t_in, t_out}, return_when=asyncio.FIRST_COMPLETED)
                    for p in pending:
                        p.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    for d in done:
                        exc = d.exception()
                        if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                            raise exc
                    break
                except Exception as inner_exc:
                    if with_tools and not setup_complete and ("1008" in str(inner_exc) or "policy" in str(inner_exc).lower()):
                        logger.warning("Gemini Live rejected tools with 1008 during setup, retrying without tools: %s", inner_exc)
                        continue
                    raise
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        safe_err = redact_text(str(exc), [api_key])
        logger.warning("Gemini Live WS error: %s", safe_err)
        try:
            await websocket.send_json({"type": "error", "message": f"Gemini Live error: {safe_err}"})
        except Exception:  # noqa: BLE001
            pass
    finally:
        _flush_transcripts()
        if native_android:
            logger.info(
                "Voice Live Android finished batched_replies=%d interruptions=%d",
                batched_replies, mobile_interruptions,
            )
