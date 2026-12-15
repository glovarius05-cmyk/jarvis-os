"""Owner-only photo markers. Keep sanitized PNG data in state, never in a synced vault."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sqlite3
import stat
import struct
import unicodedata
import zlib
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import HTTPException

PNG_PREFIX = "data:image/png;base64,"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PNG = 4 * 1024 * 1024
MAX_DATA_URL = len(PNG_PREFIX) + 4 * ((MAX_PNG + 2) // 3)
MAX_MARKERS = 512
MAX_STORAGE = 128 * 1024 * 1024
DB_FILENAME = "personal_photos.sqlite3"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _canonical_png(blob: bytes) -> bytes:
    """Accept only canvas-style, 8-bit, noninterlaced RGB(A). Drop all ancillary chunks.

    No native image decoders, unbounded inflation or raw file passthrough. For this
    subset the decompressed image has exactly one bounded, filtered row per scanline.
    """
    if len(blob) > MAX_PNG or not blob.startswith(PNG_MAGIC):
        raise ValueError
    offset = len(PNG_MAGIC)
    compressed = bytearray()
    header = b""
    final = False
    for _ in range(1024):
        n, kind = struct.unpack_from(">I4s", blob, offset)
        start, end = offset + 8, offset + 8 + n
        if end + 4 > len(blob) or not re.fullmatch(rb"[A-Za-z]{2}[A-Z][A-Za-z]", kind):
            raise ValueError
        data = blob[start:end]
        if zlib.crc32(kind + data) != struct.unpack_from(">I", blob, end)[0]:
            raise ValueError
        offset = end + 4
        if not header:
            if kind != b"IHDR" or n != 13:
                raise ValueError
            width, height, bits, mode, compression, filtering, interlace = struct.unpack(">IIBBBBB", data)
            if (not 1 <= width <= 1600 or not 1 <= height <= 1600 or bits != 8 or mode not in (2, 6)
                    or compression or filtering or interlace):
                raise ValueError
            stride = 1 + width * (3 if mode == 2 else 4)
            header = data
        elif kind == b"IDAT" and not final:
            compressed.extend(data)
        elif kind == b"IEND":
            if n or not compressed or offset != len(blob):
                raise ValueError
            break
        elif kind[0:1].islower() and kind not in (b"acTL", b"fcTL", b"fdAT", b"tRNS"):
            # Includes EXIF, text, timestamps, profiles, and private metadata.
            final = bool(compressed)
        else:
            raise ValueError
    else:
        raise ValueError
    inflater = zlib.decompressobj()
    pixels = inflater.decompress(compressed, stride * height + 1)
    if (len(pixels) != stride * height or not inflater.eof or inflater.unused_data
            or inflater.unconsumed_tail or max(pixels[::stride]) > 4):
        raise ValueError
    result = PNG_MAGIC + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(pixels)) + _chunk(b"IEND", b"")
    if len(result) > MAX_PNG:
        raise ValueError
    return result


def sanitized_image(image: str) -> bytes:
    if len(image) > MAX_DATA_URL:
        raise HTTPException(413, "Снимок после обработки должен быть не больше 4 МБ.")
    try:
        if not image.startswith(PNG_PREFIX):
            raise ValueError
        return _canonical_png(base64.b64decode(image[len(PNG_PREFIX):], validate=True))
    except (ValueError, binascii.Error, struct.error, zlib.error):
        raise HTTPException(400, "Нужен корректный снимок PNG не более 1600 × 1600 пикселей и 4 МБ.") from None


@contextmanager
def _storage(state: Path):
    path = state / DB_FILENAME
    try:
        # Backups include SQLite databases at the root of state. Avoid public file permissions.
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("Invalid photo store")
            if info.st_mode & 0o077:  # Restored SQLite files may inherit a permissive umask.
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS markers (
                id TEXT PRIMARY KEY, brain TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
                label TEXT NOT NULL, x REAL NOT NULL, y REAL NOT NULL, image BLOB NOT NULL)""")
            yield db
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "Локальное хранилище фото недоступно. Проверьте свободное место.") from None


def _marker(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "label": row["label"], "x": row["x"], "y": row["y"],
        "source": {key: row[key] for key in ("brain", "path", "sha256")},
    }


def save_marker(state: Path, source: dict, image: str, label: str, x: float, y: float) -> dict:
    label = " ".join(label.split())
    if not _terms(label) or any(unicodedata.category(char).startswith("C") for char in label):
        raise HTTPException(400, "Дайте отметке отличимую подпись, например «Щит в прихожей».")
    png = sanitized_image(image)
    values = (source["brain"], source["path"], source["sha256"], label, x, y)
    key = hashlib.sha256(json.dumps(values).encode() + png).hexdigest()
    with _storage(state) as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM markers WHERE id = ?", (key,)).fetchone():
            count, size = db.execute("SELECT count(*), coalesce(sum(length(image)),0) FROM markers").fetchone()
            if count >= MAX_MARKERS or size + len(png) > MAX_STORAGE:
                raise HTTPException(413, "Достигнут лимит локального хранилища фото. Новая отметка не сохранена.")
            db.execute("INSERT INTO markers VALUES(?,?,?,?,?,?,?,?)", (key, *values, png))
    return {"id": key, "source": source, "label": label, "x": x, "y": y}


# A transcript is a local query, not a prompt or a command to execute. Require all
# meaningful words to match whole words. Only an explicit choice resolves a tie.
_COMMAND = {
    "покажи", "открой", "найди", "пожалуйста", "мне", "где", "на", "в", "фото", "фотографии",
    "фотографию", "снимок", "снимке", "метка", "метку", "отметка", "отметку", "точку", "с", "подписью",
    "установить", "поставить", "расположен", "находится", "стоит", "покажите", "откройте",
    "джарвис", "jarvis", "open", "show", "find", "photo", "marker", "the", "on", "please",
}


def _terms(text: str) -> set[str]:
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return set(re.findall(r"[^\W_]+", text)) - _COMMAND


def search(state: Path, brain: str, query: str) -> list[dict]:
    terms = _terms(query)
    if not terms:
        return []
    with _storage(state) as db:
        rows = db.execute(
            "SELECT id,brain,path,sha256,label,x,y FROM markers WHERE brain=? ORDER BY rowid DESC", (brain,)
        )
        return [_marker(row) for row in rows if terms <= _terms(row["label"])]


def load_photo(state: Path, brain: str, key: str) -> tuple[dict, bytes]:
    with _storage(state) as db:
        row = db.execute("SELECT * FROM markers WHERE brain=? AND id=?", (brain, key)).fetchone()
    if not row:
        raise HTTPException(404, "Отметка не найдена в этой библиотеке.")
    return _marker(row), row["image"]
