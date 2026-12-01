# Jarvis OS — Technical Audit (Stage 0)

**Дата аудита:** 2026-12-01  
**Базовый коммит:** `ea42e2f` (`main`)

## 1. Результаты автоматических проверок

- **Backend pytest (`171` тестов):** `170 passed`, `1 failed` (`tests/test_composio_social.py::test_composio_social_plugin_tools_and_permissions` — регрессия после скрытия `composio_*` при пустом ключе Composio).
- **Dashboard (`npm run build`):** `vite build` и `tsc -b` проходят без ошибок.

## 2. Инвентаризация подсистем

| Подсистема | Статус | Примечание |
|---|---|---|
| FastAPI Backend & AppContainer | IMPLEMENTED | `backend/app/main.py`, `backend/app/container.py` |
| React / TypeScript Dashboard | VERIFIED | Сборка `npm run build` успешна |
| Jarvis Integration Engine (24 провайдера, 92 действия) | VERIFIED | `tests/test_integrations_engine.py`: 25/25 passed |
| TriggerEngine | BROKEN / PARTIAL | Имеет `start()` / `stop()`, но не подключен к `main.py` lifespan |
| Composio Social Plugin | BROKEN | Тест `test_composio_social_plugin_tools_and_permissions` падает при пустом ключе |
| Second Brain & Hybrid Search | IMPLEMENTED | `LocalDenseEmbeddingProvider` использует хеширование (нужен Embedding Provider Interface) |
| Kanban / Loops / Reminders | IMPLEMENTED | Требуется Durable Job Queue с lease/heartbeat |
| Security & Approval Manager | PARTIAL | Требуется Unified Security Gateway и sandbox-изоляция |
| Commercial Layer / Multi-User | PLANNED | Не реализовано |

## 3. Ключевые выявленные проблемы

- **P0-01:** `tests/test_composio_social.py` падает из-за скрытия `composio_*` при отсутствии `composio_api_key`.
- **P0-02:** `TriggerEngine` не запускается и не останавливается в `lifespan` (`backend/app/main.py`).
- **P1-01:** Отсутствует единый Security Gateway и проверка L0-L5 для всех путей вызова инструментов.
- **P1-02:** Фоновые задачи (`kanban`, `loops`) не имеют Durable Job Queue с heartbeat и lease recovery.
