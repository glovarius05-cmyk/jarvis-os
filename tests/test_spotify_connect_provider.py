import json

import httpx
import pytest

from app.integrations.models import ConnectedAccount, RiskLevel
from app.integrations.providers.spotify import READ_PLAYBACK, WRITE_PLAYBACK, SpotifyAPIError, SpotifyProvider


ACCOUNT = ConnectedAccount("spotify-test", "spotify", "test-account")
CREDENTIALS = {"access_token": "test-token"}
DEVICE = "test-mac-spotify-connect"
URI = "spotify:track:2Foc5Q5nqNiosCNqttzHof"


def provider_with(handler):
    def validate_request(request):
        assert request.url.host == "api.spotify.com"
        assert request.headers["authorization"] == "Bearer test-token"
        return handler(request)
    return SpotifyProvider(http_transport=httpx.MockTransport(validate_request))


def test_scopes_and_safety_contract():
    provider = SpotifyProvider()
    assert READ_PLAYBACK in provider.meta.default_scopes
    assert WRITE_PLAYBACK in provider.meta.default_scopes
    actions = {action.id: action for action in provider.list_actions()}
    for action in [actions["spotify_devices"], actions["spotify_state"]]:
        assert action.risk_level is RiskLevel.READ
        assert action.required_scopes == [READ_PLAYBACK]
    assert actions["spotify_search"].risk_level is RiskLevel.READ
    for name in ("play", "pause", "next", "previous", "transfer", "volume"):
        action = actions[f"spotify_{name}"]
        assert action.required_scopes == [WRITE_PLAYBACK]
        assert action.risk_level is RiskLevel.WRITE
    assert "device_id" in actions["spotify_transfer"].parameters["required"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action,method,path,args,params,body", [
    ("spotify_play", "PUT", "/v1/me/player/play", {"track": URI, "device_id": DEVICE},
     {"device_id": DEVICE}, {"uris": [URI]}),
    ("spotify_play", "PUT", "/v1/me/player/play", {}, {}, None),
    ("spotify_pause", "PUT", "/v1/me/player/pause", {"device_id": DEVICE}, {"device_id": DEVICE}, None),
    ("spotify_next", "POST", "/v1/me/player/next", {"device_id": DEVICE}, {"device_id": DEVICE}, None),
    ("spotify_previous", "POST", "/v1/me/player/previous", {"device_id": DEVICE}, {"device_id": DEVICE}, None),
    ("spotify_transfer", "PUT", "/v1/me/player", {"device_id": DEVICE}, {}, {"device_ids": [DEVICE], "play": False}),
    ("spotify_transfer", "PUT", "/v1/me/player", {"device_id": DEVICE, "play": True}, {}, {"device_ids": [DEVICE], "play": True}),
    ("spotify_volume", "PUT", "/v1/me/player/volume", {"device_id": DEVICE, "volume_percent": 35},
     {"device_id": DEVICE, "volume_percent": "35"}, None),
])
async def test_commands_use_documented_wire_format(action, method, path, args, params, body):
    def handler(request):
        assert (request.method, request.url.path) == (method, path)
        assert dict(request.url.params) == params
        assert (json.loads(request.content) if request.content else None) == body
        return httpx.Response(204)
    result = await provider_with(handler).execute_action(action, args, ACCOUNT, CREDENTIALS)
    assert result["accepted"] is True
    assert result.get("device_id") == args.get("device_id")


@pytest.mark.asyncio
@pytest.mark.parametrize("action,args", [
    ("spotify_transfer", {}),
    ("spotify_transfer", {"device_id": DEVICE, "play": "false"}),
    ("spotify_next", {"device_id": "bad\nvalue"}),
    ("spotify_volume", {"volume_percent": True}),
    ("spotify_volume", {"volume_percent": 101}),
    ("spotify_play", {"track": "https://example.com/track/2Foc5Q5nqNiosCNqttzHof"}),
    ("spotify_state", {"device_id": DEVICE}),
])
async def test_rejects_invalid_arguments_before_request(action, args):
    provider = provider_with(lambda _: pytest.fail("Invalid arguments reached Spotify"))
    with pytest.raises(ValueError):
        await provider.execute_action(action, args, ACCOUNT, CREDENTIALS)


@pytest.mark.asyncio
async def test_devices_expose_only_sanitized_fields_and_restrictions():
    def handler(request):
        assert request.method == "GET" and request.url.path == "/v1/me/player/devices"
        return httpx.Response(200, json={"devices": [
            {"id": DEVICE, "name": "Office\nMac", "type": "Computer",
             "is_active": True, "is_restricted": False, "supports_volume": True,
             "volume_percent": 44, "unexpected": "ignored"},
            {"id": None, "name": "Restricted", "is_restricted": True},
            {"id": "no-name"},
        ]})
    result = await provider_with(handler).execute_action("spotify_devices", {}, ACCOUNT, CREDENTIALS)
    assert result["devices"] == [
        {"id": DEVICE, "name": "OfficeMac", "type": "Computer", "is_active": True,
         "is_restricted": False, "supports_volume": True, "volume_percent": 44},
        {"id": None, "name": "Restricted", "type": "", "is_active": False,
         "is_restricted": True, "supports_volume": False, "volume_percent": None},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 204])
async def test_state_can_verify_track_and_device_or_report_no_playback(status):
    def handler(request):
        assert request.method == "GET" and request.url.path == "/v1/me/player"
        if status == 204:
            return httpx.Response(204)
        return httpx.Response(200, json={"is_playing": True, "progress_ms": 250,
            "device": {"id": DEVICE, "name": "Mac"}, "item": {"uri": URI, "not_returned": "private"}})
    result = await provider_with(handler).execute_action("spotify_state", {}, ACCOUNT, CREDENTIALS)
    assert result["is_playing"] is (status == 200)
    assert result["track_uri"] == (URI if status == 200 else None)
    assert result["progress_ms"] == (250 if status == 200 else None)
    assert (result["device"]["id"] if result["device"] else None) == (DEVICE if status == 200 else None)


@pytest.mark.asyncio
async def test_oauth_search_uses_user_market_and_returns_safe_track_metadata():
    def handler(request):
        assert request.url.path == "/v1/search"
        assert dict(request.url.params) == {"q": "Get Lucky", "type": "track", "limit": "3"}
        return httpx.Response(200, json={"tracks": {"items": [
            {"id": URI.rsplit(":", 1)[-1], "name": "Get Lucky",
             "artists": [{"name": "Daft Punk"}], "external_urls": {"spotify": "https://evil.invalid"}},
            {"id": "bad id", "name": "Not a real track"},
        ]}})
    result = await provider_with(handler).execute_action("spotify_search", {"query": " Get Lucky "}, ACCOUNT, CREDENTIALS)
    assert result["tracks"] == [{"id": URI.rsplit(":", 1)[-1], "title": "Get Lucky", "artist": "Daft Punk"}]


@pytest.mark.asyncio
async def test_does_not_try_another_device_after_explicit_device_failure():
    calls = []
    def handler(request):
        calls.append(dict(request.url.params))
        return httpx.Response(404, json={"error": {"message": "upstream detail not exposed"}})
    with pytest.raises(SpotifyAPIError, match="spotify_device_unavailable") as error:
        await provider_with(handler).execute_action("spotify_play", {"device_id": DEVICE}, ACCOUNT, CREDENTIALS)
    assert error.value.status == 409
    assert calls == [{"device_id": DEVICE}]
