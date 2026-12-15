"""Personal: validate four explicit fields and reserve each confirmed draft once.

There is intentionally no note/transcript field here. Preview stores a short-lived
ticket hash and a fingerprint, not the values. Only a confirmed row can reach a writer.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.integrations.models import AccountStatus, ConnectedAccount

LABELS = {"client": "Клиент", "date": "Дата", "amount": "Сумма", "currency": "Валюта"}
CURRENCIES = {"BYN", "RUB", "USD", "EUR", "PLN"}
WRITE_SCOPES = {"https://www.googleapis.com/auth/" + scope for scope in ("spreadsheets", "drive.file", "drive")}
CALC_NAME = "Jarvis-Test.ods"
Row = list[str | float]


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CalcTarget(StrictBody):
    kind: Literal["calc"]


class SheetsTarget(StrictBody):
    kind: Literal["sheets"]
    account_id: str = Field(max_length=200)
    spreadsheet_id: str = Field(max_length=256)
    sheet: str = Field(max_length=100)

    def a1(self) -> str:
        return "'" + self.sheet.replace("'", "''") + "'!A:D"


class Fields(StrictBody):
    client: str = Field(default="", max_length=500)
    date: str = Field(default="", max_length=64)
    amount: str = Field(default="", max_length=64)
    currency: str = Field(default="", max_length=32)


class Draft(StrictBody):
    draft_id: UUID
    target: CalcTarget | SheetsTarget = Field(discriminator="kind")
    fields: Fields
    columns: list[str] = Field(max_length=4)

    def fingerprint(self, destination: str) -> str:
        # Include the exact field text and mapping, not merely the normalized row.
        data = self.model_dump(mode="json", include={"draft_id", "target", "fields", "columns"})
        return hashlib.sha256(json.dumps([data, destination], sort_keys=True).encode()).hexdigest()


class Confirmation(Draft):
    token: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    confirmed: StrictBool


def parse_positive_decimal(raw: str, *, fractional_digits: int = 2) -> Decimal:
    """Use the same strict separator and magnitude rules for rows, quotes and receipts."""
    if fractional_digits not in (2, 3):
        raise ValueError("Unsupported monetary precision.")
    candidate = raw.strip()
    grouping = r"(?:[0-9]{1,12}|[0-9]{1,3}(?:[   ][0-9]{3}){1,3})"
    decimal_suffix = rf"(?:[.,][0-9]{{1,{fractional_digits}}})?"
    if not re.fullmatch(grouping + decimal_suffix, candidate):
        precision = "двух" if fractional_digits == 2 else "трёх"
        raise ValueError(f"Укажите положительную сумму с точностью до {precision} знаков.")
    amount = Decimal("".join(candidate.split()).replace(",", "."))
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля.")
    return amount


def validate_fields(fields: Fields) -> tuple[dict[str, str], dict[str, str]]:
    errors: dict[str, str] = {}
    client = fields.client.strip()
    if not client or len(client) > 120 or re.search(r"[\x00-\x1f\x7f-\x9f\ufffe\uffff]", client):
        errors["client"] = "Введите имя клиента (до 120 знаков, одна строка)."

    raw_date = fields.date.strip()
    try:
        if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", raw_date):
            day = datetime.strptime(raw_date, "%d.%m.%Y").date()
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date):
            day = date.fromisoformat(raw_date)
        else:
            raise ValueError
    except ValueError:
        errors["date"] = "Проверьте дату: ДД.ММ.ГГГГ или ГГГГ-ММ-ДД."

    try:
        amount = parse_positive_decimal(fields.amount)
    except ValueError as exc:
        errors["amount"] = str(exc)
    currency = fields.currency.strip().upper()
    if currency not in CURRENCIES:
        errors["currency"] = "Выберите BYN, RUB, USD, EUR или PLN."
    if errors:
        return errors, {}
    return {}, {"client": client, "date": day.isoformat(), "amount": str(amount), "currency": currency}


def validate(draft: Draft, account: ConnectedAccount | None = None) -> tuple[dict[str, str], Row, str]:
    errors, normalized = validate_fields(draft.fields)
    if sorted(draft.columns) != sorted(LABELS):
        errors["columns"] = "Сопоставьте каждое поле одной колонке A–D без повторов."

    target = draft.target
    destination = f"LibreOffice Calc · {CALC_NAME} · Строки!A:D"
    if isinstance(target, SheetsTarget):
        destination = ""
        if not (
            account and target.account_id and target.account_id == account.id
            and account.provider_id == "google_sheets"
            and account.status in (AccountStatus.CONNECTED, AccountStatus.EXPIRED)
            and WRITE_SCOPES.intersection(account.scopes)
        ):
            errors["target"] = "Выберите подключённый аккаунт Google Sheets с правом записи."
        elif not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", target.spreadsheet_id):
            errors["target"] = "Проверьте идентификатор таблицы Google Sheets."
        elif not target.sheet.strip() or re.search(r"[\x00-\x1f\x7f\\/:?*\[\]]", target.sheet):
            errors["target"] = "Проверьте название листа."
        else:
            destination = f"Google Sheets · {account.account_identifier} · {target.spreadsheet_id} · {target.a1()}"
    if errors:
        return errors, [], destination
    cells: dict[str, str | float] = {**normalized, "amount": float(Decimal(normalized["amount"]))}
    return {}, [cells[key] for key in draft.columns], destination


@contextmanager
def transaction(state: Path):
    with closing(sqlite3.connect(state / "voice_rows.sqlite3", timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS drafts (
            id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, token TEXT NOT NULL,
            expires REAL NOT NULL, status TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS calc (
            id INTEGER PRIMARY KEY CHECK(id=1), columns TEXT NOT NULL, sha TEXT NOT NULL)""")
        yield db


def _ticket_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def issue_ticket(state: Path, draft: Draft, destination: str) -> str:
    token = secrets.token_urlsafe(32)
    with transaction(state) as db:
        db.execute("DELETE FROM drafts WHERE status='preview' AND expires<?", (time.time(),))
        created = db.execute(
            """INSERT INTO drafts VALUES(?,?,?,?,'preview')
            ON CONFLICT(id) DO UPDATE SET fingerprint=excluded.fingerprint,
                token=excluded.token, expires=excluded.expires WHERE drafts.status='preview'""",
            (str(draft.draft_id), draft.fingerprint(destination), _ticket_hash(token), time.time() + 900),
        ).rowcount
        return token if created else ""


def claim(state: Path, draft: Confirmation, destination: str) -> str:
    """Commit 'writing' BEFORE I/O. A crash/timeout cannot re-arm this operation."""
    with transaction(state) as db:
        row = db.execute(
            "SELECT fingerprint,token,expires,status FROM drafts WHERE id=?", (str(draft.draft_id),)
        ).fetchone()
        if not row or row[0] != draft.fingerprint(destination) or not secrets.compare_digest(row[1], _ticket_hash(draft.token)):
            return "invalid"
        if row[3] != "preview":
            return {"saved": "duplicate", "failed": "failed"}.get(row[3], "uncertain")
        if not draft.confirmed or row[2] < time.time():
            return "invalid"
        db.execute("UPDATE drafts SET status='writing' WHERE id=?", (str(draft.draft_id),))
        return "writing"


def finish(db: sqlite3.Connection, draft: Confirmation, status: str) -> None:
    db.execute("UPDATE drafts SET status=? WHERE id=? AND status='writing'", (status, str(draft.draft_id)))
