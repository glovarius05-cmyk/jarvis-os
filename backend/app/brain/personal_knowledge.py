"""Evidence-only Personal dossiers. Markdown is the local record; no model or mutable index."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

from app.brain.client_fragments import Excluded
from app.brain.voice_rows import parse_positive_decimal
from app.runtime.kanban import KanbanTask


def key(text: str) -> str:
    """Match complete labels only, not substrings, adjacent order IDs or similar names."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def iso_date(raw: str) -> str:
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", raw):
        raw = "-".join(reversed(raw.split(".")))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return date.fromisoformat(raw).isoformat()
        except ValueError:
            pass
    return ""


@dataclass(frozen=True)
class Fragment:
    label: str
    value: str
    source: dict


@dataclass
class Note:
    path: str
    fields: list[Fragment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def all(self, label: str) -> list[Fragment]:
        return [f for f in self.fields if f.label == label]

    def one(self, label: str) -> str:
        values = self.all(label)
        return values[0].value if values and len({key(f.value) for f in values}) == 1 else ""

    @property
    def day(self) -> str:
        return iso_date(self.one("дата"))

    @property
    def project(self) -> tuple[str, str]:
        # Ambiguous fields must not group two different jobs together.
        return tuple(key(self.one(k)) or (self.path if self.all(k) else "") for k in ("работа", "заказ"))

    def groups(self, label: str, children: set[str]) -> Iterable[tuple[Fragment, list[Fragment]]]:
        # Qualifiers belong only to the preceding record, never to the next promise.
        start, group = None, []
        for f in self.fields:
            if f.label in children:
                group.append(f)
            else:
                if start:
                    yield start, group
                start, group = f if f.label == label else None, []
        if start:
            yield start, group


_ALIASES = {"заказчик": "клиент", "задача": "обещание", "основание": "причина",
            "проект": "заказ", "договорённость": "событие", "договоренность": "событие"}
_ALLOWED = {"клиент", "работа", "заказ", "дата", "обещание", "ответственный", "срок",
            "решение", "причина", "изменение", "расход", "событие"}
_UNCERTAIN = re.compile(r"\b(не обещал[аи]?|не будет|отменено|возможно|предварительно|если|вероятно|может быть)\b", re.I)
_SPOKEN = re.compile(r"(?:(?P<owner>[А-ЯЁA-Z][а-яёa-z-]{1,40}) |(?i:я) )?"
                     r"(?i:обещаю|обещал[аи]?) (?P<title>.+?)(?: (?:до|к) (?P<due>\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2}))?\.?")
_NOT_NAMES = {"я", "он", "она", "они", "мы", "ты", "вы", "вчера", "завтра", "сегодня", "уже", "сейчас", "вроде"}
_EXCLUDED_COST = re.compile(r"\b(?:не|нет|без|включен[аоы]?|включён|отмен[аёе]\w*|бесплатно|ноль)\b", re.I)
_AMOUNT = re.compile(
    r"(?P<label>.+?)(?:\s+[—–-]\s+|:\s*|\s+)(?P<amount>[-+]?\d[\d \u00a0\u202f]*(?:[.,]\d+)?)"
    r"\s*(?:[a-zA-Z]{3}|руб\.?|₽|\$|€)?$", re.I,
)


def _cost(value: str, *, current: bool = False) -> str:
    # A waived or included charge counts as addressed now, but not as historic spend.
    if excluded := _EXCLUDED_COST.search(value):
        if not current:
            return ""
        value = value[:excluded.start()].strip(" \t—–-:")
    if _UNCERTAIN.search(value) or "?" in value:
        return ""
    if m := _AMOUNT.fullmatch(value):
        if not current:
            try:
                parse_positive_decimal(m["amount"])
            except ValueError:
                return ""
        return m["label"].strip()
    return value.strip()


def parse_note(path: str, digest: str, content: str) -> Note:
    note = Note(path)
    excluded = Excluded()
    for number, raw in enumerate(content.splitlines(), 1):
        line = raw.strip().removeprefix("\ufeff")
        if not line:
            continue
        normalized = unicodedata.normalize("NFKC", line).casefold()
        # Ignore code, metadata, comments and hidden regions, including fenced examples in lists.
        normalized = re.sub(r"^([-*+]\s+)?\[\s\]\s+", "", normalized)
        if excluded.skip(normalized) or len(raw) > 600 or raw.startswith(("    ", "\t")):
            if note.fields and note.fields[-1].label != "граница":
                note.fields.append(Fragment("граница", "", {}))
            continue
        if len(note.fields) >= 96:
            note.warnings.append("Учитываются только первые 96 полей одной заметки.")
            break
        source = {"path": path, "line": number, "sha256": digest, "quote": raw}
        body = re.sub(r"^(?:[-*+]\s+)?(?:\[\s\]\s+)?", "", line)
        name, sep, value = body.partition(":")
        label = key(name.strip("*"))
        label = _ALIASES.get(label, label)
        value = value.strip("* \t")
        if sep and label in _ALLOWED:
            if not value:
                note.fields.append(Fragment("граница", "", source))
                continue
            if label == "обещание" and (_UNCERTAIN.search(value) or "?" in value):
                note.warnings.append("Неоднозначное обещание не превращено в задачу.")
                note.fields.append(Fragment("граница", "", source))
                continue
            if label in ("дата", "срок") and not iso_date(value):
                note.warnings.append("Проверьте дату: нужен полный день, месяц и год.")
            note.fields.append(Fragment(label, value, source))
        elif not sep and not _UNCERTAIN.search(body) and "?" not in body and (m := _SPOKEN.fullmatch(body)):
            title = m["title"].strip()
            if re.search(r"\b(?:до|к)\b", title, re.I):
                note.warnings.append("Неоднозначный срок оставлен в тексте, укажите дату вручную.")
            note.fields.append(Fragment("обещание", title, source))
            if m["owner"] and key(m["owner"]) not in _NOT_NAMES:
                note.fields.append(Fragment("ответственный", m["owner"], source))
            if m["due"]:
                if not iso_date(m["due"]):
                    note.warnings.append("Проверьте дату: нужен полный день, месяц и год.")
                note.fields.append(Fragment("срок", m["due"], source))
        elif note.fields and note.fields[-1].label not in ("граница", "клиент", "работа", "заказ", "дата"):
            # Do not attach an owner/date/reason across an unrelated or negated sentence.
            note.fields.append(Fragment("граница", "", source))
    for label in ("клиент", "работа", "заказ", "дата"):
        if note.all(label) and not note.one(label):
            note.warnings.append(f"В заметке несколько значений поля «{label}». Совпадение не определено.")
    return note


def proposals(note: Note) -> list[dict]:
    rows = []
    for promise, qualifiers in note.groups("обещание", {"ответственный", "срок"}):
        row = {"title": promise.value, "owner": "", "due": "", "source": promise.source}
        for field_name, label in (("owner", "ответственный"), ("due", "срок")):
            selection = [x for x in qualifiers if x.label == label]
            if len(selection) == 1:
                item = selection[0]
                row[field_name] = iso_date(item.value) if label == "срок" else item.value
                row[field_name + "_source"] = item.source
            if len(selection) > 1:
                note.warnings.append(f"Несколько значений поля «{label}»: уточните вручную.")
        rows.append(row)
    return rows


def _history(notes: list[Note]) -> tuple[list[dict], list[dict], list[dict]]:
    events: list[dict] = []
    dates = defaultdict(dict)
    decisions = defaultdict(list)
    for note in notes:
        project = note.project
        for label in ("обещание", "событие"):
            for item, children in note.groups(label, {"ответственный", "срок"}):
                deadlines = [c for c in children if c.label == "срок"]
                if not deadlines and label == "событие":
                    deadlines = note.all("дата")
                for deadline in deadlines or [None]:
                    day = iso_date(deadline.value) if deadline else ""
                    event = {"text": item.value, "date": day, "source": item.source}
                    if day:
                        event["date_source"] = deadline.source
                        dates[(project, label, key(item.value))][day] = {
                            "date": day, "source": deadline.source, "topic": item.value,
                        }
                    events.append(event)
        for item in note.fields:
            if item.label in ("изменение", "решение", "расход"):
                event = {"text": item.value, "date": note.day, "source": item.source}
                if note.day:
                    event["date_source"] = note.all("дата")[0].source
                events.append(event)
        for item, children in note.groups("решение", {"причина", "изменение"}):
            decisions[(project, key(item.value))].append((note, item, children))
    conflicts = []
    for values in dates.values():
        if len(values) > 1:
            variants = [values[day] for day in sorted(values)]
            conflicts.append({"topic": variants[0]["topic"], "variants": variants})
    history = []
    for records in decisions.values():
        # One evidence chain per explicit decision/project. A later reason opens a
        # new version; do not repeat every subsequent change for every old version.
        entry = None
        for note, item, children in records:
            reasons = [c for c in children if c.label == "причина"]
            if reasons or not entry or not entry["date"] or not note.day:
                for reason in reasons or [None]:
                    entry = {"decision": item.value, "reason": reason.value if reason else "",
                             "source": item.source, "date": note.day, "changes": []}
                    if reason:
                        entry["reason_source"] = reason.source
                    history.append(entry)
            for child in children:
                if child.label == "изменение":
                    entry["changes"].append({"text": child.value, "source": child.source, "date": note.day})
    events.sort(key=lambda e: (e["date"] or "9999-12-31", e["source"]["path"], e["source"]["line"]))
    return events, conflicts, history


def analyze(current: Note, others: list[Note], tasks: list[KanbanTask],
            customer: str, work: str, costs: list[str]) -> dict:
    customer = customer.strip() or current.one("клиент")
    work = work.strip() or current.one("работа")
    client_key, work_key = key(customer), key(work)
    recommendations = proposals(current)
    warnings = list(current.warnings)
    if not client_key:
        warnings.append("Клиент не указан однозначно: показана только открытая заметка.")
    if not work_key:
        warnings.append("Для сравнения расходов укажите вид работы.")
    if not current.day and work_key:
        warnings.append("Укажите дату работы для сравнения с более ранними сметами.")
    previous = []
    related_notes = []
    related_tasks = []
    for note in others:
        if client_key and key(note.one("клиент")) == client_key:
            previous.append(note)
            if not current.one("заказ") or key(note.one("заказ")) == key(current.one("заказ")):
                related_notes.append(note.all("клиент")[0].source)
    for task in tasks:
        if not client_key or task.status == "cancelled":
            continue
        # Never execute or change a task; don't treat a substring of its title as a client ID.
        metadata = parse_note("", "", task.title + "\n" + task.description[:16384])
        if current.one("заказ") and key(metadata.one("заказ")) != key(current.one("заказ")):
            continue
        if key(metadata.one("клиент")) == client_key:
            related_tasks.append({"id": task.id, "title": task.title, "status": task.status})
    scope = [current, *previous]
    scope.sort(key=lambda n: (n.day or "9999-12-31", n.path))
    events, conflicts, decisions = _history(scope)
    if any(n.all("изменение") and not n.day for n in scope):
        warnings.append("Есть изменения без даты. Их порядок относительно других заметок неизвестен.")
    known = {}
    for cost in [f.value for f in current.all("расход")] + costs:
        if name := _cost(cost.strip(), current=True):
            known[key(name)] = name
    lessons = {}
    if work_key and current.day:
        for note in sorted(others, key=lambda n: n.day, reverse=True):
            if key(note.one("работа")) != work_key or not note.day or note.day >= current.day:
                continue
            for item in note.all("расход"):
                name = _cost(item.value)
                if name and key(name) not in known:
                    lessons.setdefault(key(name), {"cost": name, "work": note.one("работа"), "source": item.source})
    if conflicts:
        warnings.append("По одной теме указаны разные даты. Сверьте источники: заказы могут отличаться.")
    return {
        "customer": customer, "work": work, "costs": list(known.values()), "proposals": recommendations,
        "events": events, "conflicts": conflicts, "decisions": decisions, "related_notes": related_notes,
        "related_tasks": related_tasks, "lessons": list(lessons.values()), "warnings": list(dict.fromkeys(warnings)),
    }
