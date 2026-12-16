"""First-party Google Calendar Integration Provider using official Google Calendar API v3."""

from __future__ import annotations

from datetime import UTC, datetime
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
from app.integrations.providers.google_base import build_google_oauth_config, parse_google_api_error

CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"

DEFAULT_CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]
_EVENTS = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_SCOPES = [*DEFAULT_CALENDAR_SCOPES, _EVENTS]
CALENDAR_PRESETS = {"read": DEFAULT_CALENDAR_SCOPES, "events": CALENDAR_SCOPES}
_EVENT_SCOPES = {_EVENTS, "https://www.googleapis.com/auth/calendar"}
_UNKNOWN_AVAILABILITY = "Занятость не подтверждена. Проверьте доступ к календарю и повторите проверку."


def _time_range(start: Any, end: Any) -> tuple[datetime, datetime]:
    if isinstance(start, str) and isinstance(end, str):
        try:
            lo, hi = datetime.fromisoformat(start), datetime.fromisoformat(end)
            if lo.tzinfo is not None and hi.tzinfo is not None and lo < hi:
                return lo, hi
        except ValueError:
            pass
    raise ValueError("Нужен корректный интервал с часовым поясом. Конец должен быть позже начала.")


def _checked_busy(data: Any, calendar_id: str, start: datetime, end: datetime) -> list[dict[str, str]]:
    # An HTTP 200 can still report per-calendar errors. Only an explicit empty list means free.
    if not isinstance(data, dict) or "error" in data or data.get("errors", []) != []:
        raise RuntimeError(_UNKNOWN_AVAILABILITY)
    groups = data.get("groups", {})
    if not isinstance(groups, dict) or any(
        not isinstance(group, dict) or "error" in group or group.get("errors", []) != []
        for group in groups.values()
    ):
        raise RuntimeError(_UNKNOWN_AVAILABILITY)
    calendars = data.get("calendars")
    item = calendars.get(calendar_id) if isinstance(calendars, dict) else None
    if not isinstance(item, dict) or "error" in item or item.get("errors", []) != []:
        raise RuntimeError(_UNKNOWN_AVAILABILITY)
    busy = item.get("busy")
    if not isinstance(busy, list):
        raise RuntimeError(_UNKNOWN_AVAILABILITY)
    try:
        if "timeMin" in data or "timeMax" in data:
            lower, upper = _time_range(data.get("timeMin"), data.get("timeMax"))
            if lower > start or upper < end:
                raise RuntimeError(_UNKNOWN_AVAILABILITY)
        for period in busy:
            if not isinstance(period, dict):
                raise RuntimeError(_UNKNOWN_AVAILABILITY)
            _time_range(period.get("start"), period.get("end"))
    except ValueError:
        raise RuntimeError(_UNKNOWN_AVAILABILITY) from None
    return [{"start": period["start"], "end": period["end"]} for period in busy]


class GoogleCalendarProvider(BaseProvider):
    """Native Google Calendar integration provider."""

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="google_calendar",
            name="Google Calendar",
            description="Просмотр расписания, проверка доступности времени, создание и редактирование встреч.",
            category="calendar",
            auth_type=AuthType.OAUTH2,
            supported_scopes=CALENDAR_SCOPES,
            default_scopes=DEFAULT_CALENDAR_SCOPES,
            icon="Calendar",
            docs_url="https://developers.google.com/calendar/api",
        )

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id="calendar_list_events",
                provider_id="google_calendar",
                name="Список событий календаря",
                description="Получить список предстоящих или запланированных событий за указанный период.",
                parameters={
                    "type": "object",
                    "properties": {
                        "calendar_id": {"type": "string", "description": "ID календаря (по умолчанию 'primary')", "default": "primary"},
                        "time_min": {"type": "string", "description": "Начало диапазона в формате ISO 8601 (например: 2026-11-30T00:00:00Z)"},
                        "time_max": {"type": "string", "description": "Конец диапазона в формате ISO 8601"},
                        "query": {"type": "string", "description": "Текстовый фильтр по названию или описанию встречи"},
                        "max_results": {"type": "integer", "description": "Максимальное число событий", "default": 20},
                    },
                },
                risk_level=RiskLevel.READ,
                tags=["calendar", "list", "read"],
            ),
            ActionDef(
                id="calendar_get_event",
                provider_id="google_calendar",
                name="Детали события календаря",
                description="Получить полную информацию о встрече по ее ID.",
                parameters={
                    "type": "object",
                    "properties": {
                        "event_id": {"type": "string", "description": "ID события календаря"},
                        "calendar_id": {"type": "string", "description": "ID календаря", "default": "primary"},
                    },
                    "required": ["event_id"],
                },
                risk_level=RiskLevel.READ,
                tags=["calendar", "read"],
            ),
            ActionDef(
                id="calendar_check_availability",
                provider_id="google_calendar",
                name="Проверка занятости времени (Free/Busy)",
                description="Проверить, свободно ли указанное время в календаре для назначения встречи.",
                parameters={
                    "type": "object",
                    "properties": {
                        "time_min": {"type": "string", "description": "Начало интервала проверки (ISO 8601)"},
                        "time_max": {"type": "string", "description": "Конец интервала проверки (ISO 8601)"},
                        "calendar_id": {"type": "string", "description": "Email или ID календаря", "default": "primary"},
                    },
                    "required": ["time_min", "time_max"],
                },
                risk_level=RiskLevel.READ,
                tags=["calendar", "freebusy", "read"],
            ),
            ActionDef(
                id="calendar_create_event",
                provider_id="google_calendar",
                name="Создать событие в календаре",
                description="Создать новую встречу или событие. Встречи с внешними участниками требуют подтверждения.",
                parameters={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string", "description": "Название / тема встречи"},
                        "start_time": {"type": "string", "description": "Время начала в формате ISO 8601 (например: 2026-11-30T14:00:00Z)"},
                        "end_time": {"type": "string", "description": "Время окончания в формате ISO 8601"},
                        "description": {"type": "string", "description": "Описание или повестка встречи"},
                        "location": {"type": "string", "description": "Место проведения или ссылка"},
                        "attendees": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Список email участников встречи",
                        },
                        "timezone": {"type": "string", "description": "Временная зона (например 'Europe/Moscow', 'UTC')", "default": "UTC"},
                        "calendar_id": {"type": "string", "default": "primary"},
                    },
                    "required": ["summary", "start_time"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["calendar", "create", "write"],
            ),
            ActionDef(
                id="calendar_update_event",
                provider_id="google_calendar",
                name="Обновить событие в календаре",
                description="Изменить время, тему или участников существующей встречи.",
                parameters={
                    "type": "object",
                    "properties": {
                        "event_id": {"type": "string", "description": "ID обновляемого события"},
                        "summary": {"type": "string", "description": "Новая тема"},
                        "start_time": {"type": "string", "description": "Новое время начала (ISO 8601)"},
                        "end_time": {"type": "string", "description": "Новое время окончания (ISO 8601)"},
                        "description": {"type": "string", "description": "Новое описание"},
                        "calendar_id": {"type": "string", "default": "primary"},
                    },
                    "required": ["event_id"],
                },
                risk_level=RiskLevel.WRITE,
                tags=["calendar", "update", "write"],
            ),
        ]

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        return build_google_oauth_config("google_calendar", settings)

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
                # 1. Fetch user email via userinfo
                email_addr = account.account_identifier
                try:
                    u_res = await client.get("https://www.googleapis.com/oauth2/v3/userinfo", headers=headers)
                    if u_res.status_code == 200:
                        email_addr = str(u_res.json().get("email") or email_addr)
                except Exception:
                    pass

                # 2. Check Calendar API access
                res = await client.get(f"{CALENDAR_API_BASE}/calendars/primary", headers=headers)
                if res.status_code == 200:
                    cal = res.json()
                    summary = cal.get("summary") or email_addr
                    time_zone = cal.get("timeZone", "UTC")
                    meta = {"email": email_addr, "calendar_summary": summary, "timezone": time_zone}
                    return True, f"Google Календарь подключен ({summary}, {time_zone})", meta

                err_msg = parse_google_api_error(res, "Google Calendar")
                return False, err_msg, {"email": email_addr}
        except Exception as exc:
            return False, f"Ошибка соединения с Google Календарем: {exc}", {}

    async def execute_action(
        self,
        action_id: str,
        args: dict[str, Any],
        account: ConnectedAccount,
        credentials: dict[str, Any],
    ) -> Any:
        access_token = credentials.get("access_token", "")
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        cal_id = str(args.get("calendar_id") or "primary").strip()

        if action_id in {"calendar_create_event", "calendar_update_event"} and _EVENT_SCOPES.isdisjoint(account.scopes):
            raise ValueError("Для изменения событий переподключите Google Calendar с доступом на запись.")

        async with httpx.AsyncClient(timeout=15.0, transport=self._http_transport) as client:
            if action_id == "calendar_list_events":
                params: dict[str, Any] = {
                    "maxResults": min(max(1, int(args.get("max_results") or 20)), 100),
                    "singleEvents": "true",
                    "orderBy": "startTime",
                }
                t_min = args.get("time_min") or datetime.now(UTC).isoformat()
                params["timeMin"] = t_min
                if args.get("time_max"):
                    params["timeMax"] = args["time_max"]
                if args.get("query"):
                    params["q"] = str(args["query"]).strip()

                res = await client.get(f"{CALENDAR_API_BASE}/calendars/{cal_id}/events", headers=headers, params=params)
                self._check_response(res, "calendar_list_events")
                data = res.json()
                items = data.get("items", [])
                events_summary = []
                for it in items:
                    start = it.get("start", {}).get("dateTime") or it.get("start", {}).get("date")
                    end = it.get("end", {}).get("dateTime") or it.get("end", {}).get("date")
                    events_summary.append({
                        "id": it.get("id"),
                        "summary": it.get("summary", "Без названия"),
                        "start": start,
                        "end": end,
                        "location": it.get("location", ""),
                        "status": it.get("status"),
                        "hangout_link": it.get("hangoutLink", ""),
                    })
                return {"total": len(events_summary), "events": events_summary}

            elif action_id == "calendar_get_event":
                event_id = str(args.get("event_id") or "").strip()
                if not event_id:
                    raise ValueError("'event_id' обязателен для получения события.")
                res = await client.get(f"{CALENDAR_API_BASE}/calendars/{cal_id}/events/{event_id}", headers=headers)
                self._check_response(res, "calendar_get_event")
                return res.json()

            elif action_id == "calendar_check_availability":
                t_min = str(args.get("time_min") or "").strip()
                t_max = str(args.get("time_max") or "").strip()
                if not cal_id:
                    raise ValueError("Укажите календарь для проверки занятости.")
                start, end = _time_range(t_min, t_max)

                body = {
                    "timeMin": t_min,
                    "timeMax": t_max,
                    "items": [{"id": cal_id}],
                }
                res = await client.post(
                    f"{CALENDAR_API_BASE}/freeBusy",
                    headers={"Content-Type": "application/json", **headers},
                    json=body,
                )
                if res.status_code != 200:
                    raise RuntimeError(f"{_UNKNOWN_AVAILABILITY} HTTP {res.status_code}.")
                try:
                    fb_data = res.json()
                except ValueError:
                    raise RuntimeError(_UNKNOWN_AVAILABILITY) from None
                busy_periods = _checked_busy(fb_data, cal_id, start, end)
                is_free = len(busy_periods) == 0
                return {
                    "available": is_free,
                    "busy_periods": busy_periods,
                    "interval": {"start": t_min, "end": t_max},
                    "message": "Время полностью свободно." if is_free else f"Найдено {len(busy_periods)} занятых интервалов.",
                }

            elif action_id == "calendar_create_event":
                summary = str(args.get("summary") or "").strip()
                start_time = str(args.get("start_time") or "").strip()
                end_time = str(args.get("end_time") or "").strip()
                tz = str(args.get("timezone") or "UTC").strip()

                if not end_time:
                    # Default: 1 hour duration
                    try:
                        dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                        from datetime import timedelta
                        end_time = (dt + timedelta(hours=1)).isoformat()
                    except Exception:
                        end_time = start_time

                payload: dict[str, Any] = {
                    "summary": summary,
                    "start": {"dateTime": start_time, "timeZone": tz},
                    "end": {"dateTime": end_time, "timeZone": tz},
                }
                if args.get("description"):
                    payload["description"] = str(args["description"]).strip()
                if args.get("location"):
                    payload["location"] = str(args["location"]).strip()
                if args.get("attendees"):
                    raw_att = args["attendees"]
                    att_list = raw_att if isinstance(raw_att, list) else [str(raw_att)]
                    payload["attendees"] = [{"email": e.strip()} for e in att_list if e and "@" in e]

                res = await client.post(
                    f"{CALENDAR_API_BASE}/calendars/{cal_id}/events",
                    headers={"Content-Type": "application/json", **headers},
                    json=payload,
                )
                self._check_response(res, "calendar_create_event")
                created = res.json()
                return {
                    "success": True,
                    "event_id": created.get("id"),
                    "summary": created.get("summary"),
                    "html_link": created.get("htmlLink"),
                    "start": created.get("start"),
                    "end": created.get("end"),
                }

            elif action_id == "calendar_update_event":
                event_id = str(args.get("event_id") or "").strip()
                if not event_id:
                    raise ValueError("'event_id' обязателен для обновления события.")

                # Fetch current event first to perform patch
                get_res = await client.get(f"{CALENDAR_API_BASE}/calendars/{cal_id}/events/{event_id}", headers=headers)
                self._check_response(get_res, "calendar_update_event:fetch")
                current = get_res.json()

                if args.get("summary"):
                    current["summary"] = str(args["summary"]).strip()
                if args.get("description"):
                    current["description"] = str(args["description"]).strip()
                if args.get("start_time"):
                    current["start"] = {"dateTime": str(args["start_time"]).strip()}
                if args.get("end_time"):
                    current["end"] = {"dateTime": str(args["end_time"]).strip()}

                patch_res = await client.put(
                    f"{CALENDAR_API_BASE}/calendars/{cal_id}/events/{event_id}",
                    headers={"Content-Type": "application/json", **headers},
                    json=current,
                )
                self._check_response(patch_res, "calendar_update_event:put")
                updated = patch_res.json()
                return {
                    "success": True,
                    "event_id": updated.get("id"),
                    "summary": updated.get("summary"),
                    "start": updated.get("start"),
                    "end": updated.get("end"),
                }

            else:
                raise ValueError(f"Неизвестное действие Google Calendar: '{action_id}'")

    def _check_response(self, resp: httpx.Response, action_label: str) -> None:
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Calendar API error in {action_label} (HTTP {resp.status_code}): {resp.text[:300]}"
            )
