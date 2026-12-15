"""Read only a versioned, direct child of the active Personal notes folder."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Iterator

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.brain.vault import PERSONAL_NOTES_DIR, validate_brain_name

if TYPE_CHECKING:
    from app.container import AppContainer


MAX_SOURCE_BYTES = 512 * 1024
STALE = "Заметка изменилась. Откройте её заново и проверьте фрагмент."


class Source(BaseModel):
    """Bind each request to the exact saved revision and library on screen."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    brain: str = Field(min_length=1, max_length=64)
    path: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")


def active_brain(container: AppContainer, brain: str | None) -> str:
    active = container.settings.load_public()["active_brain"]
    if brain is not None and brain != active:
        raise HTTPException(409, "Изменилась активная библиотека. Откройте заметку заново.")
    try:
        if validate_brain_name(active) != active:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Некорректная библиотека.") from None
    return active


def valid_name(name: str) -> bool:
    return bool(
        re.fullmatch(r'[^.<>:"/\\|?*\x00-\x1F\x7f][^<>:"/\\|?*\x00-\x1F\x7f]*\.(?:md|markdown)', name, re.I)
        and name == name.strip()
    )


@contextmanager
def note_directory(container: AppContainer, brain: str) -> Iterator[int]:
    """Open one component at a time, never following a redirected directory."""
    with ExitStack() as stack:
        fd = None
        for part in (container.vaults.brains_dir, brain, *PERSONAL_NOTES_DIR.split("/")):
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


def read_source(directory: int, name: str) -> tuple[str, str]:
    if not valid_name(name):
        raise HTTPException(400, "Выберите сохранённую личную заметку Markdown.")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise HTTPException(400, "Источник не является обычной заметкой.")
        data = stream.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise HTTPException(413, "Для этой операции заметка должна быть не больше 512 КБ.")
    try:
        return data.decode("utf-8"), hashlib.sha256(data).hexdigest()
    except UnicodeDecodeError:
        raise HTTPException(400, "Заметка должна быть в кодировке UTF-8.") from None


def verified_note(container: AppContainer, brain: str | None, path: str, sha256: str) -> tuple[str, str]:
    active = active_brain(container, brain)
    if not path.startswith(f"{PERSONAL_NOTES_DIR}/") or not re.fullmatch("[a-f0-9]{64}", sha256):
        raise HTTPException(400, "Откройте актуальную версию личной заметки.")
    try:
        with note_directory(container, active) as directory:
            content, actual = read_source(directory, path.removeprefix(f"{PERSONAL_NOTES_DIR}/"))
    except FileNotFoundError:
        raise HTTPException(404, "Заметка не найдена.") from None
    except (ValueError, OSError):
        raise HTTPException(400, "Не удалось безопасно открыть заметку.") from None
    if actual != sha256:
        raise HTTPException(409, STALE)
    return active, content
