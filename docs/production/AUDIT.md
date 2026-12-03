# Jarvis OS — Technical Audit (PR-01 Baseline Re-Audit)

**Дата аудита:** 2026-12-02  
**Актуальный HEAD:** `77ccb71` (`main` — `fix(mobile): guard undefined STT transcript.trim() and reduce Gemini Live audio stuttering`)  
**Референсный коммит предыдущего аудита:** `51eadce9f30892c3b7fe2833105fa3b5c49dc92d`

---

## 1. Результаты автоматических проверок (Baseline)

| Проверка | Команда | Фактический результат | Статус |
|---|---|---|---|
| Backend Full Suite | `.venv/bin/pytest -q` | `179 passed in 23.68s` | VERIFIED |
| Dashboard Build | `cd dashboard && npm run build` (`tsc -b && vite build`) | Exit 0 (`dist/assets/index-D02hO_FJ.js`, 1.21s) | VERIFIED |
| Mobile TypeScript | `cd mobile && npx tsc --noEmit` | Exit 0 (no errors) | VERIFIED |
| Mobile ESLint | `cd mobile && npx expo lint` | Интерактивный запрос `No ESLint config found` | BLOCKED |
| Docker Build | `docker build` | `docker not found` в локальном окружении | BLOCKED |
| CI Workflows | `.github/workflows/ci.yml`, `.github/workflows/android-apk.yml` | Настроены (`pytest -q`, `npm run build`, Android APK) | IMPLEMENTED |

---

## 2. Матрица подсистем и доказательства

| Подсистема | Статус | Доказательства и выявленные пробелы |
|---|---|---|
| FastAPI Backend & `AppContainer` | VERIFIED / PARTIAL | `backend/app/main.py`, `backend/app/container.py`; `TriggerEngine` подключен к `lifespan`, но `EventBus` не подключен. |
| Unified Security Gateway (L0–L5) | PARTIAL | `SecurityLevel` определен в `backend/app/hub/permissions.py:19`, но не используется в `MCPHubGateway.call_tool` (`backend/app/hub/gateway.py:220`) и `IntegrationPolicy` (`backend/app/integrations/policy.py:59`). `mode_to_level` (`permissions.py:96-98`) по умолчанию возвращает `PermLevel.FULL` для неизвестных режимов; `chat_runtime.py:193` тоже откатывается на `"full"`. |
| IntegrationPolicy & Approval Gate | BROKEN / PARTIAL | `IntegrationPolicy.check_approval` (`backend/app/integrations/policy.py:98-99`) выполняет fail-open при `self._approval_manager is None` и позволяет `auto_approve_tools` (`policy.py:77-78`) обходить `RiskLevel.SENSITIVE`. `MCPHubGateway.call_tool` (`gateway.py:271`) пропускает проверки при `self._approval_manager is None`. |
| Voice Live / Telegram / OpenAI API Context | PARTIAL | `backend/app/api/routes/voice_live.py:625`, `backend/app/channels/telegram.py:204`, `backend/app/api/routes/v1_compat.py:175-181` жестко задают `run_mode="full"`. `voice_live.py:614,630` логирует аргументы и результаты инструментов без редактирования секретов. |
| ApprovalManager | PARTIAL | `backend/app/hub/approval.py:46-144` хранит запросы только в памяти (`self._pending: dict`), без SQLite-персистентности, хеша канонических аргументов, одноразового `consumed` статуса и привязки к `actor_id`/`operation_id`/`account_id`. |
| Durable Job Queue (`KanbanRuntime`) | PARTIAL | `backend/app/runtime/kanban.py:269,318,360` имеет `claim_next`, `heartbeat`, `save_checkpoint`, `max_attempts`, но не хватает fencing tokens, фонового heartbeat во время выполнения задач и Execution Ledger с `idempotency_key` для внешних операций. |
| Persisted Event Bus (`EventBus`) | PARTIAL | `backend/app/runtime/event_bus.py:38-173` реализован изолированно (не подключен к `AppContainer`/`lifespan`), отсутствуют consumer delivery state, atomic claiming, retries/backoff, replay, DLQ, retention и outbox. |
| AI Budget Controller (`UsageStore`) | PARTIAL | `backend/app/runtime/usage.py:221-235` реализует `check_budget()`, но метод не вызывается перед вызовами моделей в `EngineRouter` или `runtime/`. |
| Jarvis Integration Engine | VERIFIED / PARTIAL | `tests/test_integrations_engine.py` (25 passed). Требуется single-flight token refresh, строгие контракты результатов (`success`/`denied`/`failed`/`reconciliation_required`) и явный выбор аккаунта при неоднозначности. |
| Second Brain & Hybrid Search | IMPLEMENTED | `backend/app/brain/hybrid_search.py` (`EmbeddingProvider` + `LocalDenseEmbeddingProvider` `local-hash-384`); отсутствуют configurable neural providers, fingerprint/schema check, eval dataset. |
| Health & Telemetry | PARTIAL | `backend/app/api/routes/health.py` (`/health`, `/ready`, `/api/system/status`); требуется строгая проверка зависимостей в `/ready` и корреляция `request_id`/`operation_id`. |
| Docker & Deployment | PARTIAL | `Dockerfile` запускает процесс от `root`, отсутствует `.dockerignore`, `HEALTHCHECK`, `cap_drop`, `no-new-privileges`, resource limits (`docker-compose.yml`). |
| React / TypeScript Dashboard (GOLD) | VERIFIED | `cd dashboard && npm run build` проходит успешно; требуется аудит состояний и интеграция Approval Center / Security / Usage. |
| Mobile App (Expo / React Native) | PARTIAL | `npx tsc --noEmit` проходит; `npx expo lint` заблокирован отсутствием ESLint-конфига; требуется аудит cleartext traffic, secure storage и reconnection. |
| Commercial Entitlements | IMPLEMENTED | `backend/app/commercial/entitlements.py` + `tests/test_commercial_entitlements.py`; требуется проверка серверного применения во всех маршрутах. |
