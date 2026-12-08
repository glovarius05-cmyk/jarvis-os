from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.api.routes import media
from app.api.routes.integrations import spotify_redirect_uri
from app.voice.media_commands import parse_command, select_device, select_track


@pytest.mark.parametrize(("phrase","service","target"), [
    ("Джарвис, включи Get Lucky через Spotify на Mac", "spotify", "mac"),
    ("Play Get Lucky through Apple Music on Android", "apple_music", "android"),
    ("Odtwórz Get Lucky w YouTube Music na Macu", "youtube_music", "mac"),
])
def test_voice_parses_explicit_multilingual_intent(phrase, service, target):
    result = parse_command(phrase, "music_assistant")
    assert (result.service, result.target, result.query) == (service, target, "Get Lucky")


def test_do_not_hijack_radio_other_tasks_or_compound_commands():
    for phrase in ("Включи радио KEXP на Mac", "Найди новости", "Не включай музыку",
                   "Play Get Lucky in Spotify and then send a message"):
        assert parse_command(phrase, "spotify") is None


def test_never_guess_platform_or_track():
    windows = {"id": "1", "name": "Windows", "is_active": True}
    mac = {"id": "2", "name": "Spotifast", "type": "Computer"}
    android = {"id": "3", "name": "Pixel", "type": "Smartphone"}
    assert select_device([windows, mac, android], "mac", "1") == mac
    assert select_device([windows, android], "android", "1") is None
    assert select_device([mac, {**mac, "id": "4"}], "mac", "2") is None
    assert select_track([{"id": "1", "title": "Lucky", "artist": "Daft Punk"}], "Get Lucky") is None


@pytest.mark.asyncio
async def test_spotify_voice_returns_user_search_url_without_platform_execution():
    container = SimpleNamespace(
        settings=Mock(load=Mock(return_value={})),
        integrations=Mock(execute_action_structured=AsyncMock()),
    )
    result = await media.command(media.Command(text="Джарвис, включи Get Lucky через Spotify на Mac"), container)
    assert result["open_url"] == "https://open.spotify.com/search/Get%20Lucky"
    assert result["handled"] is True and "accepted" not in result
    container.integrations.execute_action_structured.assert_not_awaited()


@pytest.mark.asyncio
async def test_voice_ma_sends_only_the_exact_player_and_provider_track(monkeypatch):
    adapter = AsyncMock(side_effect=[
        {"tracks": [{"id": "track-id", "title": "Get Lucky", "artist": "Daft Punk"}]},
        {"devices": [{"id": "p1", "name": "Mac Living Room", "platform": "mac"}]},
        {"accepted": True},
    ])
    monkeypatch.setattr(media, "_ma", adapter)
    container = SimpleNamespace(settings=Mock(load=Mock(return_value={})))
    result = await media.command(media.Command(text="Play Get Lucky via Apple Music on Mac", language="en"), container)
    assert result["accepted"] is True
    assert adapter.await_args.args[1:] == ("media_play", {"service": "apple_music", "track_id": "track-id", "device_id": "p1"})


@pytest.mark.asyncio
async def test_preferences_reset_device_when_switching_provider_and_reject_invented_device(monkeypatch):
    settings = Mock(load=Mock(return_value={"media_preferences": {"service": "spotify", "device_id": "a", "device_name": "Mac"}}))
    container = SimpleNamespace(settings=settings)
    assert await media.save_preferences(media.PreferencesPatch(service="apple_music"), container) == {
        "service": "apple_music", "device_id": "", "device_name": "",
    }
    monkeypatch.setattr(media, "_devices", AsyncMock(return_value={"devices": []}))
    with pytest.raises(HTTPException) as err:
        await media.save_preferences(media.PreferencesPatch(device_id="invented"), container)
    assert err.value.status_code == 409


def test_redirect_does_not_echo_untrusted_host(monkeypatch):
    monkeypatch.setenv("JARVIS_SPOTIFY_REDIRECT_URI", "https://app.example/api/integrations/oauth/callback/spotify")
    assert spotify_redirect_uri() == "https://app.example/api/integrations/oauth/callback/spotify"
    for invalid in ("http://app.example/api/integrations/oauth/callback/spotify",
                    "https://app.example/api/integrations/oauth/callback/spotify?code=secret",
                    "https://[invalid", "http://localhost:7777/api/integrations/oauth/callback/spotify"):
        monkeypatch.setenv("JARVIS_SPOTIFY_REDIRECT_URI", invalid)
        assert spotify_redirect_uri() == ""
