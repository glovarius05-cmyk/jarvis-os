"""The selected locale affects voice behavior without changing the user's words."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.api.routes import channels, voice_live
from app.container import AppContainer
from app.engines.base import EngineEvent
from app.main import create_app
from app.voice import stt
from app.voice.language import reply_instruction


@pytest.mark.parametrize(
    ("language", "expected_model", "expected_language", "prefer_ru_base"),
    [("pl-PL", "base", "pl", False), ("ru-RU", "base", "ru", True),
     ("ru", "tiny", "ru", False), ("en", "tiny", "en", True)],
)
def test_dictation_selects_local_model(monkeypatch, language, expected_model, expected_language, prefer_ru_base):
    calls = []

    def transcribe(tag):
        def fake(samples, **kwargs):
            calls.append((tag, kwargs["language"]))
            return [SimpleNamespace(text=" Dzień"), SimpleNamespace(text=" dobry")], None
        return SimpleNamespace(transcribe=fake)

    monkeypatch.setattr(stt, "_load_audio_as_float32", lambda _: np.zeros(8))
    monkeypatch.setattr(stt, "_get_base_whisper_model", lambda: transcribe("base"))
    monkeypatch.setattr(stt, "_get_whisper_model", lambda: transcribe("tiny"))
    assert stt._transcribe_sync("test.wav", language, prefer_ru_base=prefer_ru_base) == "Dzień dobry"
    assert calls == [(expected_model, expected_language)]


@pytest.mark.asyncio
async def test_polish_dictation_never_falls_back_to_an_external_provider(monkeypatch):
    async def no_local_speech(*args, **kwargs):
        return ""

    async def unexpected_remote(*args, **kwargs):
        pytest.fail("Polish dictation sent audio to remote STT")

    monkeypatch.setattr(stt, "transcribe_audio_file", no_local_speech)
    monkeypatch.setattr(stt, "_transcribe_cloud", unexpected_remote)
    assert await stt.transcribe_audio_bytes(b"audio", language="pl", openai_key="test") == ""


@pytest.mark.asyncio
async def test_polish_tts_tries_only_polish_voices(monkeypatch):
    seen = []

    async def fake(_text, *, voice, rate):
        seen.append(voice)
        return (b"audio", "") if len(seen) == 2 else (None, "unavailable")

    monkeypatch.setattr(channels, "synthesize_edge_tts", fake)
    container = SimpleNamespace(settings=SimpleNamespace(load_public=lambda: {}))
    payload = channels.TTSPayload(text="Dzień dobry!", voice="Charon", language="pl")
    response = await channels.voice_tts(payload, container)
    assert response.media_type == "audio/mpeg"
    assert seen == ["pl-PL-MarekNeural", "pl-PL-ZofiaNeural"]


def test_selected_language_reaches_voice_turn_live_and_browser_chat(tmp_path, project_root, monkeypatch):
    class FakeEngine:
        async def stream(self, request):
            assert reply_instruction("pl") in request.system_prompt
            assert request.messages[-1]["content"] == "Dzień dobry"
            yield EngineEvent(type="text", content="Dzień dobry!", provider=request.provider, model=request.model)
            yield EngineEvent(type="final", content="Dzień dobry!", provider=request.provider, model=request.model)

    monkeypatch.setenv("JARVIS_ALLOWED_HOSTS", "testserver,localhost")
    ctr = AppContainer.build(code_dir=project_root, state_dir=tmp_path / "state",
                             brains_dir=tmp_path / "brains", engine_override=FakeEngine())
    session = ctr.sessions.create_session(brain="Brain Default", title="Test")
    assert reply_instruction("pl") in voice_live._build_live_system_instruction(
        ctr, "Brain Default", with_tools=False, language="pl"
    )
    assert reply_instruction("invalid") == ""
    with TestClient(create_app(ctr, enable_scheduler=False)) as client:
        voice = client.post("/api/voice/turn", json={"transcript": "Dzień dobry", "language": "pl"})
        assert voice.status_code == 200
        assert voice.json()["reply"] == voice.json()["spoken_text"] == "Dzień dobry!"
        assert client.post("/api/voice/turn", json={"transcript": "Hi", "language": "invalid"}).status_code == 422
        with client.websocket_connect("/ws/chat") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "send", "session_id": session.id, "content": "Dzień dobry", "language": "pl", "provider": "local-llama"})
            frames = []
            for _ in range(15):
                frame = ws.receive_json()
                assert frame["type"] != "error", frame
                frames.append(frame)
                if frame["type"] == "final":
                    break
            assert frames[-1]["type"] == "final"
    assert [m.content for m in ctr.sessions.list_messages(session.id)] == ["Dzień dobry", "Dzień dobry!"]
