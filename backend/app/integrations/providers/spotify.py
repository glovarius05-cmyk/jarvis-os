"""Spotify Connect OAuth controls; catalogue results are UI-only."""
from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.integrations.models import ActionDef, AuthType, ConnectedAccount, ProviderMeta, RiskLevel
from app.integrations.oauth import OAuthClientConfig
from app.integrations.providers.base import BaseProvider

TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = ["user-read-private", "user-modify-playback-state"]
TRACK_ID = re.compile(r"[A-Za-z0-9]{22}")
COMMANDS = {
    "spotify_play": ("PUT", "play", "Возобновить Spotify или включить трек по явно указанной ссылке/URI."),
    "spotify_pause": ("PUT", "pause", "Поставить Spotify на паузу."),
    "spotify_next": ("POST", "next", "Переключить Spotify на следующий трек."),
    "spotify_previous": ("POST", "previous", "Переключить Spotify на предыдущий трек."),
}


class SpotifyAPIError(RuntimeError):
    def __init__(self, status: int, detail: str) -> None:
        self.status = status
        super().__init__(detail)


def _app_credentials(settings: dict[str, Any]) -> tuple[str, str]:
    config = settings.get("integrations", {}).get("spotify", {})
    def get(kind: str) -> str:
        return str(config.get(f"client_{kind}") or settings.get(f"spotify_client_{kind}") or
                   os.getenv(f"SPOTIFY_CLIENT_{kind.upper()}", "")).strip()
    return get("id"), get("secret")


def _track_uri(value: str) -> str:
    if value.startswith("spotify:track:"):
        candidate = value.removeprefix("spotify:track:")
    else:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.netloc != "open.spotify.com":
            raise ValueError("Нужна ссылка open.spotify.com/track или Spotify URI трека.")
        candidate = parsed.path.removeprefix("/track/") if parsed.path.startswith("/track/") else ""
    if not TRACK_ID.fullmatch(candidate):
        raise ValueError("Укажи ссылку на конкретный трек Spotify.")
    return "spotify:track:" + candidate


def _upstream_error(status: int) -> SpotifyAPIError:
    if status == 401:
        return SpotifyAPIError(503, "spotify_reconnect_required")
    if status == 403:
        return SpotifyAPIError(403, "spotify_premium_or_permission_required")
    if status == 404:
        return SpotifyAPIError(409, "spotify_no_active_device")
    if status == 429:
        return SpotifyAPIError(429, "spotify_rate_limited")
    return SpotifyAPIError(502, "spotify_unavailable")


class SpotifyProvider(BaseProvider):
    def __init__(self, *, http_transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(http_transport=http_transport)
        self._catalog_lock = asyncio.Lock()
        self._catalog_grant: tuple[tuple[str, str], str, float] | None = None

    @property
    def meta(self) -> ProviderMeta:
        return ProviderMeta(
            id="spotify", name="Spotify",
            description="Spotify Connect: пауза, продолжение и переключение треков на активном устройстве. Нужен Premium.",
            category="media", auth_type=AuthType.OAUTH2, icon="Music2",
            supported_scopes=SCOPES, default_scopes=SCOPES,
            docs_url="https://developer.spotify.com/documentation/web-api",
        )

    def get_oauth_config(self, settings: dict[str, Any]) -> OAuthClientConfig:
        client_id, _ = _app_credentials(settings)
        # The account authorization uses PKCE without a client secret. The
        # distinct server-side catalogue grant may use a secret, but never
        # sends it as part of PKCE signup or refresh.
        return OAuthClientConfig(provider_id="spotify", authorize_url="https://accounts.spotify.com/authorize",
                                 token_url=TOKEN_URL, client_id=client_id, use_pkce=True)

    def catalog_configured(self, settings: dict[str, Any]) -> bool:
        return all(_app_credentials(settings))

    def list_actions(self) -> list[ActionDef]:
        return [
            ActionDef(
                id=action_id, provider_id="spotify", name=label, risk_level=RiskLevel.WRITE,
                description=label + " Только по явной команде пользователя; требует Spotify Premium и активный плеер.",
                parameters={"type": "object", "additionalProperties": False, "properties":
                            ({"track": {"type": "string", "maxLength": 300,
                                        "description": "Явно указанная ссылка/URI Spotify; не угадывать."}}
                             if action_id == "spotify_play" else {})},
                tags=["spotify", "спотифай", "музыка", "odtwarzanie", "playback", operation],
            )
            for action_id, (_, operation, label) in COMMANDS.items()
        ]

    async def test_connection(self, account: ConnectedAccount, credentials: dict[str, Any]):
        token = credentials.get("access_token")
        if not token:
            return False, "Токен Spotify отсутствует.", {}
        try:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=8) as client:
                response = await client.get(API + "/me", headers={"Authorization": "Bearer " + token})
            if response.status_code != 200:
                return False, f"Spotify: HTTP {response.status_code}.", {}
            identity = response.json().get("id")
            if not isinstance(identity, str) or not 1 <= len(identity) <= 200:
                return False, "Не удалось подтвердить аккаунт Spotify.", {}
            # No catalogue or profile fields are sent to a model.
            return True, "Spotify подключён.", {"verified_name": identity}
        except (httpx.RequestError, ValueError, AttributeError):
            return False, "Не удалось проверить соединение со Spotify.", {}

    async def execute_action(self, action_id, args, account, credentials):
        if action_id not in COMMANDS or set(args) - ({"track"} if action_id == "spotify_play" else set()):
            raise ValueError("Неизвестная команда или параметры Spotify.")
        token = credentials.get("access_token")
        if not token:
            raise _upstream_error(401)
        method, operation, _ = COMMANDS[action_id]
        kwargs: dict[str, Any] = {}
        if "track" in args:
            track = args["track"]
            if not isinstance(track, str) or not 1 <= len(track) <= 300:
                raise ValueError("Нужна ссылка или URI трека Spotify.")
            kwargs["json"] = {"uris": [_track_uri(track.strip())]}
        try:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=8) as client:
                response = await client.request(method, API + "/me/player/" + operation,
                                                headers={"Authorization": "Bearer " + token}, **kwargs)
        except httpx.RequestError:
            raise SpotifyAPIError(502, "spotify_unavailable") from None
        if response.status_code != 204:
            raise _upstream_error(response.status_code)
        return {"accepted": True, "provider": "spotify", "operation": operation}

    async def search_catalog(self, settings: dict[str, Any], query: str) -> list[dict[str, str]]:
        # This is intentionally NOT an Integration Engine action / MCP tool.
        query = query.strip()
        if not 1 <= len(query) <= 120 or any(ord(c) < 32 for c in query):
            raise SpotifyAPIError(422, "invalid_query")
        market = os.getenv("SPOTIFY_MARKET", "US").strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", market):
            raise SpotifyAPIError(503, "not_configured")
        key = _app_credentials(settings)
        if not all(key):
            raise SpotifyAPIError(503, "not_configured")
        try:
            async with httpx.AsyncClient(transport=self._http_transport, timeout=8) as client:
                async with self._catalog_lock:
                    grant = self._catalog_grant
                    if not grant or grant[0] != key or grant[2] <= time.monotonic():
                        auth = await client.post(TOKEN_URL, data={"grant_type": "client_credentials"}, auth=key)
                        if auth.status_code != 200:
                            raise _upstream_error(auth.status_code)
                        data = auth.json()
                        token = data.get("access_token")
                        if not isinstance(token, str) or not token:
                            raise SpotifyAPIError(502, "spotify_unavailable")
                        grant = (key, token, time.monotonic() + max(0, min(int(data.get("expires_in", 0)), 3600) - 60))
                        self._catalog_grant = grant
                response = await client.get(API + "/search", params={"q": query, "type": "track", "limit": 3, "market": market},
                                            headers={"Authorization": "Bearer " + grant[1]})
                if response.status_code == 401 and self._catalog_grant is grant:
                    self._catalog_grant = None
                if response.status_code != 200:
                    raise _upstream_error(response.status_code)
                items = response.json().get("tracks", {}).get("items", [])
        except (httpx.RequestError, ValueError, TypeError, AttributeError):
            raise SpotifyAPIError(502, "spotify_unavailable") from None
        if not isinstance(items, list):
            raise SpotifyAPIError(502, "spotify_unavailable")
        tracks = []
        for item in items[:3]:
            if not isinstance(item, dict):
                continue
            ident, title = item.get("id"), item.get("name")
            if not isinstance(ident, str) or not TRACK_ID.fullmatch(ident) or not isinstance(title, str) or not title.strip():
                continue
            artists = item.get("artists") or []
            artist = ", ".join(a["name"] for a in artists[:6] if isinstance(a, dict) and isinstance(a.get("name"), str)) if isinstance(artists, list) else ""
            tracks.append({"id": ident, "title": title[:160], "artist": artist[:200]})
        return tracks
