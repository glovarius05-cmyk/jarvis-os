# Jarvis OS — Production Progress Log

## Текущий этап
- **Stage:** ЭТАП 5 (PR-04: Durable Job Queue — `P1-02`) -> ЭТАП 2 (PR-05: Unified Security Gateway — `P1-01`)
- **Baseline Commit:** `ea42e2f`

## Журнал выполненных работ

### 2026-12-01 — ЭТАП 0: Базовый аудит
- Проведен аудит репозитория и запущен полный набор тестов (`.venv/bin/pytest -q`: 170 passed, 1 failed).
- Выявлены P0-проблемы:
  1. `P0-01`: Падение `tests/test_composio_social.py` после скрытия инструментов `composio_*` при пустом ключе.
  2. `P0-02`: `TriggerEngine` не подключен к `lifespan` в `backend/app/main.py`.
- Создана документация `docs/production/`.
- **Закрыты P0-01 и P0-02:**
  - `tests/test_composio_social.py` обновлен для проверки обоих режимов (без ключа и с ключом Composio).
  - `TriggerEngine.start()` и `stop()` подключены к `lifespan` в `backend/app/main.py`.
- **Выполнен PR-03 (ЭТАП 1: Core Reliability & Health Monitoring):**
  - Добавлены `/health`, `/ready`, `/api/ready` и расширен `/api/system/status` в `backend/app/api/routes/health.py`.
  - Реализован `ProviderCircuitBreaker` в `backend/app/engines/fallback.py`.
  - Добавлены тесты `tests/test_core_reliability.py` (2/2 passed), полный набор: 173 passed.
- **Выполнен PR-04 (ЭТАП 5: Durable Job Queue, `P1-02`):**
  - Расширен `KanbanRuntime` (`backend/app/runtime/kanban.py`): `priority`, `max_attempts`, `heartbeat()`, `pause_task()`, `resume_task()`, `save_checkpoint()`, `get_checkpoint()`, защита от бесконечного перезапуска (dead-letter -> `blocked`).
  - Добавлен тест `tests/test_durable_queue.py` (1/1 passed).
