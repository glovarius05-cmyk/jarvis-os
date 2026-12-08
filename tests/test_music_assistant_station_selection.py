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
    for name in ("KEXP", "KXP", "кей экс пи", "RMF FM"):
        assert ("RMF FM" if name == "RMF FM" else "KEXP") in dispatch("radio_play", {"device": "mac", "station": name})["message"]
    assert writes == [
        {"queue_id": "m", "media": "library://radio/3", "option": "replace"},
        {"queue_id": "m", "media": "library://radio/3", "option": "replace"},
        {"queue_id": "m", "media": "library://radio/3", "option": "replace"},
        {"queue_id": "m", "media": radio_uri, "option": "replace"},
    ]
    for name in ("Station Not Found", "SomaFM", "http://localhost/test"):
        with pytest.raises(adapter["PlaybackError"]):
            dispatch("radio_play", {"device": "mac", "station": name})
    assert len(writes) == 4


@pytest.mark.parametrize(("text", "expected"), [
    ("Джарвис, включи радио KEXP на Маке!", ("play", "mac", "KEXP")),
    ("Включи мне, пожалуйста, радио KXP на моём Макбуке", ("play", "mac", "KXP")),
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
    declaration = next(d for d in voice["gemini_radio_declarations"]() if d["name"].endswith("__radio_play"))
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


def test_catalog_reads_library_without_player_or_queue(adapter, monkeypatch):
    def api(command, **args):
        assert command == "music/radios/library_items"
        return [
            {"name": "KEXP", "uri": "library://radio/3"},
            {"name": "ESKA ROCK", "uri": "library://radio/6"},
            {"name": "  KEXP ", "uri": "library://radio/7"},
            {"name": "Unavailable", "uri": "library://radio/8", "available": False},
            {"name": "Unsafe URL", "uri": "https://example.com/radio"},
        ]

    dispatch = adapter["dispatch"]
    monkeypatch.setitem(dispatch.__globals__, "api", api)
    assert dispatch("radio_list", {}) == {"stations": ["ESKA ROCK", "KEXP"], "total": 2}
    with pytest.raises(adapter["PlaybackError"]):
        dispatch("radio_list", {"device": "mac"})


@pytest.mark.parametrize("utterance", [
    '«Включи радио»', "Джарвис, включи радио на Mac!", "Покажи список радиостанций",
    "Play the radio", "Włącz radio na Macu",
])
def test_bare_radio_means_catalog(utterance):
    voice = runpy.run_path(str(ROOT / "backend/app/voice/radio_commands.py"))
    assert voice["parse_radio_command"](utterance) == ("list", None, None)


def test_browser_and_stt_return_catalog_without_using_llm_or_enabling_playback(tmp_path, project_root, monkeypatch):
    from fastapi.testclient import TestClient
    from app.container import AppContainer
    from app.main import create_app

    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    calls = []

    async def radio_list(**kwargs):
        calls.append(kwargs["name"])
        assert kwargs["name"] == "mcp__music_assistant__radio_list"
        assert kwargs["args"] == {}
        return '{"stations":["ESKA ROCK","KEXP"],"total":2}'

    monkeypatch.setattr(ctr.hub, "call_tool", radio_list)
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Radio"}).json()["id"]
        voice = client.post("/api/voice/turn", json={"session_id": sid, "transcript": "Включи радио", "language": "ru"})
        assert voice.status_code == 200
        assert "- ESKA ROCK\n- KEXP" in voice.json()["reply"]
        with client.websocket_connect("/ws/chat") as socket:
            assert socket.receive_json()["type"] == "hello"
            socket.send_json({"type": "send", "session_id": sid, "content": "Włącz radio", "language": "pl"})
            assert socket.receive_json()["type"] == "turn_start"
            final = socket.receive_json()
        assert final["type"] == "final"
        assert final["content"].startswith("Stacje w Music Assistant")
        assert "- ESKA ROCK\n- KEXP" in final["content"]
    assert calls == ["mcp__music_assistant__radio_list"] * 2


def test_mac_offline_says_how_to_reconnect_without_playing(adapter, monkeypatch):
    def api(command, **args):
        assert command == "players/all"
        return [{"name": "Mac", "player_id": "m", "available": False}]
    dispatch = adapter["dispatch"]
    monkeypatch.setitem(dispatch.__globals__, "api", api)
    with pytest.raises(adapter["PlaybackError"], match=r"127\.0\.0\.1:8095"):
        dispatch("radio_play", {"device": "mac", "station": "KXP"})


def test_named_radio_executes_through_chat_and_stt_without_llm(tmp_path, project_root, monkeypatch):
    from fastapi.testclient import TestClient
    from app.container import AppContainer
    from app.main import create_app

    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state", brains_dir=tmp_path / "brains")
    calls = []

    async def radio_play(**kwargs):
        calls.append(kwargs["source"])
        assert kwargs["name"] == "mcp__music_assistant__radio_play"
        assert kwargs["args"] == {"station": "KXP", "device": "mac"}
        return '{"message":"Music Assistant принял команду KEXP на Mac."}'

    monkeypatch.setattr(ctr.hub, "call_tool", radio_play)
    utterance = "Включи мне, пожалуйста, радио KXP на моём Макбуке"
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Radio"}).json()["id"]
        voice = client.post("/api/voice/turn", json={"session_id": sid, "transcript": utterance, "language": "ru"})
        assert voice.status_code == 200
        assert "принял команду KEXP" in voice.json()["reply"]
        with client.websocket_connect("/ws/chat") as socket:
            assert socket.receive_json()["type"] == "hello"
            socket.send_json({"type": "send", "session_id": sid, "content": utterance, "language": "ru"})
            assert socket.receive_json()["type"] == "turn_start"
            final = socket.receive_json()
        assert final["type"] == "final"
        assert "принял команду KEXP" in final["content"]
    assert calls == ["voice", "chat"]
