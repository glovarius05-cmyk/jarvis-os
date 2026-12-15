"""Explicit local analysis; only separate confirmation can create a manual Kanban card."""
from __future__ import annotations

import json
import os
import sqlite3
from itertools import islice
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StrictBool, StrictInt

from app.api.deps import get_container
from app.api.personal_private import PrivateRoute
from app.brain.personal_knowledge import Note, analyze, iso_date, key, parse_note, proposals
from app.brain.personal_sources import Source, active_brain, note_directory, read_source, valid_name, verified_note
from app.brain.vault import PERSONAL_NOTES_DIR
from app.container import AppContainer

router = APIRouter(prefix="/api/personal/knowledge", tags=["studio"], route_class=PrivateRoute)
Name = Annotated[str, Field(max_length=200, pattern=r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029]*$")]


class Analysis(Source):
    customer: Name = ""
    work: Name = ""
    costs: list[Name] = Field(default_factory=list, max_length=100)


class Task(Source):
    line: StrictInt = Field(ge=1)
    title: Name
    owner: Name = ""
    due: str = Field(default="", max_length=10)
    confirmed: StrictBool


def _others(container: AppContainer, brain: str, current: Note) -> list[Note]:
    """Limit local work and result size; don't follow links or invoke an embedding/index provider."""
    nearby: list[Note] = []
    budget, fields = 8 * 1024 * 1024, 1200
    try:
        with note_directory(container, brain) as directory, os.scandir(directory) as entries:
            names = list(islice((e.name for e in entries if valid_name(e.name)), 257))
            if len(names) > 256:
                current.warnings.append("Результат неполный: проверяется не более 256 заметок.")
            for name in sorted(names[:256]):
                path = f"{PERSONAL_NOTES_DIR}/{name}"
                if key(path) == key(current.path):
                    continue
                try:
                    content, digest = read_source(directory, name)
                except (OSError, HTTPException):
                    current.warnings.append("Отдельные заметки недоступны или превышают лимит размера.")
                    continue
                budget -= len(content.encode())
                if budget < 0 or fields <= 0:
                    current.warnings.append("Результат неполный: достигнут предел объёма локального анализа.")
                    break
                note = parse_note(path, digest, content)
                fields -= len(note.fields)
                if fields < 0:
                    current.warnings.append("Результат неполный: достигнут предел объёма локального анализа.")
                    break
                if note.warnings:
                    current.warnings.append("В некоторых заметках есть неточные или неполные поля.")
                nearby.append(note)
    except OSError:
        raise HTTPException(409, "Библиотека недоступна. Откройте заметку заново.") from None
    return nearby


@router.post("/analyze")
def analyze_note(payload: Analysis, container: AppContainer = Depends(get_container)) -> dict:
    brain, text = verified_note(container, payload.brain, payload.path, payload.sha256)
    current = parse_note(payload.path, payload.sha256, text)
    for label, explicit in (("клиент", payload.customer), ("работа", payload.work)):
        if explicit.strip() and current.all(label) and key(current.one(label)) != key(explicit):
            raise HTTPException(409, f"Поле «{label}» не совпадает с заметкой. Проверьте источник.")
    customer = payload.customer.strip() or current.one("клиент")
    work = payload.work.strip() or current.one("работа")
    others = _others(container, brain, current) if customer or (work and current.day) else []
    try:
        tasks = container.kanban.list_tasks(brain=brain, limit=200) if customer else []
    except sqlite3.Error:
        current.warnings.append("Доска задач недоступна. В подборке только заметки.")
        tasks = []
    if len(tasks) == 200:
        current.warnings.append("В подборке только 200 последних задач.")
    active_brain(container, brain)
    return analyze(current, others, tasks, customer, work, payload.costs)


@router.post("/task")
def confirm_task(payload: Task, container: AppContainer = Depends(get_container)) -> dict:
    if not payload.confirmed:
        raise HTTPException(400, "Задача не подтверждена.")
    title, owner = payload.title.strip(), payload.owner.strip()
    due = iso_date(payload.due)
    if not title or (payload.due and not due):
        raise HTTPException(422, "Укажите задачу и проверьте дату: ДД.ММ.ГГГГ или ГГГГ-ММ-ДД.")
    brain, text = verified_note(container, payload.brain, payload.path, payload.sha256)
    note = parse_note(payload.path, payload.sha256, text)
    candidates = proposals(note)
    selected = next((x for x in candidates if x["source"]["line"] == payload.line), None)
    if not selected:
        raise HTTPException(409, "Выберите обещание из актуального предпросмотра.")
    details = ["Ручная задача. Без запуска ИИ и уведомлений."]
    for label, value in (("Клиент", note.one("клиент")), ("Работа", note.one("работа")),
                         ("Заказ", note.one("заказ")), ("Ответственный", owner), ("Срок", due)):
        if value:
            details.append(f"{label}: {value}")
    details.append(f"Источник: {payload.path}#L{payload.line} · SHA-256: {payload.sha256}")
    description = "\n".join(details)
    # A new heading moves the physical line; the same promise must still not duplicate a card.
    original = key(selected["title"])
    occurrence = sum(1 for x in candidates if key(x["title"]) == original and x["source"]["line"] < payload.line)
    source_key = json.dumps([key(payload.path), original, occurrence])
    active_brain(container, brain)
    try:
        task, duplicate = container.kanban.create_manual_task(
            brain=brain, title=title, description=description, source_key=source_key,
        )
    except sqlite3.Error:
        # Failure may be after commit. Never issue a blind second write.
        raise HTTPException(503, "Запись карточки не подтверждена. Сначала сверьте доску задач.") from None
    if duplicate and (task.title != title or task.description != description or task.status == "cancelled"):
        raise HTTPException(409, "Из этого фрагмента уже создана другая или отменённая задача. Проверьте доску.")
    return {"id": task.id, "duplicate": duplicate}
