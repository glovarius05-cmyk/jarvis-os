"""Validate the per-turn language independently of user content."""
from __future__ import annotations

_INSTRUCTIONS = {
    "ru": "Выбран русский язык. Отвечай пользователю на русском, в том числе на короткие приветствия, независимо от языка истории разговора. Другие языки используй только для цитат, названий и примеров по просьбе пользователя.",
    "en": "English is selected. Reply to the user in English, including brief greetings, regardless of the language used in earlier turns. Use other languages only for quotations, names, or requested examples.",
    "pl": "Wybrano język polski. Odpowiadaj użytkownikowi po polsku, również na krótkie powitania, niezależnie od języka wcześniejszej rozmowy. Innych języków używaj tylko w cytatach, nazwach lub przykładach, o które prosi użytkownik.",
}

_VOICES = {
    "ru": ("ru-RU-DmitryNeural", "ru-RU-SvetlanaNeural"),
    "en": ("en-US-GuyNeural", "en-US-JennyNeural"),
    "pl": ("pl-PL-MarekNeural", "pl-PL-ZofiaNeural"),
}


def reply_instruction(language: str) -> str:
    return _INSTRUCTIONS.get(language, "")


def localized_voices(language: str, edge_voice: str) -> tuple[str, str]:
    """Return the chosen same-language voice and a same-language fallback."""
    pair = _VOICES.get(language)
    if not pair:
        return edge_voice, ""
    male, female = pair
    preferred = edge_voice if edge_voice.lower().startswith(f"{language}-") else (
        female if any(name in edge_voice.lower() for name in ("svetlana", "jenny", "zofia")) else male
    )
    return preferred, male if preferred == female else female
