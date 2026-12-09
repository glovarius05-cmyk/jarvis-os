"""Voice V2 two-brain architecture: fast lightweight voice brain + main-brain delegation.

Why this exists: Spawning a full tool-equipped main brain takes 4-10s before the first
spoken word. VoiceBrain runs a tiny, zero-tool voice kernel (1-2s latency on local Llama
or Gemini Flash) that replies conversationally, filters ambient noise (`JARVIS_SKIP:`),
triggers UI jumps (`JARVIS_UI:`), and hands real data/action requests to the main brain
via `JARVIS_ASK_MAIN: <self-contained request>`.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.engines.base import EngineProtocol, EngineRequest
from app.engines.router import EngineRouter
from app.runtime.chat_runtime import ChatRuntime
from app.runtime.sessions import SessionStore
from app.voice.language import reply_instruction
from app.voice.tts import strip_markdown_for_tts

ASK_MAIN_MARKER = "JARVIS_ASK_MAIN:"
UI_MARKER = "JARVIS_UI:"
SKIP_MARKER = "JARVIS_SKIP:"
LUNA_VOICE_PROVIDER = "codex-cli"
LUNA_VOICE_MODEL = "gpt-6-luna"


@dataclass(frozen=True)
class VoiceTurnResult:
    skipped: bool
    spoken_text: str
    raw_text: str
    ui_action: str = ""
    ui_target: str = ""
    delegated_request: str = ""
    delegated_session_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "skipped": self.skipped,
            "spoken_text": self.spoken_text,
            "raw_text": self.raw_text,
            "ui_action": self.ui_action,
            "ui_target": self.ui_target,
            "delegated_request": self.delegated_request,
            "delegated_session_id": self.delegated_session_id,
        }


def parse_voice_output(raw: str) -> VoiceTurnResult:
    """Parse control lines (JARVIS_SKIP, JARVIS_UI, JARVIS_ASK_MAIN) from VoiceBrain output."""
    lines = (raw or "").splitlines()
    spoken_lines: list[str] = []
    skipped = False
    ui_action = ""
    ui_target = ""
    delegated = ""

    for line in lines:
        s = line.strip()
        if s.startswith(SKIP_MARKER):
            skipped = True
            continue
        if s.startswith(UI_MARKER):
            parts = s[len(UI_MARKER) :].strip().split(None, 1)
            if parts:
                ui_action = parts[0].strip()
                ui_target = parts[1].strip() if len(parts) > 1 else ""
            continue
        if s.startswith(ASK_MAIN_MARKER):
            delegated = s[len(ASK_MAIN_MARKER) :].strip()
            continue
        if s:
            spoken_lines.append(s)

    if skipped:
        return VoiceTurnResult(skipped=True, spoken_text="", raw_text=raw)

    spoken = strip_markdown_for_tts(" ".join(spoken_lines))
    return VoiceTurnResult(
        skipped=False,
        spoken_text=spoken,
        raw_text=raw,
        ui_action=ui_action,
        ui_target=ui_target,
        delegated_request=delegated,
    )


class VoiceBrain:
    """Fast spoken conversation handler that delegates heavy tasks to ChatRuntime."""

    def __init__(
        self,
        *,
        prompts_dir: Path,
        router: EngineRouter,
        sessions: SessionStore,
        chat_runtime: ChatRuntime,
        engine_override: EngineProtocol | None = None,
    ) -> None:
        self._kernel_path = prompts_dir / "voice_kernel.md"
        self._router = router
        self._sessions = sessions
        self._chat_runtime = chat_runtime
        self._engine_override = engine_override
        self._recent_turns: dict[str, list[dict[str, str]]] = {}
        self._luna_turns: OrderedDict[str, list[dict[str, str]]] = OrderedDict()

    async def process_luna_utterance(
        self, *, transcript: str, session_id: str, language: str = "",
    ) -> VoiceTurnResult:
        """Send only this voice conversation to Luna; never dispatch model control markers."""
        clean = transcript.strip()
        if not clean:
            return VoiceTurnResult(skipped=True, spoken_text="", raw_text="")
        instruction = reply_instruction(language)
        prompt = (
            "You are the Fast Voice Brain: a conversational assistant for spoken replies. "
            "Answer naturally in one to three short sentences. Use no tools and do not "
            "claim to have performed actions or accessed personal data. Return only the "
            "answer to be spoken, without control markers."
        )
        if instruction:
            prompt += "\n\n" + instruction
        history = list(self._luna_turns.get(session_id, []))[-8:]
        history.append({"role": "user", "content": clean})
        engine = self._engine_override or self._router.build_luna_voice_engine()
        req = EngineRequest(
            session_id=f"voice:luna:{session_id}", brain="", system_prompt=prompt,
            messages=list(history), provider=LUNA_VOICE_PROVIDER, model=LUNA_VOICE_MODEL,
            tools=[], tool_executor=None, max_tool_rounds=1,
        )
        parts: list[str] = []
        final_text = ""
        async with asyncio.timeout(50):
            async for ev in engine.stream(req):
                if ev.type == "error":
                    raise RuntimeError("Luna voice engine unavailable")
                if ev.type == "text":
                    parts.append(ev.content)
                if ev.type == "final":
                    final_text = ev.content
        parsed = parse_voice_output(final_text or "".join(parts))
        if not parsed.spoken_text:
            return VoiceTurnResult(skipped=True, spoken_text="", raw_text="")
        spoken = parsed.spoken_text[:2400]
        history.append({"role": "assistant", "content": spoken})
        self._luna_turns[session_id] = history[-8:]
        self._luna_turns.move_to_end(session_id)
        while len(self._luna_turns) > 96:
            self._luna_turns.popitem(last=False)
        return VoiceTurnResult(skipped=False, spoken_text=spoken, raw_text=spoken)


    async def process_utterance(
        self,
        *,
        brain: str,
        transcript: str,
        session_id: str = "",
        language: str = "",
    ) -> VoiceTurnResult:
        clean = (transcript or "").strip()
        if not clean:
            return VoiceTurnResult(skipped=True, spoken_text="", raw_text="")

        voice_kernel = self._kernel_path.read_text(encoding="utf-8").strip()
        instruction = reply_instruction(language)
        if instruction:
            voice_kernel += "\n\n" + instruction
        hist_key = session_id or brain
        history = list(self._recent_turns.get(hist_key, []))[-10:]
        history.append({"role": "user", "content": clean})

        provider, model = self._router.resolve_target(role="aux")
        if provider == "openrouter" and "/" not in model:
            # Ollama tags such as deepseek-r1:1.5b are not OpenRouter model IDs.
            # Use the already configured main text model for voice only.
            provider, model = self._router.resolve_target(role="main")
            if provider == "openrouter" and "/" not in model:
                return VoiceTurnResult(
                    skipped=False,
                    spoken_text="Для голосового ответа не настроена подходящая модель.",
                    raw_text="Invalid OpenRouter model ID for the voice turn",
                )
        engine = self._engine_override or self._router.build_engine(
            provider, brain=brain, run_mode="suggest", model=model,
        )

        req = EngineRequest(
            session_id=f"voice:{hist_key}",
            brain=brain,
            system_prompt=voice_kernel,
            messages=history,
            provider=provider,
            model=model,
            tools=[],
            tool_executor=None,
            max_tool_rounds=1,
        )

        parts: list[str] = []
        final_text = ""
        async for ev in engine.stream(req):
            if ev.type == "text":
                parts.append(ev.content)
            elif ev.type == "error":
                return VoiceTurnResult(
                    skipped=False,
                    spoken_text=f"Voice engine error: {ev.content}",
                    raw_text=ev.content,
                )
            elif ev.type == "final":
                final_text = ev.content

        raw = (final_text or "".join(parts)).strip()
        parsed = parse_voice_output(raw)

        if not parsed.skipped:
            history.append({"role": "assistant", "content": parsed.spoken_text or raw})
            self._recent_turns[hist_key] = history[-10:]

        # Hand heavy requests straight to the main brain via ChatRuntime!
        delegated_sid = ""
        if parsed.delegated_request:
            target_sid = session_id
            if not target_sid or self._sessions.get_session(target_sid) is None:
                created = self._sessions.create_session(brain=brain, title="Voice session", channel="web")
                target_sid = created.id
            try:
                self._chat_runtime.start_turn(
                    session_id=target_sid,
                    user_text=parsed.delegated_request,
                    run_mode="full",
                    **({"language": language} if instruction else {}),
                )
            except ValueError as exc:
                return VoiceTurnResult(skipped=False, spoken_text=str(exc), raw_text=str(exc))
            delegated_sid = target_sid

        return VoiceTurnResult(
            skipped=parsed.skipped,
            spoken_text=parsed.spoken_text,
            raw_text=parsed.raw_text,
            ui_action=parsed.ui_action,
            ui_target=parsed.ui_target,
            delegated_request=parsed.delegated_request,
            delegated_session_id=delegated_sid,
        )
