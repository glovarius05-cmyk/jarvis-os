import json

import pytest
from fastapi.testclient import TestClient

from app.api.routes import voice_live
from app.container import AppContainer
from app.main import create_app
from app.voice.media_commands import explicit_spotify_search_link, spotify_search_link

PHRASE = "Найди песню Get Lucky в Spotify."
LINK = "https://open.spotify.com/search/Get%20Lucky"


@pytest.mark.parametrize("phrase", [
    PHRASE, "Найди get lucky Spotify.", "Найди get Lucky w Spotify.",
    "Найди э песню Get Lucky в Spotify.", "Джарвис, найди мне, пожалуйста, песню «Get Lucky» в Spotify.",
    "Найди песню Гет Лаки в Спотифай", "Find song Get Lucky on Spotify",
    "Znajdź piosenkę Get Lucky w Spotify", "Найди в Spotify: Get Lucky",
])
def test_explicit_spotify_search(phrase):
    assert explicit_spotify_search_link(phrase, "ru")["open_url"].casefold() == LINK.casefold()


@pytest.mark.parametrize("phrase", [
    "Включи песню Get Lucky в Spotify", "Найди песню Get Lucky в Spotify и включи радио",
    "Найди песню Get Lucky в Spotify; открой браузер", "Найди песню Get Lucky в Apple Music",
    "Что значит Spotify", "Найди песню Get Lucky",
])
def test_search_does_not_capture_other_commands(phrase):
    assert explicit_spotify_search_link(phrase) is None


def test_link_never_accepts_an_external_destination():
    result = spotify_search_link("https://example.com/x?x=y")
    assert result["open_url"] == "https://open.spotify.com/search/https%3A%2F%2Fexample.com%2Fx%3Fx%3Dy"
    for query in ("", "  ", None, "abc\nxyz", "x" * 121, ".."):
        assert spotify_search_link(query) is None


def _test_container(tmp_path):
    return AppContainer.build(state_dir=tmp_path / "state", brains_dir=tmp_path / "brains", force_login=False)


def test_search_works_without_oauth_in_chat_media_and_stt(tmp_path, monkeypatch):
    ctr = _test_container(tmp_path)

    async def forbidden(**kwargs):
        pytest.fail("Spotify search links must not call integration tools")

    monkeypatch.setattr(ctr.hub, "call_tool", forbidden)
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Spotify search"}).json()["id"]
        voice = client.post("/api/voice/turn", json={"transcript": PHRASE, "session_id": sid, "language": "ru"})
        assert voice.json()["open_url"] == LINK
        assert LINK not in voice.json()["spoken_text"]
        media = client.post("/api/media/command", json={"text": PHRASE, "language": "ru"})
        assert media.json()["open_url"] == LINK
        assert "playback" not in media.json()
        with client.websocket_connect("/ws/chat") as socket:
            assert socket.receive_json()["type"] == "hello"
            socket.send_json({"type": "send", "session_id": sid, "content": PHRASE, "language": "ru"})
            assert socket.receive_json()["type"] == "turn_start"
            final = socket.receive_json()
            assert final["type"] == "final"
            assert LINK in final["content"]


@pytest.mark.parametrize("with_tool", [True, False])
def test_live_tool_and_final_transcript_emit_one_clickable_link(tmp_path, monkeypatch, with_tool):
    ctr = _test_container(tmp_path)
    monkeypatch.setattr(voice_live, "_resolve_gemini_key", lambda container: "local_test_key")
    recorded = []
    events = [
        {"setupComplete": {}},
        {"serverContent": {"inputTranscription": {"text": "Найди песню Get "}}},
        {"serverContent": {"inputTranscription": {"text": "Lucky в Spotify."}}},
    ]
    if with_tool:
        events.append({"toolCall": {"functionCalls": [
            {"id": "test", "name": "jarvis_spotify_search_link", "args": {"query": "Get Lucky"}},
        ]}})
    events += [{"serverContent": {"turnComplete": True}}]

    class Upstream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def send(self, frame):
            recorded.append(json.loads(frame))

        async def __aiter__(self):
            for event in events:
                yield json.dumps(event)

    monkeypatch.setattr(voice_live.websockets, "connect", lambda *args, **kwargs: Upstream())
    with TestClient(create_app(ctr)) as client:
        sid = client.post("/api/sessions", json={"title": "Spotify Live"}).json()["id"]
        frames = []
        with client.websocket_connect(f"/ws/voice/live?session_id={sid}&language=ru") as socket:
            for _ in range(12):
                event = socket.receive_json()
                frames.append(event)
                if event["type"] == "turn_complete":
                    break
        links = [e for e in frames if e["type"] == "spotify_search_link"]
        assert len(links) == 1
        assert links[0]["open_url"] == LINK
        messages = client.get(f"/api/sessions/{sid}").json()["messages"]
        assert LINK in messages[-1]["content"]
    assert any(fn["name"] == "jarvis_spotify_search_link"
               for declaration in recorded[0]["setup"]["tools"]
               for fn in declaration["functionDeclarations"])
    if with_tool:
        result = recorded[1]["toolResponse"]["functionResponses"][0]["response"]["output"]
        assert "ссылка" in result and "https://" not in result
