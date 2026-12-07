"""Deterministic system prompt assembly for every engine and channel.

Order matches the Jarvis architecture contract:
  1. Prompt kernel (prompts/kernel.md)
  2. Active runtime identity (engine + model + active brain)
  3. Long-term memory index (<brain>/memory/MEMORY.md)
  4. Channel context block (web / telegram / cli / background)
  5. Language directive block
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from app.brain.vault import VaultManager

if TYPE_CHECKING:
    from app.brain.character import CharacterManager
    from app.brain.core_memory import CoreMemoryManager
    from app.brain.skills import SkillStore
    from app.config import SettingsStore
    from app.integrations.service import IntegrationService

MEMORY_MAX_CHARS = 8_000

_CHANNEL_INSTRUCTIONS: dict[str, str] = {
    "web": (
        "Channel: Web Dashboard. Markdown headings, concise bullets, code blocks, and comparison tables "
        "are supported. Remember that session_id is available for routing background results back here. "
        "Always write the full, complete answer directly in your chat reply (never reply only with a `.md` filename or bare IDs, even if you also saved a note to the Second Brain)."
    ),
    "telegram": (
        "Channel: Telegram (plain text / lightweight formatting). Avoid wide Markdown tables; keep "
        "messages compact and scannable on a phone screen."
    ),
    "cli": "Channel: Terminal CLI. Keep output concise, structured, and easy to read in a terminal.",
    "background": (
        "Channel: Autonomous Background Worker. No human is watching live; do not ask conversational "
        "questions unless genuinely blocked (use [[NEEDS_INPUT]] at line start)."
    ),
}


class PromptBuilder:
    """Assembles the system prompt from the kernel and the active Second Brain vault."""

    def __init__(
        self,
        prompts_dir: Path,
        vaults: VaultManager,
        skills: "SkillStore | None" = None,
        core_memory: "CoreMemoryManager | None" = None,
        characters: "CharacterManager | None" = None,
        settings: "SettingsStore | None" = None,
        integrations: "IntegrationService | None" = None,
    ) -> None:
        self._kernel_path = prompts_dir / "kernel.md"
        self._vaults = vaults
        self._skills = skills
        self._core_memory = core_memory
        self._characters = characters
        self._settings = settings
        self._integrations = integrations

    def set_integrations(self, integrations: "IntegrationService | None") -> None:
        """Set or update self-hosted integration engine service."""
        self._integrations = integrations

    def build(
        self,
        *,
        brain: str,
        provider: str,
        model: str,
        channel: str = "web",
        session_id: str = "",
        pinned_lang: str = "",
    ) -> str:
        sections: list[str] = []

        # 1. Kernel
        kernel = self._kernel_path.read_text(encoding="utf-8").strip()
        sections.append(kernel)

        # 2. Active runtime badge
        sections.append(
            "# === RUNTIME CONTEXT ===\n"
            f"- Active engine: `{provider}`\n"
            f"- Active model: `{model}`\n"
            f"- Active Second Brain: `{brain}`\n"
            + (f"- Current session id: `{session_id}`\n" if session_id else "")
        )

        # 2b. Core Memory (Always-in-context self-editing state in style of MemGPT/Letta)
        core_mem = ""
        if self._core_memory is not None:
            core_mem = self._core_memory.get_raw(brain).strip()
        else:
            try:
                core_mem = self._vaults.read_text(brain, "memory/CORE_MEMORY.md").strip()
            except OSError:
                core_mem = ""
        if core_mem:
            sections.append(
                "# === CORE MEMORY (Self-Editing Persistent State) ===\n"
                "The following Core Memory blocks represent persistent, verified knowledge about the owner and your operational persona. "
                "You have native self-editing capabilities: when the user mentions personal preferences, habits, technical stacks, or rules, "
                "call the `jarvis_remember` or `jarvis_forget` tool to keep this memory up-to-date across sessions.\n\n"
                f"{core_mem}"
            )

        # 2c. Brain Persona & Character Card (CHARACTER.md)
        char_block = ""
        if self._characters is not None:
            char_block = self._characters.render_prompt_block(brain).strip()
        else:
            try:
                char_text = self._vaults.read_text(brain, "memory/CHARACTER.md").strip()
                if char_text:
                    from app.brain.character import parse_character_markdown
                    char_obj = parse_character_markdown(char_text)
                    c_lines = [
                        f"# === BRAIN PERSONA & CHARACTER CARD ({char_obj.name}) ===",
                        f"- Role: {char_obj.role}",
                        f"- Communication Style: {char_obj.tone}",
                    ]
                    if char_obj.expertise:
                        c_lines.append(f"- Core Expertise: {', '.join(char_obj.expertise)}")
                    if char_obj.directives:
                        c_lines.append("- Operating Directives:")
                        for d in char_obj.directives:
                            c_lines.append(f"  * {d}")
                    if char_obj.bio:
                        c_lines.append(f"- Purpose: {char_obj.bio}")
                    char_block = "\n".join(c_lines)
            except OSError:
                char_block = ""
        if char_block:
            sections.append(char_block)

        # 3. Long-term memory index (MEMORY.md)
        try:
            memory_text = self._vaults.read_text(brain, "memory/MEMORY.md").strip()
        except OSError:
            memory_text = ""
        if memory_text:
            if len(memory_text) > MEMORY_MAX_CHARS:
                memory_text = memory_text[:MEMORY_MAX_CHARS] + "\n...[MEMORY.md truncated]..."
            sections.append(f"# === LONG-TERM MEMORY (memory/MEMORY.md) ===\n{memory_text}")

        # 3b. Compact Skill Index (each description <= 150 chars, single-line for local models)
        if self._skills is not None:
            skill_idx = self._skills.build_prompt_index(brain, compact=(provider in {"local-llama", "ollama-mac"}))
            if skill_idx:
                sections.append(f"# === AVAILABLE SKILLS ===\n{skill_idx}")

        # 3c. Connected user integrations & accounts (Composio — disabled unless explicitly enabled)
        if self._settings is not None and os.getenv("JARVIS_DISABLE_COMPOSIO", "").strip() != "1":
            try:
                cfg = self._settings.load()
                account_emails = cfg.get("composio_account_emails") or {}
                account_ids = cfg.get("composio_account_ids") or {}
                connected_apps = cfg.get("composio_connected_apps") or []
                if cfg.get("composio_enabled", False) and (account_emails or connected_apps or account_ids):
                    lines = ["# === CONNECTED USER ACCOUNTS & INTEGRATIONS ==="]
                    lines.append("The owner has connected and authorized the following external accounts via Composio:")
                    all_apps = set(connected_apps) | set(account_emails.keys()) | set(account_ids.keys())
                    for app in sorted(all_apps):
                        em = account_emails.get(app)
                        aid = account_ids.get(app)
                        details = []
                        if aid:
                            details.append(f"account_id: `{aid}`")
                        if em:
                            lbl = "email" if "@" in em else "user"
                            details.append(f"{lbl}: `{em}`")
                        details_str = f" ({', '.join(details)})" if details else ""
                        lines.append(f"- {app.upper()}: connected{details_str}")
                    lines.append(
                        "You can directly check emails, list unread messages, manage calendar, check GitHub repos/issues, or create posts using available tools.\n"
                        "IMPORTANT: Never ask the user for connected_account_id or say it is missing - Jarvis automatically injects and routes the connected account ID to your tool calls.\n"
                        "To check Gmail inbox or search emails, prefer `composio_gmail(action='list', query='in:inbox')` which returns full subjects, senders, dates, and snippets.\n"
                        "To delete Gmail messages safely (move to Trash), first get message IDs via `list`/`search` and then call `composio_gmail(action='trash', message_id='...')` or pass `message_ids=[...]` (use `permanent=True` only when the user explicitly asks to bypass Trash forever, which triggers confirmation and requires full mail.google.com OAuth scope).\n"
                        "To check GitHub repositories, issues, or PRs, call `composio_github(action='repos')` or `composio_github(action='issues', repo='owner/repo')`.\n"
                        "To manage Google Calendar events, use `composio_calendar(action='list')`, `composio_calendar(action='create', summary='...', start_time='...')`, or delete events via `composio_calendar(action='delete', event_id='...')` (or pass summary/query to find and delete).\n"
                        "To create, schedule, list, or delete Zoom meetings, use `composio_zoom`. When the user asks to delete a conference or cancel a meeting ('удали эту конференцию', 'удали встречу'), call `composio_zoom(action='delete', topic='...')` or pass `meeting_id` if known; by default it automatically deletes the meeting from Zoom, removes the corresponding event from Google Calendar, and cleans up the note in Obsidian. NEVER say there is a sync error without calling the tool.\n"
                        "For other connected services (Google Photos, Google Drive, Google Docs, Google Sheets, Slack, Stripe, Airtable, Cloudflare, WhatsApp, Notion, Hugging Face, eBay, Context7), call `composio_feed(platform='...')` or discover/run any tool via `composio_search(app='...')` + `composio_action(app='...', action_name='...', arguments={...})`.\n"
                        "IMPORTANT RESPONSE RULE: Always present the full, complete answer directly inside your chat message (including email subjects, senders, dates, summaries, or task results). Never reply with only a `.md` file path or bare message IDs."
                    )
                    sections.append("\n".join(lines))
            except Exception:
                pass

        # 3d. Self-Hosted Jarvis Integration Engine (OAuth 2.0 PKCE, Fernet AES)
        if self._integrations is not None:
            try:
                accs = self._integrations.list_accounts()
                connected_accs = [a for a in accs if a.get("status") == "connected"]
                if connected_accs:
                    lines = ["# === JARVIS INTEGRATION ENGINE (Self-Hosted Connections) ==="]
                    lines.append(
                        "The owner has connected the following direct self-hosted external accounts "
                        "(stored securely with Fernet AES encryption in the local Jarvis engine):"
                    )
                    for acc in connected_accs:
                        p_id = acc.get("provider_id", "")
                        acc_id = acc.get("id", "")
                        acc_name = acc.get("account_name", "")
                        acc_ident = acc.get("account_identifier", "")
                        lines.append(
                            f"- {p_id.upper()} ({acc_name}): connected (account_id: `{acc_id}`, identifier: `{acc_ident}`)"
                        )
                    lines.append(
                        "You can call self-hosted tools directly (e.g., `gmail_search_messages`, `gmail_create_draft`, "
                        "`calendar_list_events`, `calendar_create_event`, `slack_post_message`, `drive_list_files`, `drive_read_document`), "
                        "or use `integration_search_tools` and `integration_execute_tool` to dynamically discover and run actions.\n"
                        "Multi-account rule: if multiple accounts exist for the same service, supply `account_id` when targeted, "
                        "or omit it to automatically use the primary connected account.\n"
                        "Security: High-risk operations (sending emails, modifying calendar, posting messages) automatically pass "
                        "through Jarvis risk escalation and Human-in-the-Loop approval when required."
                    )
                    if any(a.get("provider_id") == "whatsapp" for a in connected_accs):
                        lines.append(
                            "WhatsApp: when the user asks to send text to a person by name, "
                            "call `whatsapp_send_message` with `recipient_name` and `text`, or discover it via "
                            "the native Integration Engine first. The tool resolves the saved contact; do not claim "
                            "there is no address book or ask for a number before checking. "
                            "If the lookup is ambiguous or suggests a correction, ask and wait; do not retry using "
                            "an inferred recipient. If Meta rejects a send, report that it was not sent and give "
                            "the tool's reason. Do not switch channels, retry, or send any alternative automatically."
                        )
                    sections.append("\n".join(lines))
            except Exception:
                pass

        # 4. Channel block
        ch_desc = _CHANNEL_INSTRUCTIONS.get(channel, _CHANNEL_INSTRUCTIONS["web"])
        sections.append(f"# === CURRENT CHANNEL ===\n{ch_desc}")

        # 5. Language & Linguistic Quality block
        active_lang = pinned_lang.strip()
        if not active_lang and self._settings is not None:
            try:
                active_lang = str(self._settings.load().get("language") or "").strip()
            except Exception:
                pass

        if not active_lang and core_mem:
            if "Language: Russian" in core_mem or "язык: русский" in core_mem.lower():
                active_lang = "Russian"

        if active_lang.lower() in ("ru", "russian", "русский"):
            lang_block = (
                "Основной язык общения: РУССКИЙ (Russian).\n"
                "- ВСЕГДА отвечай на безупречном, грамотном и естественном русском языке.\n"
                "- Строго соблюдай правила русской грамматики, орфографии и пунктуации: правильные падежи, окончания, согласование родов и времён.\n"
                "- Категорически избегай машинного дословного перевода и калек с английского (не используй 'это делает смысл', 'я являюсь', корявые неестественные фразы).\n"
                "- Чётко понимай русский контекст: если пользователь пишет 'эту встречу', 'удали то, что создал', 'последнюю запись' - определи контекст и сразу выполни действие через соответствующие инструменты, не требуя от пользователя технические ID.\n"
                "- Технические идентификаторы, пути к файлам, названия инструментов и код оставляй в оригинальном виде."
            )
        elif active_lang:
            lang_block = (
                f"Always reply in `{active_lang}` unless the user explicitly asks to switch.\n"
                "Maintain high grammatical precision, natural phrasing, and appropriate tone. "
                "Keep code, file paths, IDs, and tool names untranslated."
            )
        else:
            lang_block = (
                "Reply in the exact language the user wrote their latest message in.\n"
                "When communicating in Russian: write in flawless, natural, grammatically correct Russian with proper case inflections, syntax, and natural professional tone, avoiding literal translation calques from English.\n"
                "Keep code, file paths, IDs, and tool names untranslated."
            )
        sections.append(f"# === LANGUAGE ===\n{lang_block}")

        return "\n\n".join(sections)
