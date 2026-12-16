from __future__ import annotations

import base64
import importlib
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from app.voice import stt


@pytest.mark.parametrize("base_available", [True, False])
def test_russian_row_uses_available_local_weights_and_never_rewrites_text(monkeypatch, base_available):
    calls = []

    def model(kind):
        def transcribe(_samples, **opts):
            calls.append((kind, opts))
            return [SimpleNamespace(text=" 2006 год, российский рубль ")], None
        return SimpleNamespace(transcribe=transcribe)

    def base():
        if base_available:
            return model("base")
        raise FileNotFoundError("not in local cache")

    def tiny(*, local_only):
        assert local_only
        return model("tiny")

    monkeypatch.setattr(stt, "_load_audio_as_float32", lambda _: np.zeros(8))
    monkeypatch.setattr(stt, "_get_base_whisper_model", base)
    monkeypatch.setattr(stt, "_get_whisper_model", tiny)
    assert stt._transcribe_sync("synthetic.wav", "ru-RU", local_only=True, spreadsheet_row=True) == (
        "2006 год, российский рубль"
    )
    expected = {"beam_size": 5, "language": "ru", "vad_filter": True}
    if not base_available:
        expected["hotwords"] = "Клиент, дата, сумма, валюта"
    assert calls == [("base" if base_available else "tiny", expected)]


def test_regular_local_russian_dictation_still_uses_old_non_row_behavior(monkeypatch):
    seen = []

    def transcribe(_samples, **opts):
        seen.append(opts)
        return [SimpleNamespace(text=" Открой фото ")], None

    monkeypatch.setattr(stt, "_load_audio_as_float32", lambda _: np.zeros(8))
    monkeypatch.setattr(stt, "_get_whisper_model", lambda **_kw: SimpleNamespace(transcribe=transcribe))
    monkeypatch.setattr(stt, "_get_base_whisper_model", lambda: pytest.fail("generic local mode asked for row model"))
    assert stt._transcribe_sync("synthetic.wav", "ru", local_only=True) == "Открой фото"
    assert seen == [dict(beam_size=5, language="ru", vad_filter=True)]


@pytest.mark.parametrize("available", ["tiny", "base", None])
def test_generic_local_dictation_endpoint_checks_only_cached_models(monkeypatch, available):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import channels

    attempts, options = [], []

    def transcribe(_samples, **opts):
        options.append(opts)
        return [SimpleNamespace(text=" Монтаж два по сто двадцать ")], None

    def cached(size):
        attempts.append(size)
        if size != available:
            raise FileNotFoundError("not cached")
        return SimpleNamespace(transcribe=transcribe)

    async def cloud(*args, **kwargs):
        pytest.fail("Unexpected cloud request for private dictation")

    monkeypatch.setattr(stt, "_WHISPER_MODEL", None)
    monkeypatch.setattr(stt, "_BASE_WHISPER_MODEL", None)
    monkeypatch.setattr(stt, "_cached_whisper", cached)
    monkeypatch.setattr(stt, "_is_ffmpeg_available", lambda: True)
    monkeypatch.setattr(stt, "_load_audio_as_float32", lambda _: np.zeros(8))
    monkeypatch.setattr(stt, "_transcribe_cloud", cloud)
    app = FastAPI()
    app.state.container = SimpleNamespace()  # no provider settings or credentials
    app.include_router(channels.router)
    body = {"audio_base64": base64.b64encode(b"synthetic").decode(), "local_only": True, "language": "ru"}
    with TestClient(app) as client:
        result = client.post("/api/voice/stt-base64", json=body)
    assert result.status_code == 200
    assert result.json()["text"] == ("Монтаж два по сто двадцать" if available else "")
    assert attempts == (["tiny"] if available == "tiny" else ["tiny", "base"])
    assert options == ([dict(beam_size=5, language="ru", vad_filter=True)] if available else [])


async def test_missing_local_dictation_models_never_use_configured_cloud(monkeypatch):
    def missing(size):
        raise FileNotFoundError(size)

    async def cloud(*args, **kwargs):
        pytest.fail("Private audio must not be sent to a cloud provider")

    monkeypatch.setattr(stt, "_WHISPER_MODEL", None)
    monkeypatch.setattr(stt, "_BASE_WHISPER_MODEL", None)
    monkeypatch.setattr(stt, "_cached_whisper", missing)
    monkeypatch.setattr(stt, "_is_ffmpeg_available", lambda: True)
    monkeypatch.setattr(stt, "_load_audio_as_float32", lambda _: np.zeros(8))
    monkeypatch.setattr(stt, "_transcribe_cloud", cloud)
    assert await stt.transcribe_audio_bytes(b"synthetic", local_only=True, openai_key="test") == ""


def test_incomplete_cached_model_cannot_reach_pretrained_tokenizer(monkeypatch, tmp_path):
    fake = ModuleType("faster_whisper")
    utilities = ModuleType("faster_whisper.utils")
    path = tmp_path / "partial-cache"
    path.mkdir()
    (path / "model.bin").write_bytes(b"fake model")
    (path / "config.json").write_text("{}")
    lock_calls, model_calls = [], []

    def learn(size, **opts):
        lock_calls.append((size, opts))
        return str(path)

    def load(folder, *, files, **opts):
        assert folder == str(path)
        assert files["tokenizer.json"] == b'{"synthetic":true}'
        assert opts["local_files_only"] and not opts["use_auth_token"]
        assert files["model.bin"].read() == b"fake model"
        model_calls.append(files["model.bin"])
        return object()

    fake.WhisperModel = load
    utilities.download_model = learn
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utilities)
    with pytest.raises(FileNotFoundError):
        stt._cached_whisper("base")
    assert not model_calls
    (path / "tokenizer.json").write_bytes(b'{"synthetic":true}')
    stt._cached_whisper("base")
    assert len(model_calls) == 1 and model_calls[0].closed
    assert lock_calls == [("base", dict(local_files_only=True, use_auth_token=False))] * 2


async def test_row_always_forbids_cloud_even_for_direct_calls(monkeypatch):
    local_calls = []

    async def local(_path, **kwargs):
        local_calls.append(kwargs)
        return ""

    async def cloud(*args, **kwargs):
        pytest.fail("Unexpected cloud path for a spreadsheet row")

    monkeypatch.setattr(stt, "_is_ffmpeg_available", lambda: True)
    monkeypatch.setattr(stt, "transcribe_audio_file", local)
    monkeypatch.setattr(stt, "_transcribe_cloud", cloud)
    assert await stt.transcribe_audio_bytes(b"synthetic", openai_key="may-not-be-used", spreadsheet_row=True) == ""
    assert local_calls == [dict(language="ru", local_only=True, spreadsheet_row=True)]


def test_row_endpoint_requires_local_and_no_credentials(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import channels

    real_module = importlib.import_module("app.voice.stt")
    calls = []

    async def local(_audio, **kwargs):
        calls.append(kwargs)
        return "Клиент Юг, дата 14 декабря 2006 года"

    monkeypatch.setattr(real_module, "transcribe_audio_bytes", local)
    app = FastAPI()
    app.state.container = SimpleNamespace()  # no settings or provider credentials
    app.include_router(channels.router)
    body = {"audio_base64": base64.b64encode(b"synthetic").decode(), "purpose": "spreadsheet_row"}
    with TestClient(app) as client:
        assert client.post("/api/voice/stt-base64", json=body).status_code == 422
        result = client.post("/api/voice/stt-base64", json={**body, "local_only": True})
        assert result.status_code == 200 and "2006" in result.json()["text"]
    assert len(calls) == 1
    assert calls[0]["local_only"] and calls[0]["spreadsheet_row"]
    assert not ({"openai_key", "groq_key", "gemini_key"} & calls[0].keys())
