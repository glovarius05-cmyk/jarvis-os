"""Fail-closed boundary for providers configured for public text only."""

from __future__ import annotations

import re

PUBLIC_TEXT_PROVIDERS = frozenset({"openrouter", "dashscope"})
NVIDIA_CONSENSUS_MODELS = frozenset({
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
})
PUBLIC_TEXT_ONLY_PROMPT = (
    "You are Jarvis in public-text-only mode. Reply in the user's language. "
    "You have no access to files, previous messages, accounts, tools or private context. "
    "Do not claim to have read data or performed an action."
)
PUBLIC_TEXT_REQUIRED = (
    "Этот провайдер принимает только обычный текст из чата, без истории, вложений и интеграций. "
    "Откройте обновлённый чат или выберите другую модель."
)
PUBLIC_TEXT_CONSENSUS = (
    "В Консенсусе из OpenRouter доступны только две модели NVIDIA в текстовом режиме. "
    "В Дебатах OpenRouter не поддерживается; Qwen (DashScope) не поддерживается в обоих режимах: "
    "этим провайдерам разрешён только обычный текст из чата."
)

# Reject inline attachment envelopes still produced by older clients, even
# if an application accidentally marks such a request as public text.
_ATTACHMENT = re.compile(
    r"(?im)^\s*(?:---\s*Прикрепл[её]нный файл:|\[(?:Файл|Вложение)\s+[^\n]+\]|"
    r"\[Сохранено в Second Brain:)|/api/brain/raw\?|\buploads/\d{4}-\d{2}-\d{2}/"
)


def is_public_text_provider(provider: str) -> bool:
    return provider.strip().lower() in PUBLIC_TEXT_PROVIDERS


def is_nvidia_consensus_target(provider: str, model: str) -> bool:
    return provider == "openrouter" and model in NVIDIA_CONSENSUS_MODELS


def valid_public_text(text: object) -> bool:
    return isinstance(text, str) and bool(text.strip()) and not _ATTACHMENT.search(text)
