"""Obsidian note metadata for the local personal feed."""
from __future__ import annotations

import re
import unicodedata

import yaml

_INLINE_EXCLUDED = re.compile(
    r"<!--.*?(?:-->|\Z)|(?P<tick>\x60+)(?!\x60)[^\n]*?(?P=tick)(?!\x60)|!?\[\[[^\]\n]*\]\]|"
    r"!?\[[^\]\n]*\]\([^\n)]*\)|<[^>\n]*>|(?:https?://|www\.)\S+",
    re.DOTALL,
)
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")


def split_note(text: str) -> tuple[str, str]:
    lines = text.lstrip("\ufeff").splitlines(keepends=True)
    if lines and lines[0].rstrip("\r\n") == "---":
        for i, line in enumerate(lines[1:], 1):
            if line.rstrip("\r\n") in {"---", "..."}:
                return "".join(lines[1:i]), "".join(lines[i + 1:])
    return "", text


def normalized(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _tag_char(char: str) -> bool:
    return char in "_-/" or unicodedata.category(char)[:1] in {"L", "M", "N"} or unicodedata.category(char) == "So"


def normalized_tag(value: str) -> str:
    tag = normalized(value.strip().removeprefix("#"))
    if (not tag or len(tag) > 128 or any(not _tag_char(c) for c in tag)
            or not all(tag.split("/")) or not any(not c.isdecimal() and c != "/" for c in tag)):
        return ""
    return tag


def note_tags(frontmatter: str, body: str) -> list[str]:
    tags: dict[str, str] = {}

    def add(value: str) -> None:
        key = normalized_tag(value)
        if key:
            tags.setdefault(key, value.strip().removeprefix("#"))

    if frontmatter and len(frontmatter) <= 8192:
        try:
            data = yaml.load(frontmatter, Loader=yaml.BaseLoader)
            values = data.get("tags") if isinstance(data, dict) else None
            for value in values if isinstance(values, list) else []:
                if isinstance(value, str):
                    add(value)
        except (yaml.YAMLError, RecursionError):
            pass

    visible = visible_markdown_lines(body)
    plain = _INLINE_EXCLUDED.sub(" ", "\n".join(visible))
    for match in re.finditer(r"#", plain):
        start = match.start()
        if start and (_tag_char(plain[start - 1]) or plain[start - 1] in "#\\"):
            continue
        end = start + 1
        while end < len(plain) and _tag_char(plain[end]):
            end += 1
        if end > start + 1:
            add(plain[start + 1:end])
    return list(tags.values())


def visible_markdown_lines(body: str, *, keep_indented: bool = False) -> list[str]:
    # Ignore fenced code, then remove inline code, links and URLs before scanning.
    visible = []
    fence = ""
    for line in body.splitlines():
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not line[marker.end():].strip():
                fence = ""
            continue
        if marker:
            fence = marker[1]
        elif keep_indented or not line.startswith(("    ", "\t")):
            visible.append(line)
    return visible


def has_open_checklist(body: str) -> bool:
    without_comments = re.sub(r"<!--.*?(?:-->|\Z)", "", body, flags=re.S)
    return any(re.match(r"^\s*(?:[-+*]|\d+[.)])[ \t]+\[[ \t]\](?:[ \t]|$)", line)
               for line in visible_markdown_lines(without_comments, keep_indented=True))
