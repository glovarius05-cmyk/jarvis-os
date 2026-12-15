"""Writer for a single Jarvis-owned test spreadsheet, never user-supplied paths."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.brain.voice_rows import CALC_NAME, LABELS, Row

MIME = "application/vnd.oasis.opendocument.spreadsheet"
OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">
  <manifest:file-entry manifest:full-path="/" manifest:version="1.2"
    manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>
  <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""


class CalcConflict(Exception):
    """Refuse to overwrite an edited, missing or unrecognized workbook."""


def schema(db: sqlite3.Connection) -> list[str]:
    row = db.execute("SELECT columns FROM calc WHERE id=1").fetchone()
    return json.loads(row[0]) if row else []


def read_book(db: sqlite3.Connection, state: Path) -> bytes | None:
    path = state / CALC_NAME
    meta = db.execute("SELECT sha FROM calc WHERE id=1").fetchone()
    if path.is_symlink() or path.exists() != bool(meta):
        raise CalcConflict
    if not meta:
        return None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != meta[0]:
        raise CalcConflict
    return data


def _row(table: ET.Element, columns: list[str], values: Row, *, header: bool = False) -> None:
    row = ET.SubElement(table, TABLE + "table-row")
    for key, value in zip(columns, values, strict=True):
        text = str(value)
        if not header and key == "amount":
            text = f"{value:.2f}"
            attrs = {OFFICE + "value-type": "float", OFFICE + "value": text}
        elif not header and key == "date":
            attrs = {OFFICE + "value-type": "date", OFFICE + "date-value": text}
        else:
            # Literal strings only. Never assign table:formula, even for leading '='.
            attrs = {OFFICE + "value-type": "string"}
        cell = ET.SubElement(row, TABLE + "table-cell", attrs)
        ET.SubElement(cell, TEXT + "p").text = text


def _append(data: bytes | None, columns: list[str], values: Row) -> bytes:
    if data is None:
        document = ET.Element(OFFICE + "document-content", {OFFICE + "version": "1.2"})
        spreadsheet = ET.SubElement(ET.SubElement(document, OFFICE + "body"), OFFICE + "spreadsheet")
        table = ET.SubElement(spreadsheet, TABLE + "table", {TABLE + "name": "Строки"})
        ET.SubElement(table, TABLE + "table-column", {TABLE + "number-columns-repeated": "4"})
        _row(table, columns, [LABELS[key] for key in columns], header=True)
    else:
        # Only read a package previously written by us, verified against its journal.
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            document = ET.fromstring(archive.read("content.xml"))
        table = document.find(".//" + TABLE + "table")
        if table is None:
            raise CalcConflict
    _row(table, columns, values)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", MIME, compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/manifest.xml", MANIFEST, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("content.xml", ET.tostring(document, encoding="utf-8", xml_declaration=True),
                         compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def append(db: sqlite3.Connection, state: Path, columns: list[str], values: Row) -> None:
    """The caller holds a DB write transaction; concurrent drafts cannot lose rows."""
    existing = schema(db)
    if existing and existing != columns:
        raise CalcConflict
    original = read_book(db, state)
    updated = _append(original, columns, values)
    with tempfile.NamedTemporaryFile(dir=state, delete=False) as tmp:
        try:
            tmp.write(updated)
            tmp.flush()
            os.fsync(tmp.fileno())
            if read_book(db, state) != original:
                raise CalcConflict
            os.replace(tmp.name, state / CALC_NAME)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    db.execute("INSERT OR REPLACE INTO calc VALUES(1,?,?)", (json.dumps(columns), hashlib.sha256(updated).hexdigest()))
