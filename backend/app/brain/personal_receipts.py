"""Local receipt OCR drafts and an atomic single-owner expense ledger."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import time
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from pydantic import Field, StrictBool

from app.brain import personal_documents
from app.brain.voice_rows import CURRENCIES, Fields, StrictBody, validate_fields

MAX_BYTES = 8 * 1024 * 1024
MAX_BASE64 = 4 * ((MAX_BYTES + 2) // 3)
_DATE = re.compile(r"(?<!\d)(?:[0-9]{2}\.[0-9]{2}\.[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})(?!\d)")
_CODE = re.compile(r"(?<![^\W\d])(?:" + "|".join(sorted(CURRENCIES)) + r")(?!\w)", re.I)
_TOTAL = re.compile(r"^(?:итого|к оплате|сумма чека|total|amount due|razem|suma)\b\s*[:=]?\s*", re.I)
_VENDOR = re.compile(r"^(?:магазин|продавец|поставщик|store|merchant|sprzedawca)\b\s*:?\s*(.*)$", re.I)
_NUMBER = re.compile(r"^(?:чек|receipt|paragon)\s*(?:№|n[ºo°]\.?|#|:)?\s*([a-z0-9-]{2,48})$", re.I)
_FIELDS = ("merchant", "date", "amount", "currency")
_DRAFT_TTL = 30 * 60


class ReceiptImage(StrictBody):
    image_base64: str


class Confirmation(StrictBody):
    receipt_id: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    merchant: str = Field(max_length=500)
    date: str = Field(max_length=64)
    amount: str = Field(max_length=64)
    currency: str = Field(max_length=32)
    confirmed: StrictBool


class Expired(Exception):
    pass


def _decode(image: ReceiptImage) -> bytes:
    encoded = image.image_base64
    if encoded.startswith(("data:image/png;base64,", "data:image/jpeg;base64,")):
        encoded = encoded.partition(",")[2]
    if len(encoded) > MAX_BASE64:
        raise personal_documents.InvalidImage
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise personal_documents.InvalidImage from None
    if len(raw) > MAX_BYTES or not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise personal_documents.InvalidImage
    return raw


def _checked(fields: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    errors, normalized = validate_fields(Fields(
        client=fields["merchant"], date=fields["date"], amount=fields["amount"], currency=fields["currency"],
    ))
    if "client" in errors:
        errors.pop("client")
        errors["merchant"] = "Укажите продавца (до 120 знаков в одну строку)."
    if errors:
        return errors, {}
    return {}, {
        "merchant": normalized["client"], "date": normalized["date"],
        "amount": f'{Decimal(normalized["amount"]):.2f}', "currency": normalized["currency"],
    }


def read_lines(lines: list[dict]) -> tuple[dict, str]:
    """Never treat the largest number, change or subtotal as the final amount."""
    candidates: dict[str, dict[str, float]] = {key: {} for key in _FIELDS}
    numbers: set[str] = set()

    def add(field: str, value: str, confidence: float) -> None:
        if value:
            candidates[field][value] = max(candidates[field].get(value, 0), confidence)

    for line in lines:
        text = " ".join(line["text"].split())
        score = line["confidence"]
        if shop := _VENDOR.fullmatch(text):
            add("merchant", shop[1], score)
        if score >= 0.75 and (number := _NUMBER.fullmatch(text)):
            numbers.add(number[1].upper())
        for day in _DATE.findall(text):
            add("date", day, score)
        for code in _CODE.findall(text):
            add("currency", code.upper(), score)
        if total := _TOTAL.match(text):
            value = _CODE.sub("", text[total.end():]).strip()
            add("amount", value if len(value) <= 64 else "", score)
    if lines and not candidates["merchant"]:
        first = lines[0]["text"].strip()
        if not (_NUMBER.fullmatch(first) or _DATE.search(first) or _TOTAL.match(first)):
            add("merchant", first, 0)
    # Conflicting dates/totals/currencies are deliberately blank for manual entry.
    fields = {key: next(iter(values)) if len(values) == 1 else "" for key, values in candidates.items()}
    if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", fields["date"]):
        try:
            fields["date"] = datetime.strptime(fields["date"], "%d.%m.%Y").date().isoformat()
        except ValueError:
            pass  # Shared validator will mark impossible dates for review.
    errors, normalized = _checked(fields)
    if "date" in errors:
        fields["date"] = ""  # An HTML date field cannot show invalid or ambiguous dates.
    uncertain = [key for key, values in candidates.items()
                 if key in errors or len(values) != 1 or max(values.values()) < 0.75]
    issues = list(errors.values())
    if any(len(values) > 1 for values in candidates.values()):
        issues.insert(0, "На чеке несколько вариантов значения. Сверьте выделенные поля.")
    number = next(iter(numbers)) if len(numbers) == 1 else ""
    return {**(normalized or fields), "uncertain": uncertain, "issues": issues}, number


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _signature(values: dict) -> str:
    shop = " ".join(unicodedata.normalize("NFKC", values["merchant"]).casefold().split())
    return _hash(json.dumps([shop, values["date"], values["amount"], values["currency"]]))


@contextmanager
def _db(state: Path):
    """Reserve and commit inside one transaction, including across processes."""
    path = state / "personal_expenses.sqlite3"
    # Open only a private, regular single-link file in the server's own state.
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600))
    except FileExistsError:
        pass  # Avoid opening and closing a live DB outside SQLite; that releases POSIX locks.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid():
        raise PermissionError
    if stat.S_IMODE(info.st_mode) != 0o600:
        os.chmod(path, 0o600, follow_symlinks=False)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS expenses (
            expense_id TEXT PRIMARY KEY, image_hash TEXT UNIQUE NOT NULL, signature TEXT NOT NULL,
            number_hash TEXT NOT NULL, merchant TEXT NOT NULL, date TEXT NOT NULL,
            amount TEXT NOT NULL, currency TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS matching_expenses ON expenses(signature)")
        # The unconfirmed preview stores only a ticket hash and opaque fingerprints,
        # never the image, OCR text, merchant, amount or an expense record.
        db.execute("""CREATE TABLE IF NOT EXISTS previews (
            ticket TEXT PRIMARY KEY, image_hash TEXT NOT NULL, number_hash TEXT NOT NULL,
            matched_id TEXT, expires REAL NOT NULL)""")
        yield db


def _existing(db: sqlite3.Connection, image_hash: str, values: dict, number_hash: str) -> str | None:
    exact = db.execute("SELECT expense_id FROM expenses WHERE image_hash=?", (image_hash,)).fetchone()
    if exact or not values:
        return exact[0] if exact else None
    # Equivalent re-encoded photos match by normalized fields. Distinct fiscal
    # numbers from the same shop are not duplicates merely because the total matches.
    match = db.execute(
        """SELECT expense_id FROM expenses
           WHERE signature=? AND (number_hash=? OR number_hash='' OR ?='') LIMIT 1""",
        (_signature(values), number_hash, number_hash),
    ).fetchone()
    return match[0] if match else None


def preview(state: Path, body: ReceiptImage) -> dict:
    raw = _decode(body)
    fields, number = read_lines(personal_documents.recognize(raw))
    image_hash = hashlib.sha256(raw).hexdigest()
    number_hash = _hash(number) if number else ""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _db(state) as db:
        db.execute("DELETE FROM previews WHERE expires<=?", (now,))
        existing = _existing(db, image_hash, {} if fields["issues"] else fields, number_hash)
        db.execute("INSERT INTO previews VALUES (?, ?, ?, ?, ?)",
                   (_hash(token), image_hash, number_hash, existing, now + _DRAFT_TTL))
    return {**fields, "duplicate": bool(existing), "receipt_id": token}


def confirm(state: Path, body: Confirmation) -> dict:
    if not body.confirmed:
        raise ValueError("Подтвердите проверку полей перед записью.")
    errors, values = _checked(body.model_dump())
    if errors:
        raise ValueError(" ".join(errors.values()))
    ticket = _hash(body.receipt_id)
    with _db(state) as db:
        row = db.execute("SELECT * FROM previews WHERE ticket=? AND expires>?", (ticket, time.time())).fetchone()
        if row is None:
            raise Expired
        existing = row["matched_id"] or _existing(db, row["image_hash"], values, row["number_hash"])
        expense_id = existing or secrets.token_hex(16)
        if not existing:
            db.execute(
                "INSERT INTO expenses VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (expense_id, row["image_hash"], _signature(values), row["number_hash"],
                 values["merchant"], values["date"], values["amount"], values["currency"]),
            )
        db.execute("UPDATE previews SET matched_id=? WHERE ticket=?", (expense_id, ticket))
    return {"saved": True, "duplicate": bool(existing), "expense_id": expense_id}


def recent(state: Path) -> list[dict]:
    with _db(state) as db:
        rows = db.execute("""SELECT expense_id, merchant, date, amount, currency
                             FROM expenses ORDER BY rowid DESC LIMIT 50""")
        return [dict(row) for row in rows]
