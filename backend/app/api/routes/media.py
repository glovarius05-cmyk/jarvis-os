"""Owner-only media controls through the existing Integration Engine and MCP Hub."""
from __future__ import annotations

import json
import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_container
from app.api.routes.integrations import spotify_redirect_uri
from app.container import AppContainer
from app.voice.media_commands import explicit_spotify_search_link, parse_command, select_device, select_track

router = APIRouter(prefix="/api/media", tags=["media"])
Service = Literal["spotify", "music_assistant", "youtube_music", "apple_music"]
Operation = Literal["play", "pause", "next", "previous", "transfer", "volume"]
SERVICES = ("spotify", "music_assistant", "youtube_music", "apple_music")
DEVICE_SCOPE = "user-read-playback-state"


class PreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: Service | None = None
    device_id: str | None = Field(default=None, max_length=200)
    device_name: str | None = Field(default=None, max_length=200)


class Search(BaseModel):
    query: str = Field(max_length=120)
    media_type: Literal["track", "radio"] = "track"


class Control(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Operation
    device_id: str | None = Field(default=None, max_length=200)
    track: str | None = Field(default=None, max_length=300)
    volume_percent: int | None = Field(default=None, ge=0, le=100)
    media_type: Literal["track", "radio"] = "track"


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)
    language: Literal["ru", "en", "pl"] = "ru"


def _prefs(container):
    raw = container.settings.load().get("media_preferences")
    raw = raw if isinstance(raw, dict) else {}
    service = raw.get("service")
    return {"service": service if service in SERVICES else "spotify",
            **{key: raw.get(key)[:200] if isinstance(raw.get(key), str) else ""
               for key in ("device_id", "device_name")}}


def _spotify_accounts(container):
    return [account for account in container.integrations.storage.list_accounts(provider_id="spotify")
            if account.status.value in {"connected", "expired"}]


def _brain(container):
    return container.settings.load_public().get("active_brain", "Brain Default")


async def _spotify(container, action, arguments):
    accounts = _spotify_accounts(container)
    if len(accounts) != 1:
        raise HTTPException(409, detail="spotify_account_required" if not accounts else "spotify_account_ambiguous")
    if action in {"devices", "state", "transfer"} and DEVICE_SCOPE not in accounts[0].scopes:
        raise HTTPException(409, detail="spotify_reauth_required")
    try:
        result = await container.integrations.execute_action_structured(
            "spotify_" + action, arguments, account_id=accounts[0].id, brain=_brain(container),
            session_id="media-controls",
        )
    except (ValueError, RuntimeError):
        raise HTTPException(503, detail="spotify_unavailable") from None
    if not result.ok or not isinstance(result.result, dict):
        raise HTTPException(403 if result.status == "denied" else 503, detail="spotify_command_not_confirmed")
    return result.result


async def _ma(container, tool, args=None):
    raw = await container.hub.call_tool(
        name="mcp__music_assistant__" + tool, args=args or {}, brain=_brain(container),
        source="api", session_id="media-controls", run_mode="full", for_model=False,
    )
    try:
        result = json.loads(raw)
    except (TypeError, ValueError):
        raise HTTPException(503, detail="music_assistant_unavailable") from None
    if not isinstance(result, dict) or result.get("error") or result.get("ok") is False:
        raise HTTPException(503, detail="music_assistant_unavailable")
    return result


async def _ma_status(container):
    connection = next((c for c in container.hub.connections.list_connections()
                       if c.id == "music_assistant"), None)
    configured = bool(connection and connection.enabled)
    details = {}
    if configured:
        try:
            details = await _ma(container, "media_status")
        except HTTPException:
            pass
    status = {
        "music_assistant": {"configured": configured, "connected": details.get("connected") is True,
                            **({"ui_url": "http://127.0.0.1:8095/"} if configured else {})},
    }
    providers = details.get("providers")
    providers = providers if isinstance(providers, dict) else {}
    for service in ("youtube_music", "apple_music"):
        value = providers.get(service)
        value = value if isinstance(value, dict) else {}
        status[service] = {"configured": value.get("configured", value.get("connected")) is True,
                           "connected": status["music_assistant"]["connected"] and value.get("connected") is True,
                           **({"ui_url": "http://127.0.0.1:8095/"} if configured else {})}
    return status


def _spotify_status(container):
    provider = container.integrations.registry.get_provider("spotify")
    accounts = _spotify_accounts(container)
    account = accounts[0] if len(accounts) == 1 else None
    uri = spotify_redirect_uri()
    return {"configured": bool(uri and provider and provider.get_oauth_config(container.settings.load()).client_id),
            "connected": bool(account and account.status.value == "connected" and DEVICE_SCOPE in account.scopes),
            "reauth_required": bool(account and DEVICE_SCOPE not in account.scopes),
            "redirect_uri": uri, "account_id": account.id if account else None}


@router.get("/status")
async def status(container: AppContainer = Depends(get_container)):
    return {"spotify": _spotify_status(container), **await _ma_status(container)}


@router.post("/{service}/check")
async def check(service: Service, container: AppContainer = Depends(get_container)):
    if service != "spotify":
        return (await _ma_status(container))[service]
    info = _spotify_status(container)
    if info["account_id"] and not info["reauth_required"]:
        try:
            await _spotify(container, "devices", {})
            info["connected"] = True
        except HTTPException:
            info.update(connected=False, message="spotify_check_failed")
    return info


@router.get("/preferences")
def preferences(container: AppContainer = Depends(get_container)):
    return _prefs(container)


@router.patch("/preferences")
async def save_preferences(payload: PreferencesPatch, container: AppContainer = Depends(get_container)):
    current = _prefs(container)
    patch = payload.model_dump(exclude_none=True)
    service = patch.get("service", current["service"])
    device_id = patch.get("device_id", current["device_id"] if service == current["service"] else "")
    device_name = current["device_name"] if device_id == current["device_id"] and service == current["service"] else ""
    if device_id and (device_id != current["device_id"] or service != current["service"]):
        devices = (await _devices(container, service)).get("devices", [])
        device = next((d for d in devices if isinstance(d, dict) and d.get("id") == device_id
                       and d.get("is_restricted") is not True), None)
        if not device:
            raise HTTPException(409, detail="device_not_available")
        device_name = str(device.get("name") or "")[:200]
    result = {"service": service, "device_id": device_id, "device_name": device_name if device_id else ""}
    container.settings.update({"media_preferences": result})
    return result


async def _devices(container, service):
    return await (_spotify(container, "devices", {}) if service == "spotify" else _ma(container, "media_devices"))


@router.get("/{service}/devices")
async def devices(service: Service, container: AppContainer = Depends(get_container)):
    return await _devices(container, service)


async def _search(container, service, query, media_type="track"):
    query = query.strip()
    if (not query and media_type != "radio") or any(ord(c) < 32 for c in query):
        raise HTTPException(422, detail="invalid_query")
    if media_type == "radio":
        if service != "music_assistant":
            raise HTTPException(422, detail="unsupported_media_type")
        result = await _ma(container, "radio_list")
        return {"tracks": [{"id": n, "title": n, "artist": ""} for n in result.get("stations", [])
                           if isinstance(n, str) and query.casefold() in n.casefold()][:30]}
    if service == "spotify":
        return await _spotify(container, "search", {"query": query})
    return await _ma(container, "media_search", {"service": service, "query": query})


@router.post("/{service}/search")
async def search(service: Service, payload: Search, container: AppContainer = Depends(get_container)):
    return await _search(container, service, payload.query, payload.media_type)


async def _control(container, service, operation, device_id, track=None, volume=None, media_type="track"):
    prefs = _prefs(container)
    device_id = device_id or (prefs["device_id"] if prefs["service"] == service else "")
    if not device_id:
        raise HTTPException(409, detail="select_device")
    if track and operation != "play" or volume is not None and operation != "volume":
        raise HTTPException(422, detail="invalid_control")
    if service == "spotify":
        args = {"device_id": device_id}
        if track:
            args["track"] = "spotify:track:" + track if re.fullmatch(r"[a-zA-Z0-9]{22}", track) else track
        if operation == "volume":
            if volume is None:
                raise HTTPException(422, detail="volume_required")
            args["volume_percent"] = volume
        return await _spotify(container, operation, args)
    if operation == "play" and track:
        if service == "music_assistant" and media_type == "radio":
            found = (await _devices(container, service)).get("devices", [])
            exact = next((d for d in found if d.get("id") == device_id), None)
            platform = exact.get("platform") if exact else None
            if platform not in {"mac", "android"}:
                raise HTTPException(409, detail="radio_device_not_supported")
            matching = [d for d in found if d.get("platform") == platform]
            if len(matching) != 1:
                raise HTTPException(409, detail="radio_device_ambiguous")
            result = await _ma(container, "radio_play", {"station": track, "device": platform})
            return {"accepted": True, **result}
        return await _ma(container, "media_play", {"service": service, "track_id": track, "device_id": device_id})
    if operation in {"play", "pause", "next", "previous", "volume"}:
        args = {"device_id": device_id, "action": "resume" if operation == "play" else operation}
        if operation == "volume":
            if volume is None:
                raise HTTPException(422, detail="volume_required")
            args["volume_percent"] = volume
        return await _ma(container, "media_control", args)
    raise HTTPException(422, detail="unsupported_control")


@router.post("/{service}/control")
async def control(service: Service, payload: Control, container: AppContainer = Depends(get_container)):
    return await _control(container, service, payload.operation, payload.device_id, payload.track,
                          payload.volume_percent, payload.media_type)

_COPY = {
    "ru": ("Подключи сервис и проверь его в разделе «Медиа».", "Не удалось однозначно выбрать устройство. Открой плеер и выбери устройство в «Медиа».",
           "Не удалось выбрать трек однозначно. Уточни название и исполнителя.", "Команду принял плеер: {name}.", "Spotify подтвердил воспроизведение на {name}.",
           "Spotify принял команду, но пока не подтвердил воспроизведение на {name}.", "Поиск: {query}", "Переподключи Spotify в разделе «Медиа», чтобы разрешить поиск устройств."),
    "en": ("Connect and check the service in Media.", "No unambiguous device match. Open the player and select the device in Media.",
           "No unambiguous track match. Specify the title and artist.", "Player accepted the command: {name}.", "Spotify confirms playback on {name}.",
           "Spotify accepted the command but has not confirmed playback on {name}.", "Search: {query}", "Reconnect Spotify in Media to allow device discovery."),
    "pl": ("Połącz i sprawdź usługę w sekcji Media.", "Nie udało się jednoznacznie wybrać urządzenia. Otwórz odtwarzacz i wybierz urządzenie w sekcji Media.",
           "Nie udało się jednoznacznie wybrać utworu. Podaj tytuł i wykonawcę.", "Odtwarzacz przyjął polecenie: {name}.", "Spotify potwierdza odtwarzanie na {name}.",
           "Spotify przyjął polecenie, ale jeszcze nie potwierdził odtwarzania na {name}.", "Wyszukiwanie: {query}", "Połącz Spotify ponownie w sekcji Media, aby wykrywać urządzenia."),
}


@router.post("/command")
async def command(payload: Command, container: AppContainer = Depends(get_container)):
    link = explicit_spotify_search_link(payload.text, payload.language)
    if link:
        return {"handled": True, **link}
    prefs = _prefs(container)
    intent = parse_command(payload.text, prefs["service"])
    if intent is None:
        return {"handled": False}
    text = _COPY[payload.language]
    if intent.service == "spotify":
        # Spotify's developer policy prohibits voice controllers. Keep the owner-only
        # manual controls separate and open only the user's original search instead.
        messages = {
            "ru": "Открой поиск в Spotify или выбери устройство и нажми Play в разделе «Медиа».",
            "en": "Open Spotify search or choose a device and press Play in Media.",
            "pl": "Otwórz wyszukiwanie w Spotify albo wybierz urządzenie i naciśnij Play w sekcji Media.",
        }
        return {"handled": True, "message": messages[payload.language],
                **({"open_url": "https://open.spotify.com/search/" + quote(intent.query, safe="")} if intent.query else {})}
    try:
        tracks = (await _search(container, intent.service, intent.query)).get("tracks", []) if intent.query else []
        if intent.operation == "search":
            return {"handled": True, "message": text[6].format(query=intent.query), "tracks": tracks}
        track = select_track(tracks, intent.query) if intent.query else None
        if intent.query and track is None:
            return {"handled": True, "message": text[2], "tracks": tracks}
        found = (await _devices(container, intent.service)).get("devices", [])
        saved_id = prefs["device_id"] if intent.service == prefs["service"] else ""
        device = select_device(found, intent.target, saved_id)
        if not device:
            return {"handled": True, "message": text[1]}
        response = await _control(container, intent.service, intent.operation, device["id"],
                                  track["id"] if track else None, intent.volume)
        name = str(device.get("name") or device["id"])[:200]
        if response.get("accepted") is not True:
            return {"handled": True, "accepted": False, "message": text[0]}
        return {"handled": True, "accepted": True, "message": text[3].format(name=name)}
    except HTTPException as exc:
        return {"handled": True, "accepted": False,
                "message": text[7] if exc.detail == "spotify_reauth_required" else text[0]}
