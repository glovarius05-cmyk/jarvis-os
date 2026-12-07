import asyncio
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def adapter():
    return runpy.run_path(str(ROOT / "deploy/connectors/music-assistant/mcp.py"))


def test_named_stations_replace_queue_without_touching_other_devices(adapter, monkeypatch):
    radio_uri = "radiobrowser://radio/960d9241-0601-11e8-ae97-52543be04c81"
    writes = []

    def api(command, **args):
        if command == "players/all":
            return [{"name": "Mac", "player_id": "m", "available": True},
                    {"name": "Android", "player_id": "a", "available": True}]
        if command == "music/radios/library_items":
            return [{"name": "KEXP", "uri": "library://radio/3"}]
        if command == "music/search":
            if args["search_query"] == "RMF FM":
                return {"radio": [{"name": "RMF FM", "uri": radio_uri}]}
            if args["search_query"] == "SomaFM":
                return {"radio": [
                    {"name": "SomaFM Groove Salad", "uri": radio_uri},
                    {"name": "SomaFM Drone Zone",
                     "uri": "radiobrowser://radio/0596bdc5-77fc-48ba-8653-e5e34bb86568"},
                ]}
            return {"radio": []}
        if command == "player_queues/play_media":
            writes.append(args)
            return None
        pytest.fail(f"Unexpected API command: {command}")

    dispatch = adapter["dispatch"]
    monkeypatch.setitem(dispatch.__globals__, "api", api)
    for name in ("KEXP", "RMF FM"):
        assert name in dispatch("radio_play", {"device": "mac", "station": name})["message"]
    assert writes == [
        {"queue_id": "m", "media": "library://radio/3", "option": "replace"},
        {"queue_id": "m", "media": radio_uri, "option": "replace"},
    ]
    for name in ("Station Not Found", "SomaFM", "http://localhost/test"):
        with pytest.raises(adapter["PlaybackError"]):
            dispatch("radio_play", {"device": "mac", "station": name})
    assert len(writes) == 2


@pytest.mark.parametrize(("text", "expected"), [
    ("Джарвис, включи радио KEXP на Маке!", ("play", "mac", "KEXP")),
    ("play radio ESKA ROCK on Mac", ("play", "mac", "ESKA ROCK")),
    ("Włącz radio RMF FM na Macu", ("play", "mac", "RMF FM")),
    ("поставь радио на паузу", ("pause", None, None)),
    ("включи радио KEXP", ("play", None, "KEXP")),
    ("включи музыку на маке", None),
])
def test_radio_voice_command(text, expected):
    voice = runpy.run_path(str(ROOT / "backend/app/voice/radio_commands.py"))
    assert voice["parse_radio_command"](text) == expected


def test_stt_and_live_pass_station_name():
    voice = runpy.run_path(str(ROOT / "backend/app/voice/radio_commands.py"))
    declaration = voice["gemini_radio_declarations"]()[0]
    assert set(declaration["parameters"]["required"]) == {"device", "station"}

    class Hub:
        async def call_tool(self, **kwargs):
            assert kwargs["name"] == declaration["name"]
            assert kwargs["args"] == {"device": "mac", "station": "KEXP"}
            return '{"message":"KEXP"}'

    parsed = voice["parse_radio_command"]("включи радио KEXP на Mac")
    result = asyncio.run(voice["run_radio_command"](
        Hub(), parsed, brain="default", session_id="test", run_mode="auto",
    ))
    assert result == "KEXP"
