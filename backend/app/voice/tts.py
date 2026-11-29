"""Text-to-Speech helper with Markdown stripping and Edge TTS support (graceful fallback)."""

from __future__ import annotations

import io
import re

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_MARKER_LINE_RE = re.compile(r"^\s*JARVIS_(?:ASK_MAIN|UI|SKIP):.*$", re.MULTILINE)
_ASK_COMMENT_RE = re.compile(r"<!--\s*JARVIS_ASK:[\s\S]*?-->")


def strip_markdown_for_tts(text: str) -> str:
    """Convert Markdown assistant output into clean, natural spoken prose."""
    s = _MARKER_LINE_RE.sub("", text or "")
    s = _ASK_COMMENT_RE.sub("", s)
    s = _CODE_FENCE_RE.sub(" (code block omitted) ", s)
    s = _LINK_RE.sub(r"\1", s)
    s = _INLINE_CODE_RE.sub(r"\1", s)
    s = _HEADING_RE.sub("", s)
    s = _BULLET_RE.sub("", s)
    s = s.replace("**", "").replace("__", "").replace("*", "").replace("—", ", ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


_GEMINI_TO_EDGE_MAP: dict[str, tuple[str, str]] = {
    "charon": ("ru-RU-DmitryNeural", "+0Hz"),
    "orus": ("ru-RU-DmitryNeural", "-10Hz"),
    "umbriel": ("ru-RU-DmitryNeural", "-14Hz"),
    "fenrir": ("ru-RU-DmitryNeural", "+6Hz"),
    "puck": ("ru-RU-DmitryNeural", "+12Hz"),
    "ru-ru-dmitryneural": ("ru-RU-DmitryNeural", "+0Hz"),
    "aoede": ("ru-RU-SvetlanaNeural", "+0Hz"),
    "callirrhoe": ("ru-RU-SvetlanaNeural", "+3Hz"),
    "despina": ("ru-RU-SvetlanaNeural", "-4Hz"),
    "kore": ("ru-RU-SvetlanaNeural", "-8Hz"),
    "leda": ("ru-RU-SvetlanaNeural", "+10Hz"),
    "zephyr": ("ru-RU-SvetlanaNeural", "+14Hz"),
    "autonoe": ("ru-RU-SvetlanaNeural", "+8Hz"),
    "erinome": ("ru-RU-SvetlanaNeural", "+2Hz"),
    "ru-ru-svetlananeural": ("ru-RU-SvetlanaNeural", "+0Hz"),
}


def resolve_edge_voice_and_pitch(voice: str) -> tuple[str, str]:
    key = (voice or "").strip().lower()
    if key in _GEMINI_TO_EDGE_MAP:
        return _GEMINI_TO_EDGE_MAP[key]
    if key.endswith("neural"):
        return voice.strip(), "+0Hz"
    return "ru-RU-DmitryNeural", "+0Hz"


def _split_tts_chunks(text: str, max_len: int = 2400) -> list[str]:
    """Split long text on sentence/word boundaries so edge-tts never cuts off replies."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            chunks.append(rest)
            break
        window = rest[:max_len]
        split_at = max(window.rfind(". "), window.rfind("! "), window.rfind("? "), window.rfind("; "))
        if split_at < max_len // 3:
            split_at = window.rfind(" ")
        if split_at <= 0:
            split_at = max_len
        else:
            split_at += 1
        chunks.append(rest[:split_at].strip())
        rest = rest[split_at:].strip()
    return [c for c in chunks if c]


async def synthesize_edge_tts(
    text: str,
    *,
    voice: str = "ru-RU-DmitryNeural",
    rate: str = "+0%",
) -> tuple[bytes | None, str]:
    """Synthesize MP3 audio via edge-tts with automatic retry and chunking; returns (mp3_bytes, error_or_empty)."""
    clean = strip_markdown_for_tts(text)
    if not clean:
        return None, "Empty text"
    try:
        import asyncio
        import edge_tts  # type: ignore[import-not-found]
    except ImportError:
        return None, "edge_tts_not_installed"

    edge_voice, edge_pitch = resolve_edge_voice_and_pitch(voice)
    parts = _split_tts_chunks(clean, max_len=2400)
    full_buf = io.BytesIO()
    last_err = ""

    for chunk_text in parts:
        chunk_audio = b""
        for attempt in range(3):
            try:
                kwargs: dict[str, str] = {"voice": edge_voice}
                if rate and rate != "+0%" and attempt < 2:
                    kwargs["rate"] = rate
                if edge_pitch and edge_pitch != "+0Hz" and attempt == 0:
                    kwargs["pitch"] = edge_pitch
                comm = edge_tts.Communicate(chunk_text, **kwargs)
                buf = io.BytesIO()
                async for chunk in comm.stream():
                    if chunk.get("type") == "audio":
                        buf.write(chunk["data"])
                chunk_audio = buf.getvalue()
                if chunk_audio:
                    break
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                await asyncio.sleep(0.5 * (attempt + 1))
        if not chunk_audio:
            return (full_buf.getvalue() or None), (last_err or "No audio generated")
        full_buf.write(chunk_audio)

    audio = full_buf.getvalue()
    if audio:
        return audio, ""
    return None, last_err or "No audio generated"
