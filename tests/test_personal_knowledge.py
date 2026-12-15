"""Fictional Personal notes only: no account, production vault, model, notification or cloud."""
import asyncio
import hashlib
import json
import runpy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.brain.personal_knowledge import parse_note, proposals
from app.brain.personal_sources import MAX_SOURCE_BYTES
from app.main import create_app
from app.runtime.kanban import ManualTaskError

API = "/api/personal/knowledge"
BRAIN = "Brain Default"


@pytest.fixture()
def offline(container):
    with TestClient(create_app(container, enable_scheduler=False)) as http:
        yield http


def note(container, name, content, brain=BRAIN):
    path = container.vaults.create_personal_note(brain, name, content)
    return {"brain": brain, "path": path, "sha256": hashlib.sha256(content.encode()).hexdigest()}


def seed(container):
    examples = runpy.run_path(str(Path(__file__).with_name("personal_workbench_fixtures.py")))["WORKBENCH_NOTES"]
    return [note(container, name, content) for name, content in examples.items()]


def preview(client, source, **kwargs):
    response = client.post(API + "/analyze", json={**source, **kwargs})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()


def confirmation(source, proposal):
    return {**source, "line": proposal["source"]["line"], "confirmed": True,
            **{k: proposal[k] for k in ("title", "owner", "due")}}


def test_evidence_timeline_decisions_lessons_no_changes(offline, container):
    current, amended, prior, false_hit = seed(container)
    another = "Other"
    container.vaults.ensure_brain(another, init_git=False)
    note(container, "Пилот", "Клиент: Север\nОбещание: Чужая договорённость\nСрок: 2027-02-01", another)
    before = container.vaults.brain_path(BRAIN) / "wiki" / "notes"
    original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before.glob("*.md")}
    task = container.kanban.create_task(brain=BRAIN, title="Согласовать", description="Клиент: Север")
    container.kanban.create_task(brain=BRAIN, title="Согласовать другое", description="Клиент: Север-1040")
    container.kanban.create_task(brain=another, title="Чужая задача", description="Клиент: Север")
    before_tasks = container.kanban.list_tasks()
    result = preview(offline, current)
    assert result["customer"] == "Север" and result["work"] == "Монтаж окон"
    assert len(result["proposals"]) == 1
    first = result["proposals"][0]
    assert (first["title"], first["owner"], first["due"]) == ("Собрать смету", "Анна", "2026-12-20")
    assert first["source"]["line"] == 7 and first["source"]["sha256"] == current["sha256"]
    assert first["owner_source"]["line"] == 8 and first["due_source"]["line"] == 9
    assert {s["sha256"] for s in result["related_notes"]} == {prior["sha256"], amended["sha256"]}
    assert result["related_tasks"] == [{"id": task.id, "title": task.title, "status": "ready"}]
    assert len(result["conflicts"]) == 1 and result["conflicts"][0]["topic"] == "Собрать смету"
    variants = result["conflicts"][0]["variants"]
    assert [(v["date"], v["source"]["quote"]) for v in variants] == [
        ("2026-12-20", "Срок: 2026-12-20"), ("2026-12-24", "Срок: 2026-12-24"),
    ]
    assert len(result["decisions"]) == 1
    decision = result["decisions"][0]
    assert decision["decision"] == "Купить рамы" and decision["reason"] == "Цена ниже"
    assert decision["reason_source"]["quote"] == "Причина: Цена ниже"
    assert decision["changes"][0]["date"] == "2026-12-16"
    assert decision["changes"][0]["source"]["sha256"] == amended["sha256"]
    assert result["costs"] == ["Доставка"]
    assert [e["cost"] for e in result["lessons"]] == ["Подъём"]
    assert result["lessons"][0]["source"]["sha256"] == prior["sha256"]
    assert preview(offline, current, costs=["Подъём"])["lessons"] == []
    assert [e["date"] for e in result["events"]] == sorted(e["date"] for e in result["events"])
    encoded = json.dumps(result, ensure_ascii=False)
    for marker in ("Чужая", "DO_NOT_EXPORT", "Строительный кран", false_hit["sha256"]):
        assert marker not in encoded
    assert container.kanban.list_tasks() == before_tasks
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before.glob("*.md")} == original


def test_task_confirmation_is_idempotent_manual_never_ai_or_delivery(offline, container, monkeypatch):
    current = seed(container)[0]
    runtime = container.kanban
    spy = AsyncMock(side_effect=AssertionError("No model allowed"))
    monkeypatch.setattr(runtime, "_run_aux", spy)
    runtime.set_auto_enabled(BRAIN, True)
    body = confirmation(current, preview(offline, current)["proposals"][0])
    for changes in ({"confirmed": False}, {"confirmed": "true"}, {"confirmed": 1}, {"line": 4},
                    {"sha256": "a" * 64}, {"brain": "Other"}, {"due": "31.02.2026"}, {"owner": "A\nB"},
                    {"title": " "}, {"mode": "full"}, {"route": "auto"}, {"owner_chat": "telegram:fake"}):
        assert offline.post(API + "/task", json={**body, **changes}).status_code in {400, 409, 422}
    assert not runtime.list_tasks()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: offline.post(API + "/task", json=body).json(), range(2)))
    assert {r["duplicate"] for r in results} == {False, True}
    assert len({r["id"] for r in results}) == 1
    tid = results[0]["id"]
    task = runtime.get_task(tid)
    assert task.status == "review" and task.route == "personal-manual" and task.mode == "suggest"
    assert not task.owner_chat and task.title == "Собрать смету"
    assert "Анна" in task.description and "2026-12-20" in task.description
    assert "#L7" in task.description and current["sha256"] in task.description
    assert "DO_NOT_EXPORT" not in task.description and "решение" not in task.description.lower()
    assert runtime.claim_next(BRAIN) is None and asyncio.run(runtime.tick([BRAIN])) == []
    assert offline.post(f"/api/work/tasks/{tid}/run").status_code == 409
    with pytest.raises(ManualTaskError):
        asyncio.run(runtime.execute_task(tid))
    assert container.inbox.unread_count(brain=BRAIN) == 0
    assert preview(offline, current)["related_tasks"] == [{"id": tid, "status": "review", "title": task.title}]
    assert runtime.accept_task(tid).status == "done"
    assert offline.post(API + "/task", json=body).json() == {"id": tid, "duplicate": True}
    assert offline.post(API + "/task", json={**body, "title": "Изменено"}).status_code == 409
    assert len(runtime.list_tasks()) == 1
    runtime.pause_task(tid)
    runtime.resume_task(tid)
    assert runtime.claim_next(BRAIN) is None and asyncio.run(runtime.tick([BRAIN])) == []
    assert runtime.cancel_task(tid).status == "cancelled"
    assert offline.post(API + "/task", json=body).status_code == 409
    assert not preview(offline, current)["related_tasks"]
    spy.assert_not_awaited()
    ordinary = runtime.create_task(brain=BRAIN, title="Обычная задача")
    assert ordinary.status == "ready" and runtime.claim_next(BRAIN).id == ordinary.id


def test_no_guessing_or_stale_sources(offline, container):
    source = note(container, "Точный", "Обещание: Проверить проект\nСрок: 31.02.2026")
    result = preview(offline, source)
    assert result["warnings"] and not result["related_notes"] and not result["lessons"]
    prop = result["proposals"][0]
    assert prop["owner"] == prop["due"] == result["customer"] == ""
    body = confirmation(source, prop)
    container.vaults.write_text_safe(BRAIN, source["path"], "Обещание: Другое", expected_sha256=source["sha256"])
    assert offline.post(API + "/analyze", json=source).status_code == 409
    assert offline.post(API + "/task", json=body).status_code == 409
    assert not container.kanban.list_tasks()
    refreshed = offline.get("/api/brain/file", params={"path": source["path"]}).json()
    fresh = {**source, "sha256": refreshed["sha256"]}
    confirmed = {**body, **fresh, "title": "Завершить проверку", "owner": "Олег", "due": "31.12.2026"}
    response = offline.post(API + "/task", json=confirmed)
    assert response.status_code == 200
    saved = container.kanban.get_task(response.json()["id"])
    assert saved.title == "Завершить проверку" and "Олег" in saved.description and "2026-12-31" in saved.description
    assert "Клиент:" not in saved.description
    container.vaults.trash_note(BRAIN, fresh["path"], fresh["sha256"])
    assert offline.post(API + "/analyze", json=fresh).status_code == 404


def test_local_sources_only(offline, container, tmp_path):
    content = "Клиент: Маяк\nРабота: А"
    source = note(container, "Подлинная", content)
    root = container.vaults.brain_path(BRAIN)
    folder = root / "wiki" / "notes"
    private = tmp_path / "not-a-note.md"
    private.write_text(content)
    (folder / "Вне.md").symlink_to(private)
    (folder / "Внутри.md").symlink_to(root / source["path"])
    (folder / "Скрытая.md").hardlink_to(private)
    (folder / "Большая.md").write_bytes(b"x" * (MAX_SOURCE_BYTES + 1))
    for path in ["../secret.md", "/etc/hosts", "wiki/notes/../../secret.md", "wiki/notes/sub/file.md",
                 r"wiki/notes/..\secret.md", "wiki/notes/./Подлинная.md", "wiki/notes//Подлинная.md",
                 "wiki/notes/.скрытая.md", "wiki/notes/Вне.md", "wiki/notes/Внутри.md", "wiki/notes/Скрытая.md",
                 "wiki/notes/Подлинная.json", "wiki/tasks/task.md"]:
        assert offline.post(API + "/analyze", json={**source, "path": path}).status_code == 400, path
    assert offline.post(API + "/analyze", json={**source, "path": "wiki/notes/Большая.md"}).status_code == 413
    assert offline.post(API + "/analyze", json={**source, "brain": "Other"}).status_code == 409
    assert offline.post(API + "/analyze", json={**source, "customer": "Другой"}).status_code == 409
    assert offline.post(API + "/analyze", json={**source, "work": "Б"}).status_code == 409
    assert not preview(offline, source)["related_notes"]
    target = folder.with_name("relocated")
    folder.rename(target)
    folder.symlink_to(target, target_is_directory=True)
    assert offline.post(API + "/analyze", json=source).status_code == 400


@pytest.mark.parametrize("text", [
    "Ирина не обещала отправить чертёж.", "Обещание: Возможно, позвонить?", "Ирина обещала, если получится.",
    "---\nОбещание: из метаданных\n---\nТекст.", "<!--\nОбещание: из комментария\n-->",
    "~~~\nОбещание: из кода\n~~~", "> Обещание: цитата", "Уточним к пятнице",
])
def test_no_unconfirmed_or_hidden_promises(text):
    assert proposals(parse_note("fixture", "a" * 64, text)) == []


def test_plain_speech_multiple_promises_and_contradictory_deadlines(offline, container):
    current = note(container, "Звонок", "Клиент: Север-104\nИрина обещала отправить чертёж до 20.12.2026.\n"
                   "Обещание: Отправить счёт\nСрок: 2026-12-23\nСрок: 2026-12-25")
    note(container, "Изменение", "Клиент: Север-104\nОбещание: Отправить чертёж\nСрок: 24.12.2026")
    note(container, "Чужой", "Клиент: Север-1040\nОбещание: Отправить чертёж\nСрок: 26.12.2026")
    result = preview(offline, current)
    first, second = result["proposals"]
    assert first["title"] == "отправить чертёж" and first["owner"] == "Ирина" and first["due"] == "2026-12-20"
    assert not second["owner"] and not second["due"]
    assert len(result["related_notes"]) == 1
    assert sorted(v["date"] for c in result["conflicts"] for v in c["variants"]) == [
        "2026-12-20", "2026-12-23", "2026-12-24", "2026-12-25"
    ]


def test_decision_memory_and_cost_exclusions(offline, container):
    current = note(container, "Сейчас", "Клиент: Юг\nРабота: Монтаж шкафа\nДата: 20.12.2026\n"
                   "Решение: Пересмотреть цену\nПричина: Изменился тариф\nРасход: Крепёж")
    note(container, "Раньше", "Клиент: Юг\nРабота: Монтаж шкафа\nДата: 10.12.2026\n"
         "Решение: Пересмотреть цену\nИзменение: Раньше\nРасход: Доставка 30 BYN\n"
         "Расход: Подъём не понадобился\nРасход: Крепёж 10 BYN")
    note(container, "Позже", "Клиент: Юг\nРабота: Монтаж шкафа\nДата: 21.12.2026\n"
         "Решение: Пересмотреть цену\nИзменение: Позже\nРасход: Вывоз")
    note(container, "Другой вид", "Клиент: Юг\nРабота: Монтаж шкафа-купе\nДата: 01.12.2026\n"
         "Решение: Пересмотреть цену\nИзменение: Другой проект\nРасход: Такси")
    result = preview(offline, current)
    decision = next(d for d in result["decisions"] if d["reason"])
    assert [c["text"] for c in decision["changes"]] == ["Позже"]
    assert [x["cost"] for x in result["lessons"]] == ["Доставка"]
    assert not preview(offline, current, costs=["доставка"])["lessons"]


@pytest.mark.parametrize("separator", [
    "Обещание: Возможно, отправить договор", "Обещание:", "Ирина не обещала подписать договор.",
])
def test_unconfirmed_next_promise_cannot_supply_qualifiers(separator):
    content = f"Обещание: Собрать смету\n{separator}\nОтветственный: Борис\nСрок: 2026-12-20"
    rows = proposals(parse_note("one", "d" * 64, content))
    assert len(rows) == 1 and rows[0]["owner"] == rows[0]["due"] == ""


def test_other_order_same_customer_and_work_is_not_same_decision(offline, container):
    common = "Клиент: Север\nРабота: Шкаф\n"
    current = note(container, "Сейчас", common + "Заказ: 12\nДата: 01.01.2027\n"
                   "Обещание: Поставить\nСрок: 20.01.2027\nРешение: Дуб\nПричина: Цвет")
    note(container, "Позже", common + "Проект: 120\nДата: 02.01.2027\nОбещание: Поставить\n"
         "Срок: 24.01.2027\nРешение: Дуб\nИзменение: Ясень")
    note(container, "Без даты", common + "Проект: 12\nРешение: Дуб\nИзменение: Отложили")
    container.kanban.create_task(brain=BRAIN, title="Не по этому заказу", description=common + "Заказ: 120")
    result = preview(offline, current)
    assert len(result["related_notes"]) == 1 and not result["related_tasks"]
    assert not result["conflicts"] and any("без даты" in w for w in result["warnings"])
    assert not next(d for d in result["decisions"] if d["reason"] == "Цвет")["changes"]


def test_costs_amounts_and_explicit_exclusions(offline, container):
    info = "Клиент: Юг\nРабота: Столярка\n"
    current = note(container, "Сейчас", info + "Дата: 10.02.2027\nРасход: Доставка включена\nРасход: Такси не нужно")
    note(container, "Раньше", info + "Дата: 10.01.2027\nРасход: Доставка 100,00 BYN\n"
         "Расход: Такси 35,00 BYN\nРасход: Сборка 1 234,56 BYN\nРасход: Торцовка 100,00 BYN\n"
         "Расход: Обработка 0 €\nРасход: Лак -20 USD\nРасход: Упаковка бесплатно")
    result = preview(offline, current)
    assert set(result["costs"]) == {"Доставка", "Такси"}
    assert {item["cost"] for item in result["lessons"]} == {"Сборка", "Торцовка"}
    assert not preview(offline, current, costs=["сборка", "Торцовка"])["lessons"]


def test_moved_line_does_not_recreate_task_and_duplicate_titles_are_distinct(offline, container):
    text = "Обещание: Собрать смету\nОтветственный: Ирина\nОбещание: Собрать смету\nОтветственный: Олег"
    current = note(container, "Поручения", text)
    for prop in preview(offline, current)["proposals"]:
        assert offline.post(API + "/task", json=confirmation(current, prop)).json()["duplicate"] is False
    updated = "# Заголовок\n" + text
    container.vaults.write_text_safe(BRAIN, current["path"], updated, expected_sha256=current["sha256"])
    current["sha256"] = hashlib.sha256(updated.encode()).hexdigest()
    for prop in preview(offline, current)["proposals"]:
        assert offline.post(API + "/task", json=confirmation(current, prop)).status_code == 409
    assert len(container.kanban.list_tasks()) == 2


def test_private_requests_cannot_echo_note_or_bypass_gate(offline, container, monkeypatch):
    source = note(container, "Защита", "Обещание: Проверить заметку")
    body = confirmation(source, preview(offline, source)["proposals"][0])
    for endpoint, data in (("/analyze", source), ("/task", body)):
        marker = "PRIVATE_SYNTHETIC_TEXT"
        bad = offline.post(API + endpoint, json={**data, "raw_text": marker})
        assert bad.status_code == 422 and marker not in bad.text and bad.headers["cache-control"] == "private, no-store"
        missing = dict(data)
        del missing["brain"]
        assert offline.post(API + endpoint, json=missing).status_code == 422
        assert offline.post(API + endpoint, json={**data, "raw_text": marker * 7000}).status_code == 413
        assert offline.post(API + endpoint, json=data, headers={"Origin": "https://foreign.invalid"}).status_code == 403
    monkeypatch.setattr(container.auth, "login_required", lambda: True)
    assert offline.post(API + "/analyze", json=source).status_code == 401
    assert offline.post(API + "/task", json=body).status_code == 401
    assert not container.kanban.list_tasks()


def test_hidden_markup_and_unbound_actor():
    content = "\n".join([
        "- ~~~yaml", "  Обещание: Пример", "  ~~~", "%%", "Обещание: Скрыто", "%%",
        "<details>", "Обещание: HTML", "</details>", "Я обещаю отправить смету к 12.03.2027.",
        "Вчера обещали ответить до пятницы.",
    ])
    rows = proposals(parse_note("fixture", "a" * 64, content))
    assert [(r["title"], r["owner"], r["due"]) for r in rows] == [
        ("отправить смету", "", "2027-03-12"), ("ответить до пятницы", "", ""),
    ]


def test_decisions_each_change_has_one_cited_reason(offline, container):
    common = "Клиент: Север\nРабота: Окна\n"
    source = note(container, "Первый", common + "Дата: 01.03.2027\nРешение: Сосна\nПричина: Цена")
    note(container, "Правка", common + "Дата: 02.03.2027\nРешение: Сосна\nИзменение: Срок увеличен")
    note(container, "Второй", common + "Дата: 03.03.2027\nРешение: Сосна\nПричина: Есть в наличии")
    note(container, "Проверка", common + "Дата: 04.03.2027\nРешение: Сосна\nИзменение: Нет в наличии")
    decisions = preview(offline, source)["decisions"]
    assert {d["reason"]: [u["text"] for u in d["changes"]] for d in decisions} == {
        "Цена": ["Срок увеличен"], "Есть в наличии": ["Нет в наличии"],
    }


def test_ambiguous_local_write_does_not_repeat_or_leak(offline, container, monkeypatch):
    source = note(container, "Сбой", "Клиент: Юг\nОбещание: Проверить размеры")
    body = confirmation(source, preview(offline, source)["proposals"][0])
    actual_create = container.kanban.create_manual_task
    calls = []

    def disconnect_after_commit(**kwargs):
        calls.append(1)
        actual_create(**kwargs)
        raise sqlite3.OperationalError("PRIVATE_SYNTHETIC_DB_DETAIL")

    with monkeypatch.context() as patch:
        patch.setattr(container.kanban, "create_manual_task", disconnect_after_commit)
        response = offline.post(API + "/task", json=body)
        assert response.status_code == 503 and "PRIVATE_SYNTHETIC_DB_DETAIL" not in response.text
        assert len(calls) == 1 and len(container.kanban.list_tasks()) == 1
    assert offline.post(API + "/task", json=body).json()["duplicate"] is True
    assert len(container.kanban.list_tasks()) == 1

    def unavailable(**kwargs):
        raise sqlite3.OperationalError("PRIVATE_SYNTHETIC_DB_DETAIL")

    monkeypatch.setattr(container.kanban, "list_tasks", unavailable)
    result = preview(offline, source)
    assert result["proposals"] and any("Доска задач недоступна" in w for w in result["warnings"])


def test_restart_keeps_manual_card_no_second_route(offline, container, project_root):
    from app.container import AppContainer

    source = note(container, "Перезапуск", "Клиент: Тест\nОбещание: Сверить размер")
    body = confirmation(source, preview(offline, source)["proposals"][0])
    bypass = offline.post("/api/work/tasks", json={"title": "Не подтверждено", "route": "personal-manual"})
    assert bypass.status_code == 400 and not container.kanban.list_tasks()
    original = offline.post(API + "/task", json=body).json()
    reopened = AppContainer.build(
        code_dir=project_root, state_dir=container.paths.state_dir,
        brains_dir=container.paths.brains_dir, force_login=False,
    )
    with TestClient(create_app(reopened, enable_scheduler=False)) as client:
        assert client.post(API + "/task", json=body).json() == {"id": original["id"], "duplicate": True}
        assert len(reopened.kanban.list_tasks()) == 1
        assert reopened.kanban.claim_next(BRAIN) is None
        assert client.post(f"/api/work/tasks/{original['id']}/run").status_code == 409
