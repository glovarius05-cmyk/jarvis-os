"""Telegram owner bot management and Voice V2 (turn + TTS) routes."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import get_container
from app.container import AppContainer
from app.voice.language import localized_voices
from app.voice.media_commands import explicit_spotify_search_link
from app.voice.radio_commands import parse_radio_command, run_radio_command
from app.voice.voice_brain import LUNA_VOICE_MODEL, LUNA_VOICE_PROVIDER, VoiceTurnResult
from app.voice.tts import resolve_edge_voice_and_pitch, strip_markdown_for_tts, synthesize_edge_tts

router = APIRouter(tags=["channels-voice"])
MAX_STT_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MB


class TelegramConfigPayload(BaseModel):
    enabled: bool = False
    bot_token: str = ""
    allowed_chat_ids: list[str] = Field(default_factory=list)


class VoiceTurnPayload(BaseModel):
    transcript: str = Field(..., min_length=1)
    session_id: str = ""
    brain: str | None = None
    language: Literal['ru', 'en', 'pl'] | None = None
    voice_model: Literal['luna'] | None = None


class TTSPayload(BaseModel):
    text: str = Field(..., min_length=1)
    voice: str = ""
    rate: str = ""
    language: Literal["ru", "en", "pl"] | None = None


@router.get("/api/channels/telegram/status")
def telegram_status(container: AppContainer = Depends(get_container)) -> dict:
    return container.telegram.status()


@router.post("/api/channels/telegram/config")
async def telegram_config(
    payload: TelegramConfigPayload,
    container: AppContainer = Depends(get_container),
) -> dict:
    updates: dict = {
        "telegram": {
            "enabled": payload.enabled,
            "allowed_chat_ids": [str(x).strip() for x in payload.allowed_chat_ids if str(x).strip()],
        }
    }
    if payload.bot_token.strip():
        updates["telegram_bot_token"] = payload.bot_token.strip()
    container.settings.update(updates)

    if container.telegram.is_enabled():
        container.telegram.start()
    else:
        await container.telegram.stop()

    return container.telegram.status()


@router.post("/api/channels/telegram/test")
async def telegram_test(container: AppContainer = Depends(get_container)) -> dict:
    return await container.telegram.test_connection()


@router.post("/api/voice/turn")
async def voice_turn(
    payload: VoiceTurnPayload,
    container: AppContainer = Depends(get_container),
) -> dict:
    if payload.voice_model == "luna":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", payload.session_id) or len(payload.transcript) > 6000:
            raise HTTPException(status_code=422, detail="Invalid Luna voice session or transcript")
        try:
            result = await container.voice_brain.process_luna_utterance(
                transcript=payload.transcript, session_id=payload.session_id,
                language=payload.language or "",
            )
        except (RuntimeError, OSError, ValueError, TimeoutError) as exc:
            raise HTTPException(status_code=503, detail="ChatGPT Luna voice is temporarily unavailable") from exc
        return {**result.to_dict(), "reply": result.spoken_text,
                "provider": LUNA_VOICE_PROVIDER, "model": LUNA_VOICE_MODEL}
    link = explicit_spotify_search_link(payload.transcript, payload.language)
    if link:
        text = f"{link['message']} [{link['label']}]({link['open_url']})"
        result = VoiceTurnResult(skipped=False, spoken_text=link["message"], raw_text=text)
        return {**result.to_dict(), "reply": text, "open_url": link["open_url"]}
    brain = payload.brain or container.settings.load_public()["active_brain"]
    command = parse_radio_command(payload.transcript)
    if command is not None:
        cfg = container.settings.load()
        mode = str((cfg.get('voice') or {}).get('run_mode') or cfg.get('default_run_mode') or 'auto')
        spoken = await run_radio_command(container.hub, command, brain=brain, session_id=payload.session_id, run_mode=mode, language=payload.language)
        result = VoiceTurnResult(skipped=False, spoken_text=spoken, raw_text=spoken)
        return {**result.to_dict(), 'reply': spoken}
    result = await container.voice_brain.process_utterance(
        brain=brain,
        transcript=payload.transcript,
        session_id=payload.session_id,
        **({'language': payload.language} if payload.language else {}),
    )
    # Existing Android APKs use reply; web clients use spoken_text and control fields.
    return {**result.to_dict(), "reply": result.spoken_text}


@router.post("/api/voice/tts")
async def voice_tts(
    payload: TTSPayload,
    container: AppContainer = Depends(get_container),
):
    voice_cfg = container.settings.load_public().get("voice") or {}
    voice = payload.voice or str(voice_cfg.get("tts_voice") or "ru-RU-DmitryNeural")
    rate = payload.rate or str(voice_cfg.get("tts_rate") or "+5%")

    if payload.language:
        resolved, _ = resolve_edge_voice_and_pitch(voice)
        preferred, alternate = localized_voices(payload.language, resolved)
        # Preserve voice timbre settings when the configured voice is already appropriate.
        chosen = voice if preferred == resolved else preferred
        audio, err = await synthesize_edge_tts(payload.text, voice=chosen, rate=rate)
        if not audio and alternate:
            audio, err = await synthesize_edge_tts(payload.text, voice=alternate, rate=rate)
        if audio:
            return Response(content=audio, media_type="audio/mpeg")
        return {"fallback": "browser_speech_synthesis",
                "spoken_text": strip_markdown_for_tts(payload.text), "reason": err}

    audio, err = await synthesize_edge_tts(payload.text, voice=voice, rate=rate)
    if audio and not err:
        return Response(content=audio, media_type="audio/mpeg")
    if err == "No audio generated" or "no audio was received" in err.casefold():
        # Edge occasionally returns no audio for a particular Russian voice/text pair.
        # Prefer an entire reply in the alternate voice over silence or a cut-off MP3.
        resolved_voice, _ = resolve_edge_voice_and_pitch(voice)
        alternate = {
            "ru-ru-dmitryneural": "ru-RU-SvetlanaNeural",
            "ru-ru-svetlananeural": "ru-RU-DmitryNeural",
        }.get(resolved_voice.casefold())
        if alternate:
            retry_audio, retry_err = await synthesize_edge_tts(payload.text, voice=alternate, rate=rate)
            if retry_audio and not retry_err:
                return Response(content=retry_audio, media_type="audio/mpeg")
    return {
        "fallback": "browser_speech_synthesis",
        "spoken_text": strip_markdown_for_tts(payload.text),
        "reason": err,
    }


class STTBase64Payload(BaseModel):
    audio_base64: str = Field(..., min_length=1)
    filename: str = "dictation.m4a"
    local_only: bool = False
    language: str = "ru"
    purpose: Literal["spreadsheet_row"] | None = None


async def _run_stt_bytes(
    data: bytes,
    *,
    filename: str,
    language: str,
    container: AppContainer,
    local_only: bool = False,
    purpose: Literal["spreadsheet_row"] | None = None,
) -> dict[str, str]:
    from pathlib import Path
    from app.voice.stt import transcribe_audio_bytes

    suffix = Path(filename or "audio.webm").suffix or ".webm"
    if local_only:
        # The row microphone never loads provider credentials or uses cloud fallback.
        text = await transcribe_audio_bytes(
            data, suffix=suffix, language=language, local_only=True,
            **({"spreadsheet_row": True} if purpose == "spreadsheet_row" else {}),
        )
        return {"text": text}
    settings = container.settings.load()
    openai_key = str(settings.get("openai_api_key") or "")
    groq_key = str(settings.get("groq_api_key") or "")
    gemini_key = str(settings.get("gemini_api_key") or "")
    try:
        text = await transcribe_audio_bytes(
            data,
            suffix=suffix,
            language=language,
            openai_key=openai_key,
            groq_key=groq_key,
            gemini_key=gemini_key,
            prefer_ru_base=True,
        )
    except TypeError:
        text = await transcribe_audio_bytes(data, suffix=suffix, language=language)
    return {"text": text}


@router.post("/api/voice/stt")
async def voice_stt(
    file: UploadFile = File(...),
    container: AppContainer = Depends(get_container),
) -> dict[str, str]:
    buf = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        if len(buf) + len(chunk) > MAX_STT_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Audio file too large (max 25 MB)")
        buf.extend(chunk)
    return await _run_stt_bytes(
        bytes(buf),
        filename=file.filename or "audio.webm",
        language="ru",
        container=container,
    )


@router.post("/api/voice/stt-base64")
async def voice_stt_base64(
    payload: STTBase64Payload,
    container: AppContainer = Depends(get_container),
) -> dict[str, str]:
    import base64

    if payload.purpose == "spreadsheet_row" and not payload.local_only:
        raise HTTPException(status_code=422, detail="Для строки таблицы распознавание должно быть локальным.")
    raw_b64 = payload.audio_base64
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]
    if len(raw_b64) > int(MAX_STT_AUDIO_BYTES * 1.4):
        raise HTTPException(status_code=413, detail="Audio payload too large (max 25 MB)")
    try:
        data = base64.b64decode(raw_b64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 audio payload") from exc
    if len(data) > MAX_STT_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio payload too large (max 25 MB)")
    return await _run_stt_bytes(
        data,
        filename=payload.filename,
        language=payload.language,
        local_only=payload.local_only,
        purpose=payload.purpose,
        container=container,
    )
