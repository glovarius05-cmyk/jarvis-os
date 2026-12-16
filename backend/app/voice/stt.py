"""Speech-to-Text (STT) engine using faster-whisper with ffmpeg numpy decoding.

Provides:
- transcribe_audio_file: Transcribe local audio file (.ogg, .mp3, .wav, .webm, .m4a).
- transcribe_audio_bytes: Transcribe in-memory audio bytes from Telegram voice notes or browser mic.
Converts input audio to 16kHz mono float32 array via ffmpeg + wave for 100% platform portability.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import threading
import wave
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import numpy as np

_WHISPER_MODEL: Any = None
_WHISPER_MODEL_LOCK = threading.Lock()
_BASE_WHISPER_MODEL: Any = None
_BASE_WHISPER_MODEL_LOCK = threading.Lock()
FFMPEG_PATH = "/opt/homebrew/bin/ffmpeg" if Path("/opt/homebrew/bin/ffmpeg").exists() else "ffmpeg"


def _is_ffmpeg_available() -> bool:
    return bool(shutil.which(FFMPEG_PATH) or shutil.which("ffmpeg"))


_ROW_HOTWORDS = "Клиент, дата, сумма, валюта"


def _cached_whisper(size: str) -> Any:
    """Load complete local assets. A missing tokenizer must not initiate a network fetch."""
    from faster_whisper import WhisperModel
    from faster_whisper.utils import download_model

    folder = Path(download_model(size, local_files_only=True, use_auth_token=False))
    # Passing tokenizer bytes is important: faster-whisper's fallback for an absent
    # tokenizer can otherwise reach Hugging Face even with local_files_only on weights.
    tokenizer = (folder / "tokenizer.json").read_bytes()
    if not tokenizer:
        raise ValueError("Cached Whisper tokenizer is empty")
    files: dict[str, Any] = {"tokenizer.json": tokenizer}
    with ExitStack() as streams:
        for name in ("model.bin", "config.json", "vocabulary.json", "vocabulary.txt", "preprocessor_config.json"):
            asset = folder / name
            if name.startswith(("vocabulary", "preprocessor")) and not asset.is_file():
                continue
            # File handles avoid copying the entire model in a separate Python buffer.
            if name == "preprocessor_config.json":
                files[name] = asset.read_bytes()
            else:
                files[name] = streams.enter_context(asset.open("rb"))
        return WhisperModel(
            str(folder), files=files, device="cpu", compute_type="int8", cpu_threads=2,
            local_files_only=True, use_auth_token=False,
        )


def _get_whisper_model(*, local_only: bool = False) -> Any:
    global _WHISPER_MODEL
    with _WHISPER_MODEL_LOCK:
        if _WHISPER_MODEL is None:
            if local_only:
                _WHISPER_MODEL = _cached_whisper("tiny")
            else:
                from faster_whisper import WhisperModel
                _WHISPER_MODEL = WhisperModel("tiny", device="cpu", compute_type="int8")
    return _WHISPER_MODEL


def _is_polish(language: str | None) -> bool:
    return (language or "").strip().lower().replace("_", "-") in {"pl", "pl-pl"}


def _is_russian(language: str | None) -> bool:
    return (language or "").strip().lower().replace("_", "-") in {"ru", "ru-ru"}


def _get_base_whisper_model() -> Any:
    global _BASE_WHISPER_MODEL
    with _BASE_WHISPER_MODEL_LOCK:
        if _BASE_WHISPER_MODEL is None:
            _BASE_WHISPER_MODEL = _cached_whisper("base")
    return _BASE_WHISPER_MODEL


def _load_audio_as_float32(file_path: str) -> np.ndarray:
    """Convert any audio file to 16kHz mono 16-bit PCM WAV, then return normalized float32 array."""
    if not _is_ffmpeg_available():
        return np.array([], dtype=np.float32)

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f_wav:
        temp_wav = f_wav.name

    try:
        subprocess.run(
            [
                FFMPEG_PATH,
                "-i",
                file_path,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "wav",
                temp_wav,
                "-y",
                "-loglevel",
                "error",
            ],
            check=True,
            timeout=30.0,
        )
        with wave.open(temp_wav, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            return samples
    except Exception:
        return np.array([], dtype=np.float32)
    finally:
        if os.path.exists(temp_wav):
            try:
                os.unlink(temp_wav)
            except OSError:
                pass


def _transcribe_cached_row(samples: np.ndarray) -> str:
    """Prefer cached Base as-is; only Tiny benefits from the fixed field-label hint."""
    attempts = (
        (_get_base_whisper_model, {}),
        (lambda: _get_whisper_model(local_only=True), {"hotwords": _ROW_HOTWORDS}),
    )
    for load, options in attempts:
        try:
            model = load()
            # Hotwords caused worse Russian years and omitted fields with Base in
            # the local benchmark. Neither decoder gets a suggested name or year.
            segments, _ = model.transcribe(
                samples, beam_size=5, language="ru", vad_filter=True, **options,
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
            if text:
                return text
        except Exception:
            # Missing or broken cached base never starts a download.
            continue
    return ""


def _transcribe_sync(
    file_path: str, language: str = "ru", *, prefer_ru_base: bool = False, local_only: bool = False,
    spreadsheet_row: bool = False,
) -> str:
    samples = _load_audio_as_float32(file_path)
    if len(samples) == 0:
        return ""
    if spreadsheet_row and local_only and _is_russian(language):
        return _transcribe_cached_row(samples)
    try:
        polish = _is_polish(language)
        ru_base = prefer_ru_base and _is_russian(language)
        if polish or ru_base:
            model = _get_base_whisper_model()
        elif local_only:
            try:
                model = _get_whisper_model(local_only=True)
            except Exception:
                # Estimates and other private dictation also work on Base-only hosts.
                model = _get_base_whisper_model()
        else:
            model = _get_whisper_model()
        segments, _info = model.transcribe(
            samples,
            beam_size=5,
            language="pl" if polish else "ru" if ru_base else language or None,
            vad_filter=True,
        )
        if polish or ru_base:
            return "".join(s.text for s in segments).strip()
        return " ".join(s.text.strip() for s in segments).strip()
    except Exception:
        return ""


async def transcribe_audio_file(
    file_path: str, language: str = "ru", *, prefer_ru_base: bool = False, local_only: bool = False,
    spreadsheet_row: bool = False,
) -> str:
    """Transcribe a local audio file asynchronously."""
    return await asyncio.to_thread(
        _transcribe_sync, file_path, language, prefer_ru_base=prefer_ru_base, local_only=local_only,
        spreadsheet_row=spreadsheet_row,
    )


def _guess_audio_mime(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    return {
        ".m4a": "audio/mp4",
        ".mp4": "audio/mp4",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".webm": "audio/webm",
        ".aac": "audio/aac",
    }.get(ext, "audio/mp4")


async def _transcribe_cloud(
    data: bytes,
    filename: str = "audio.ogg",
    language: str = "ru",
    openai_key: str = "",
    groq_key: str = "",
    gemini_key: str = "",
) -> str:
    import base64
    import httpx

    # 1. Try Groq Whisper (free & ultra-fast)
    clean_groq = str(groq_key or "").strip()
    if clean_groq:
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                files = {"file": (filename, data, "application/octet-stream")}
                form_data = {"model": "whisper-large-v3-turbo"}
                if language:
                    form_data["language"] = language
                res = await client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {clean_groq}"},
                    data=form_data,
                    files=files,
                )
                if res.status_code == 200:
                    text = str(res.json().get("text") or "").strip()
                    if text:
                        return text
        except Exception:
            pass

    # 2. Try OpenAI Whisper (whisper-1)
    clean_openai = str(openai_key or "").strip()
    if clean_openai:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                files = {"file": (filename, data, "application/octet-stream")}
                form_data = {"model": "whisper-1"}
                if language:
                    form_data["language"] = language
                res = await client.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {clean_openai}"},
                    data=form_data,
                    files=files,
                )
                if res.status_code == 200:
                    text = str(res.json().get("text") or "").strip()
                    if text:
                        return text
        except Exception:
            pass

    # 3. Try Google Gemini Flash inline audio transcription (works without ffmpeg/whisper)
    clean_gemini = str(gemini_key or "").strip()
    if clean_gemini:
        mime = _guess_audio_mime(filename)
        b64_audio = base64.b64encode(data).decode("ascii")
        prompt = (
            f"Transcribe the user's speech in this audio verbatim (primary language: {language or 'auto'}). "
            "Return ONLY the transcribed text, without quotes, labels, or commentary. "
            "If there is no intelligible speech, return an empty string."
        )
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": mime, "data": b64_audio}},
                    ],
                }
            ]
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            for model_id in ("gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    res = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent",
                        params={"key": clean_gemini},
                        json=payload,
                    )
                    if res.status_code == 200:
                        cands = res.json().get("candidates") or []
                        parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                        txt = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
                        if txt:
                            return txt
                        break
                except Exception:
                    continue

    return ""


async def transcribe_audio_bytes(
    data: bytes,
    suffix: str = ".ogg",
    language: str = "ru",
    openai_key: str = "",
    groq_key: str = "",
    gemini_key: str = "",
    *,
    prefer_ru_base: bool = False,
    local_only: bool = False,
    spreadsheet_row: bool = False,
) -> str:
    """Transcribe in-memory audio bytes (.ogg from Telegram, .webm, or .m4a from mobile)."""
    if not data:
        return ""
    # Guard callers outside the HTTP route as well: row audio always stays local.
    local_only = local_only or spreadsheet_row

    # 1. Try local faster-whisper if ffmpeg is installed
    if _is_ffmpeg_available():
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(data)
            temp_input = f.name
        try:
            local_text = await transcribe_audio_file(
                temp_input, language=language,
                **({"prefer_ru_base": True} if prefer_ru_base else {}),
                **({"local_only": True} if local_only else {}),
                **({"spreadsheet_row": True} if spreadsheet_row else {}),
            )
            if local_text:
                return local_text
        except Exception:
            pass
        finally:
            if os.path.exists(temp_input):
                try:
                    os.unlink(temp_input)
                except OSError:
                    pass

    # Do not attempt cloud fallback even if local transcription failed.
    if local_only or _is_polish(language):
        return ""

    # 2. Fall back to cloud Whisper / Gemini
    if groq_key or openai_key or gemini_key:
        cloud_text = await _transcribe_cloud(
            data,
            filename=f"audio{suffix}",
            language=language,
            openai_key=openai_key,
            groq_key=groq_key,
            gemini_key=gemini_key,
        )
        if cloud_text:
            return cloud_text

    return ""
