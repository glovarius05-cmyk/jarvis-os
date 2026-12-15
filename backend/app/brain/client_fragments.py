"""Build an explicit client-safe plain-text selection; never render/export Markdown."""
from __future__ import annotations

import hashlib
import re
import unicodedata

from fastapi import HTTPException

# This is a restrictive subset, not an attempt to turn arbitrary rich Markdown
# into public prose. Omit the whole ambiguous line; never retain link aliases,
# filenames, attachment alt text, front matter, embedded fields, or comments.
_PRIVATE = re.compile(
    r"(?<![^\W_])(?:внутренн\w*|лично\w*|приватн\w*|служебн\w*|секрет\w*|закупочн\w*|себестоимост\w*|"
    r"маржа|конфиденциальн\w*|не\s+(?:для\s+клиента|показывать|публиковать|отправлять)|для\s+(?:себя|команды)|"
    r"internal|private|secret|confidential|metadata|password|token|do\s+not\s+(?:export|share))"
    r"(?![^\W_])", re.I,
)
_NOT_PLAIN = re.compile(r"[][<>/#@{}\\^|=:_*~`%&]|[^\W_]\.[^\W\d_]|(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)")
_BLOCK = re.compile(r"^(?:>\s*|(?:[-+*]|\d+[.)])\s+)*(`{3,}|~{3,})(.*)$")
_MARKUP = re.compile(r"<!--|-->|%%|[\[\]]|<(/?)([a-z][a-z0-9-]*)\b(?:[^<>]*>)?")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class Excluded:
    """Track non-prose blocks across lines; malformed/unclosed regions stay hidden."""

    def __init__(self):
        self.fence = ""
        self.comments: list[str] = []
        self.html: list[str] = []
        self.brackets = 0

    @property
    def inside(self) -> bool:
        return bool(self.fence or self.comments or self.html or self.brackets)

    def skip(self, line: str) -> bool:
        if self.fence in ("---", "+++"):
            if line == self.fence or (self.fence == "---" and line == "..."):
                self.fence = ""
            return True
        code = _BLOCK.match(line)
        if self.fence:
            if code and code[1].startswith(self.fence) and not code[2].strip():
                self.fence = ""
            return True
        hidden = self.inside
        if not hidden and (code or line in {"---", "+++"}):
            self.fence = code[1] if code else line
            return True
        for match in _MARKUP.finditer(line):
            token = match[0]
            hidden = True
            if self.comments and token == self.comments[-1]:
                self.comments.pop()
            elif token == "<!--":
                self.comments.append("-->")
            elif self.comments:
                continue
            elif token == "%%":
                self.comments.append(token)
            elif token == "[":
                self.brackets += 1
            elif token == "]":
                self.brackets = max(0, self.brackets - 1)
            elif match[2]:
                if match[1]:
                    if self.html and self.html[-1] == match[2]:
                        self.html.pop()
                elif match[2] not in _VOID and not token.endswith("/>"):
                    self.html.append(match[2])
        return hidden


def _plain_lines(text: str):
    excluded = Excluded()
    private_level = 0
    for line_no, raw in enumerate(text.lstrip("\ufeff").splitlines()):
        line = raw.strip()
        normalized = unicodedata.normalize("NFKC", line).casefold()
        if not line:
            continue
        was_inside = excluded.inside
        hidden = excluded.skip(normalized)
        if was_inside:
            continue
        heading = re.match(r"^(#{1,6})(?:\s|$)", normalized)
        internal = _PRIVATE.search(normalized)
        if heading and (not hidden or internal):
            level = len(heading[1])
            if not private_level or level <= private_level:
                private_level = level if internal else 0
            continue
        if hidden:
            continue
        if internal:
            bare_heading = not (normalized[:internal.start()] + normalized[internal.end():]).strip(" .:-*")
            if normalized.endswith(":") or bare_heading:
                private_level = private_level or 6
            continue
        if private_level or raw.startswith(("    ", "\t")) or len(line) > 1000:
            continue
        plain = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line).strip()
        check = unicodedata.normalize("NFKC", plain).replace("。", ".")
        # Keep ordinary appointment times and discounts, not URI schemes or encoded URLs.
        check = re.sub(r"(?<!\w)(?:[01]?\d|2[0-3]):[0-5]\d(?!\w)", "TIME", check)
        check = re.sub(r"(?<=\d)%(?=$|[\s.,!?])", "", check)
        if (not re.search(r"[^\W_]", check) or _NOT_PLAIN.search(check)
                or any(unicodedata.category(c).startswith("C") for c in plain)):
            continue
        yield line_no, plain


def fragments(text: str, source_sha: str) -> list[dict[str, str]]:
    candidates = []
    for line_no, plain in _plain_lines(text):
        if len(candidates) >= 1000:
            raise HTTPException(413, "Для клиентской выписки выберите заметку до 1000 строк текста.")
        # Identical lines remain independently selectable, bound to the current saved content.
        key = hashlib.sha256(f"{source_sha}:{line_no}".encode()).hexdigest()
        candidates.append({"id": key, "text": plain})
    return candidates


def selection(text: str, source_sha: str, ids: list[str]) -> tuple[str, str]:
    wanted = set(ids)
    lines = [part["text"] for part in fragments(text, source_sha) if part["id"] in wanted]
    if not lines or len(lines) != len(ids):
        raise HTTPException(409, "Список фрагментов изменился. Выберите строки заново.")
    preview = "\n".join(lines)
    return preview, hashlib.sha256(preview.encode("utf-8")).hexdigest()
