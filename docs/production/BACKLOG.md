# Jarvis OS — Production Backlog

| ID | Приоритет | Описание | Затронутые файлы | Статус |
|---|---|---|---|---|
| P0-01 | P0 | Исправить регрессию в `test_composio_social.py` (проверять оба состояния: с ключом и без ключа) | `tests/test_composio_social.py` | DONE |
| P0-02 | P0 | Подключить `container.integrations.triggers.start()` и `stop()` в `lifespan` | `backend/app/main.py` | DONE |
| P1-01 | P1 | Unified Security Gateway (L0-L5) и единый Approval Center | `backend/app/hub/permissions.py` | DONE |
| P1-02 | P1 | Durable Job Queue (heartbeat, lease recovery, DLQ) | `backend/app/runtime/kanban.py` | DONE |
| P1-03 | P1 | AI Budget Controller (тарифы, лимиты, блокировка при превышении) | `backend/app/runtime/usage.py` | DONE |
| P2-01 | P2 | Embedding Provider Interface (BGE-M3 / E5 / Qwen) | `backend/app/brain/hybrid_search.py` | DONE |
