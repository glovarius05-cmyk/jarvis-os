"""Strict, local parsing of explicit media commands from final user turns."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

SERVICES = {
    "spotify": r"spotify|спотифай|спотифае|спотифи|spotifast",
    "youtube_music": r"youtube\s+music|ютуб\s+(?:мьюзик|музык[ауе])",
    "apple_music": r"apple\s+music|эпп?л\s+(?:мьюзик|музык[ауе])",
    "music_assistant": r"music\s+assistant|музик\s+ассистент",
}
PREFIX = r"^(?:джарвис|jarvis)[,\s]+"
TARGETS = r"\s+(?:на|on|na)\s+(mac(?:u)?|мак(?:е)?|android(?:zie)?|андроид(?:е)?|телефон(?:е)?|phone|telefonie)$"
PLAY = r"включи|поставь|проиграй|запусти|play|put on|odtwórz|włącz|puść"
FIND = r"найди|поищи|find|search(?: for)?|znajdź|wyszukaj"
NOUNS = r"(?:песню|трек|музыку|a song|a track|song|track|music|utwór|piosenkę|muzykę)"


@dataclass(frozen=True)
class MediaCommand:
    operation: str
    service: str
    query: str = ""
    target: str = ""
    volume: int | None = None


def parse_command(text: str, default: str) -> MediaCommand | None:
    if not text or len(text) > 400 or any(ord(c) < 32 for c in text) or ";" in text:
        return None
    clean = re.sub(PREFIX, "", " ".join(text.split()).strip(" ,.?!"), flags=re.I)
    if re.search(r"\b(?:and then|then play|и затем|а затем|затем включи|и включи|i wtedy|a następnie)\b", clean, re.I):
        return None
    target = ""
    suffix = re.search(TARGETS, clean, re.I)
    if suffix:
        target = "mac" if suffix.group(1).casefold().startswith(("mac", "мак")) else "android"
        clean = clean[:suffix.start()]
    service = ""
    for key, aliases in SERVICES.items():
        suffix = re.search(rf"\s+(?:через|в|на|via|through|using|in|on|przez|w|na)\s+(?:{aliases})$", clean, re.I)
        if suffix:
            service = key
            clean = clean[:suffix.start()]
            break
    verb = re.fullmatch(rf"({PLAY}|{FIND})\s+(.+)", clean, re.I)
    if verb:
        term = verb.group(2)
        if not service and re.search(r"\b(?:радио|radio)\b", term, re.I):
            return None  # Existing deterministic radio route remains authoritative.
        typed = re.fullmatch(rf"{NOUNS}(?:\s+(.+))?", term, re.I)
        if not service and not typed:
            return None
        if not service and default not in SERVICES:
            return None
        query = (typed.group(1) or "") if typed else term
        if len(query) > 120 or re.match(r"^(?:how|what|why|как|почему|что|jak|dlaczego)\b", query, re.I):
            return None
        operation = "search" if re.fullmatch(FIND, verb.group(1), re.I) else "play"
        if operation == "search" and not query:
            return None
        return MediaCommand(operation, service or default, query, target)
    controls = {
        "pause": r"пауза|поставь на паузу|поставь музыку на паузу|pause music|pause|wstrzymaj muzykę|pauza",
        "next": r"следующий трек|следующая песня|next track|next song|następny utwór",
        "previous": r"предыдущий трек|предыдущая песня|previous track|previous song|poprzedni utwór",
        "play": r"продолжи музыку|возобнови воспроизведение|resume music|resume playback|wznów muzykę|wznów odtwarzanie",
        "transfer": r"перенеси воспроизведение|переключи воспроизведение|transfer playback|move playback|przenieś odtwarzanie",
    }
    for op, pattern in controls.items():
        if re.fullmatch(pattern, clean, re.I):
            return MediaCommand(op, service or default, target=target)
    vol = re.fullmatch(r"(?:громкость|volume|głośność)\s+(?:на |to )?(\d{1,3})\s*%?", clean, re.I)
    if vol and int(vol.group(1)) <= 100:
        return MediaCommand("volume", service or default, target=target, volume=int(vol.group(1)))
    return None


def select_device(devices, target, saved_id):
    eligible = [d for d in devices if isinstance(d, dict) and isinstance(d.get("id"), str) and d["id"]
                and not d.get("is_restricted")]
    if target:
        aliases = (r"\bmac(?:book|os|intosh)?\b|\bspotifast\b" if target == "mac" else r"\bandroid\b")
        matching = [d for d in eligible if d.get("platform") == target
                    or re.search(aliases, str(d.get("name", "")), re.I)]
        return matching[0] if len(matching) == 1 else None
    return next((d for d in eligible if d["id"] == saved_id), None) if saved_id else (
        eligible[0] if len(eligible) == 1 else None
    )


def _norm(value):
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def select_track(tracks, query):
    items = [t for t in tracks if isinstance(t, dict) and isinstance(t.get("id"), str)
             and isinstance(t.get("title"), str)]
    q = _norm(query)
    exact = [t for t in items if q in {_norm(t["title"]),
             _norm(t["title"] + " " + str(t.get("artist") or "")),
             _norm(str(t.get("artist") or "") + " " + t["title"])}]
    if not exact:
        return None
    # Multiple releases of the same titled track by the same artist: retain Spotify's ordering.
    identities = {(_norm(t["title"]), _norm(str(t.get("artist") or ""))) for t in exact}
    if len(identities) == 1:
        return exact[0]
    return None


SPOTIFY_LINK_TOOL = "jarvis_spotify_search_link"

_SPOTIFY_SEARCH_SUFFIX = re.compile(
    rf"(?P<query>.+?)\s*,?\s+(?:(?:в|на|через|in|on|via|w|na|przez)\s+)?(?:{SERVICES['spotify']})$",
    re.I,
)
_SPOTIFY_SEARCH_FRONT = re.compile(
    rf"(?:(?:в|на|in|on|w|na)\s+)?(?:{SERVICES['spotify']})(?:\s*[:—-]\s*|\s+)(?P<query>.+)$",
    re.I,
)
_SPOTIFY_SEARCH_VERB = re.compile(rf"^(?:{FIND})(?:\s+мне)?[,\s]+", re.I)
_SPOTIFY_FILLER = re.compile(r"^(?:пожалуйста|please|proszę)[,\s]+", re.I)
_SPOTIFY_SONG_NOUN = re.compile(rf"^{NOUNS}\s+", re.I)
_SPOTIFY_COMPOUND = re.compile(
    r"\b(?:и затем|а затем|затем|и (?:включи|открой|отправь|позвони)|and then|then (?:play|open|send)|"
    r"and (?:play|open|send|call)|a następnie|i (?:włącz|otwórz|wyślij))\b", re.I,
)
_SPOTIFY_COPY = {
    "ru": ("Открыть поиск в Spotify", "Вот ссылка на поиск в Spotify."),
    "en": ("Open Spotify search", "Here's the Spotify search link."),
    "pl": ("Otwórz wyszukiwanie w Spotify", "Oto link do wyszukiwania w Spotify."),
}


def spotify_search_link(query, language=""):
    """Generate an ordinary user-clicked search URL; no API access or playback."""
    from urllib.parse import quote

    if not isinstance(query, str) or any(ord(c) < 32 for c in query) or ";" in query:
        return None
    query = " ".join(query.split()).strip(" ,.?!«»“”\"'")
    if not query or len(query) > 120 or not re.search(r"\w", query) or _SPOTIFY_COMPOUND.search(query):
        return None
    # Common recognition variants of the requested track, without fuzzy substitution.
    if query.casefold() in {"гет лаки", "гэт лаки", "гет лакки"}:
        query = "Get Lucky"
    try:
        url = "https://open.spotify.com/search/" + quote(query, safe="")
    except UnicodeError:
        return None
    label, message = _SPOTIFY_COPY.get(language, _SPOTIFY_COPY["ru"])
    return {"open_url": url, "label": label, "message": message}


def explicit_spotify_search_link(text, language=""):
    if not text or len(text) > 400 or any(ord(c) < 32 for c in text) or ";" in text:
        return None
    clean = re.sub(PREFIX, "", text.strip(" ,.?!"), flags=re.I)
    clean = _SPOTIFY_FILLER.sub("", clean, count=1)
    verb = _SPOTIFY_SEARCH_VERB.match(clean)
    if not verb or _SPOTIFY_COMPOUND.search(clean):
        return None
    term = _SPOTIFY_FILLER.sub("", clean[verb.end():], count=1)
    term = re.sub(rf"^(?:э+|эм+|uh|um)[,\s]+(?={NOUNS}\s)", "", term, flags=re.I)
    term = _SPOTIFY_SONG_NOUN.sub("", term, count=1)
    match = _SPOTIFY_SEARCH_SUFFIX.fullmatch(term) or _SPOTIFY_SEARCH_FRONT.fullmatch(term)
    return spotify_search_link(match.group("query"), language) if match else None
