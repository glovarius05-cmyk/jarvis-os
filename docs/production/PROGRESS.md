# Jarvis OS — Production Progress Log

## Текущий этап
- **Stage:** `v1.0.0` (Production Ready — все release gates пройдены)
- **Baseline Commit:** `d005562` (`main`)

## Журнал выполненных работ

### 2026-12-03 — `v1.0.0` GA
- Все 5 CI-джоб GitHub Actions (`backend-tests`, `dashboard-build`, `mobile-checks`, `secret-scan`, `docker-smoke-and-scan`) пройдены на `main` (run `47073593164`).
- Подтверждены на сервере `npx expo lint --quiet`, `npx tsc --noEmit`, `scripts/smoke_rc.py` (`smoke_passed: True`) и сборка Android APK (`Build Android APK #15`).
- Версия `APP_VERSION` обновлена до `"1.0.0"`, обновлены `CHANGELOG.md` и `docs/production/RELEASE_CHECKLIST.md`.

### 2026-12-02 — PR-16 (Release Candidate `v1.0.0-rc.1`)
- Обновлена версия `APP_VERSION = "1.0.0-rc.1"` в `backend/app/__init__.py`.
- Обновлён `README.md` (удалены placeholder GitHub URLs, актуализировано число тестов `225`, описаны ограничения редакций Community/Personal/Professional/Business/Enterprise).
- Созданы `SECURITY.md`, `CHANGELOG.md`, `INSTALL.md`, `TROUBLESHOOTING.md`, обновлён `docs/production/RELEASE_CHECKLIST.md`.
- Финальный прогон: `.venv/bin/pytest -q` (`225 passed`), `dashboard` `npm run build` (Passed), `mobile` `npx tsc --noEmit` (Passed). Live Docker build/smoke и `npx expo lint` остаются `BLOCKED` в локальном sandbox.

### 2026-12-02 — PR-15 (Quality Gates & Release Pipeline)
- Расширен `.github/workflows/ci.yml`: добавлены `ruff`, `pytest-cov` (порог >=90% для критических security-модулей), `pip-audit`, `npm audit`, `mobile-checks` (`tsc --noEmit`), `secret-scan` (Gitleaks), `docker-smoke-and-scan` (Docker build/smoke + Trivy + SPDX SBOM + артефакты).
- Добавлен нагрузочный benchmark-тест `tests/test_load_benchmark_pr15.py` (раздельный замер локального HTTP/DB и задержки LLM) и контрактный тест CI `tests/test_ci_quality_gates_pr15.py`.

### 2026-12-02 — PR-14 (Mobile Stability)
- Отключен глобальный cleartext HTTP в production Android-сборках (`mobile/plugins/withCleartextTraffic.js` ставит `android:usesCleartextTraffic="false"` по умолчанию; локальный HTTP разрешается только при `JARVIS_ALLOW_CLEARTEXT=1`).
- Усилен `mobile/src/api/client.ts`: `https://` по умолчанию для удалённых хостов (`http://` только для loopback), добавлены `isCleartextRemoteUrl` и `onUnauthorized` (обработка 401/истечения токена).
- Удален захардкоженный сторонний IP `202.71.13.37` из `mobile/src/screens/ServerSetupScreen.tsx`.
- Проверен `cd mobile && npx tsc --noEmit` (exit 0) и контрактные тесты `tests/test_mobile_security_pr14.py` (`2 passed`); `npx expo lint` и нативные Android/iOS сборки в данном окружении не запускались (`BLOCKED`).

### 2026-12-02 — PR-13 (Dashboard & GOLD Design System)
- Создан унифицированный компонент состояний `StateView` (`dashboard/src/components/ui/StateView.tsx`) на токенах GOLD (`loading`, `empty`, `error`, `disabled`, `pending`, `offline`, `success`, `role="alert"`/`status`).
- Расширен `StatusBadge` (`dashboard/src/components/ui/StatusBadge.tsx`) статусами `pending`, `approved`, `rejected`, `denied`, `expired`, `consumed`, `reconciliation_required`, `offline`, `degraded`, `ready`, `success`, `disabled`.
- Обновлён `dashboard/src/api/client.ts`: добавлены `getDiagnostics`, `listBackups`, `createBackup`, `restoreBackup` и строгая типизация `executeIntegrationTool`.
- В `dashboard/src/components/LearnUsageView.tsx` добавлена секция System Health, Approvals History & Backups.
- Синхронизированы переводы EN/RU/PL (`61` ключ, добавлен `chat.micStartTitle`).
- Проверена сборка `cd dashboard && npm run build` (`1.77s`).

### 2026-12-02 — PR-12 (Observability & Reliability, `P2-02`)
- Расширен `backend/app/runtime/telemetry.py`: `set_correlation_context` / `get_correlation_context` (`request_id`, `operation_id`, `task_id`, `correlation_id`), `log_structured` с `redact_payload`, и `TraceStore.get_observability_metrics()`.
- В `SecurityMiddleware` (`backend/app/security/middleware.py`) добавлены `X-Request-ID` и `X-Correlation-ID`.
- В `backend/app/api/routes/health.py` разделены `/health` (liveness), `/ready` (readiness без утечки исключений, проверка `vault`, `database`, `approvals`, `event_bus`, `kanban`) и защищённый `/api/system/diagnostics` (queue depth/latency, event delivery, model latency, provider errors, budget, backups).
- Устранено бесследное подавление исключений в `_scheduler_loop` (`backend/app/main.py`) и `_record_audit` (`backend/app/integrations/executor.py`), исправлена ошибка `list_tasks(brain=None)` в `kanban.py`.
- Добавлены тесты `tests/test_observability_pr12.py` (`3 passed`), полный набор: `221 passed in 31.73s`.

### 2026-12-02 — PR-11 (Second Brain & Neural RAG, `P2-01`)
- Расширен `backend/app/brain/hybrid_search.py`: добавлены `OpenAICompatEmbeddingProvider` (BGE-M3 / multilingual-E5 / Qwen Embedding через `/embeddings` без тяжёлых зависимостей), `build_embedding_provider` с `local-hash-384` fallback, `embedder_fingerprint`, `INDEX_SCHEMA_VERSION = 2`, таблица `index_meta`, `check_index_compatibility()`, `atomic_reindex_brain()`, опциональный `rerank`, `build_rag_context()` с бюджетом и `sanitize_untrusted_content`, а также `evaluate_retrieval()` (Recall@K, MRR).
- Добавлена конфликтобезопасная запись `VaultManager.write_text_safe()` (`VaultConflictError` при внешнем изменении `mtime`/`sha256`) в `backend/app/brain/vault.py`.
- Добавлены тесты `tests/test_neural_rag_pr11.py` (`4 passed`), полный набор: `218 passed in 31.19s`.

### 2026-12-02 — PR-10 (Integration Engine Hardening, `P1-07`)
- Добавлены `ExecutionOutcome` (`success | denied | failed | reconciliation_required`), `IntegrationExecutionResult` и `ProviderMeta.maturity` в `backend/app/integrations/models.py`.
- Доработан `IntegrationExecutor` (`backend/app/integrations/executor.py`): single-flight token refresh (`asyncio.Lock` per `account_id`), требование явного `account_id` при неоднозначности `WRITE`/`SENSITIVE` операций, валидация `required` параметров и OAuth scopes, таймауты провайдеров, безопасные ретраи только для `READ`, переход в `reconciliation_required` при неоднозначном сбое `WRITE`/`SENSITIVE` и редактирование аргументов в аудите через `redact_payload`.
- Обновлены `IntegrationService.execute_action_structured` (`backend/app/integrations/service.py`) и `POST /api/integrations/tools/execute` (`backend/app/api/routes/integrations.py`) — отказ в согласовании (`denied`) теперь возвращает `ok: false, status: "denied"`.
- Добавлены контрактные и hardening-тесты `tests/test_integrations_hardening_pr10.py` (`4 passed`), полный набор: `214 passed in 30.24s`.

### 2026-12-02 — PR-09 (AI Budget Controller, `P1-03`)
- Расширен `UsageStore` (`backend/app/runtime/usage.py`): добавлены `per_task_limit_usd`, `per_agent_limit_usd`, `max_tool_iterations`, `max_task_duration_s`, `alert_threshold_pct`, concurrency-safe резервация (`reserve_budget` под `BEGIN IMMEDIATE`), `reconcile_reservation`, `release_reservation`, настройка тарифов (`set_pricing`/`get_pricing`), `list_history` с флагом `is_estimated` и `get_alerts`.
- Создан `BudgetEnforcedEngine` в `backend/app/engines/router.py` и подключен `engine_router.set_usage(usage)` в `backend/app/container.py` — обязательная проверка и резервация бюджета перед модельными вызовами во всех путях.
- Добавлены тесты `tests/test_budget_controller_pr09.py` (`3 passed`), полный набор: `210 passed in 28.97s`.

### 2026-12-02 — PR-08 (Backup, Restore & Migrations, `P1-06`)
- Создан `BackupManager` (`backend/app/runtime/backup.py`) с использованием SQLite Online Backup API (`sqlite3.Connection.backup`) для транзакционно согласованных снимков активных БД (включая WAL), копированием Obsidian vaults (включая `.git`), настроек, журналов миграций и ключей шифрования.
- Добавлены `manifest.json`, SHA-256 контрольные суммы для каждого файла, опциональное шифрование архива (PBKDF2-HMAC-SHA256 + Fernet `JBACKUP1`), retention (`prune_backups`), `validate_backup` и `restore_backup(..., dry_run=True)`.
- Подключен к `AppContainer` (`container.backup`) и эндпоинтам `/api/system/backups`, `/api/system/backup`, `/api/system/restore` в `backend/app/api/routes/health.py`.
- Протестировано восстановление на отдельной чистой инсталляции (`tests/test_backup_restore_pr08.py`: `3 passed`), полный набор: `207 passed in 29.50s`.

### 2026-12-02 — PR-07 (Docker Hardening, `P1-05`)
- Усилен `Dockerfile`: non-root пользователь `jarvis` (`10001`), права на `/data/state` и `/brains`, `STOPSIGNAL SIGTERM`, `HEALTHCHECK`, `--workers 1 --timeout-graceful-shutdown 25`, `JARVIS_ENV=production`.
- Создан `.dockerignore` и `deploy/Caddyfile` (HTTPS reverse proxy).
- Усилен `docker-compose.yml`: loopback binding `127.0.0.1:...`, `cap_drop: [ALL]`, `no-new-privileges:true`, `pids_limit`, `mem_limit`, `cpus`, `healthcheck`, `stop_grace_period: 30s`, профиль `production` с Caddy proxy; сохранены volumes `jarvis_state` и `jarvis_brains`.
- Добавлены контрактные тесты `tests/test_docker_hardening_pr07.py` (`3 passed`); реальный `docker build` заблокирован отсутствием `docker` в локальном окружении.

### 2026-12-02 — PR-06 (Durable Event Bus, `P1-04`)
- Доработан `EventBus` (`backend/app/runtime/event_bus.py`): добавлена таблица `event_deliveries` (per-consumer state `pending/claimed/delivered/retry/dlq`, atomic claiming, retries + exponential backoff, consumer idempotency, `recover_stale_claims`, `replay_dlq`, `list_dlq`, `prune_old_events`, `schema_version`).
- Реализована таблица `event_outbox` (`enqueue_outbox`, `flush_outbox`) и фоновый цикл `start()`/`stop()` с корректным завершением.
- Интегрирован `event_bus` в `AppContainer` (`backend/app/container.py`, публикация событий `ApprovalManager` через outbox) и `lifespan` (`backend/app/main.py`).
- Добавлены тесты `tests/test_durable_event_bus_pr06.py` (`3 passed`), полный набор: `201 passed in 27.51s`.

### 2026-12-02 — PR-05 (Durable Execution Engine, `P1-02`)
- Расширен `KanbanRuntime` (`backend/app/runtime/kanban.py`): добавлены `lease_owner`, монотонный `fencing_token`, `next_run_at` и `schedule_retry()` с exponential backoff и dead-letter (`blocked`).
- Интегрированы фоновый heartbeat (`_heartbeat_loop`), поэтапные checkpoints (`specifier` -> `worker` -> `acceptance`) и защита от перезаписи результата устаревшим `fencing_token` в `execute_task`, а также корректная обработка `asyncio.CancelledError`.
- Реализована таблица `execution_ledger` (`begin_operation`, `complete_operation`, `mark_operation_reconciliation_required`, `fail_operation`, `execute_with_ledger`) со стабильными `operation_id` и `idempotency_key`.
- Добавлены тесты `tests/test_durable_execution_pr05.py` (`4 passed`), полный набор: `198 passed in 29.58s`.

### 2026-12-02 — PR-04 (Auth, Secret Management & Sandbox, `P0-05`)
- Внедрено хранение SHA-256 хешей сессионных токенов в `.sessions.json` и `revoke_all_sessions()` (`backend/app/security/auth.py`, `POST /api/auth/revoke-all`).
- Добавлена обязательная аутентификация в production-профиле (`JARVIS_ENV=production`) и контроль доверенных proxy (`JARVIS_TRUSTED_PROXIES`) для `x-forwarded-proto` (`backend/app/security/middleware.py`, `backend/app/container.py`, `backend/app/api/routes/auth.py`).
- Добавлена проверка `Origin` для WebSocket (`/ws/chat`, `/ws/voice/live`, отказ с кодом `4403`).
- Реализована ротация ключей шифрования в `SecretStore` через `MultiFernet` (`rotate_key()`, `reencrypt()` в `backend/app/security/secrets.py`).
- Создан централизованный модуль редактирования секретов `backend/app/security/redaction.py` (`redact_text`, `redact_payload`), подключен в `terminal.py` и `voice_live.py` (удалено логирование сырых аргументов/результатов).
- Отключен неизолированный локальный shell (`/api/terminal/exec`) в production-профиле без Docker sandbox.
- Добавлены тесты `tests/test_auth_secrets_sandbox_pr04.py` (`6 passed`), полный набор: `194 passed in 28.52s`.

### 2026-12-02 — PR-03 (Persistent Approval Center, `P0-04`)
- Переведен `ApprovalManager` (`backend/app/hub/approval.py`) на SQLite-персистентность (`approvals.sqlite3`, WAL mode) без дублирующей подсистемы; подключен `state_dir=paths.state_dir` в `backend/app/container.py`.
- Реализованы состояния `pending`, `approved`, `rejected`, `expired`, `cancelled`, `consumed` и все обязательные поля (`approval_id`, `actor_id`, `operation_id`, `account_id`, `session_id`, `risk_level`, `canonical_args_hash`, `created_at`, `expires_at`, `resolved_at`, `decision`, `audit_metadata`).
- Реализовано одноразовое потребление `consume()` с проверкой `canonical_args_hash` и безопасный recovery при рестарте (`_recover_on_startup` переводит зависшие `pending` в `expired` с `decision='expired_on_restart'`, не исполняя их автоматически).
- Добавлены REST-эндпоинты `GET /api/hub/approvals/history` и `POST /api/hub/approvals/{approval_id}/cancel`, а также методы в `dashboard/src/api/client.ts` и `mobile/src/api/client.ts`.
- Добавлены тесты `tests/test_approval_persistence_pr03.py` (`4 passed`).

### 2026-12-02 — PR-01 (Baseline Re-Audit) и PR-02 (Unified Security Gateway)
- **PR-01:** Проведен повторный аудит актуального HEAD `77ccb71` (`.venv/bin/pytest -q`: `179 passed in 23.68s`; `dashboard` `npm run build`: Passed; `mobile` `npx tsc --noEmit`: Passed; `npx expo lint` и `docker build` заблокированы отсутствием ESLint-конфига / `docker` в окружении). Переоткрыты задачи `P1-02`, `P1-03`, `P1-04`, `P2-01` в `BACKLOG.md`.
- **PR-02 (`P0-03`):**
  - Добавлен единый `ExecutionContext` и `evaluate_security_gate` (L0–L5) в `backend/app/hub/permissions.py`; неизвестные `run_mode` теперь безопасно понижаются до `PermLevel.READONLY` / `SecurityLevel.L0_OBSERVE` (`suggest`).
  - Устранен fail-open в `IntegrationPolicy.check_approval` (`backend/app/integrations/policy.py`) и `MCPHubGateway.call_tool` (`backend/app/hub/gateway.py`): при отсутствии `ApprovalManager` чувствительные и требующие подтверждения операции отклоняются.
  - Запрещен обход `RiskLevel.SENSITIVE` и деструктивных действий через `auto_approve_tools`.
  - Устранен принудительный `run_mode="full"` в `voice_live.py`, `telegram.py`, `v1_compat.py` и fallback `"full"` в `chat_runtime.py`.
  - Добавлены негативные и позитивные тесты `tests/test_security_gateway_pr02.py` (`.venv/bin/pytest -q`: `184 passed in 17.90s`).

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
- **Выполнен PR-05 (ЭТАП 2: Unified Security Gateway L0-L5, `P1-01`):**
  - Добавлен `SecurityLevel` (`L0_OBSERVE`..`L5_ADMINISTRATOR`) с адаптером к `PermLevel` и проверкой `requires_approval()` в `backend/app/hub/permissions.py`.
  - Добавлен тест `tests/test_security_levels.py` (1/1 passed).
- **Выполнен PR-08 (ЭТАП 12: AI Budget Controller, `P1-03`):**
  - Расширен `UsageStore` (`backend/app/runtime/usage.py`): `set_budget_limits()`, `get_budget_limits()`, `get_spend()`, `check_budget()`.
  - Добавлен тест `tests/test_budget_controller.py` (1/1 passed).
- **Выполнен PR-09 (ЭТАП 4: Embedding Provider Interface, `P2-01`):**
  - Добавлен `EmbeddingProvider` Protocol в `backend/app/brain/hybrid_search.py`; `LocalDenseEmbeddingProvider` сохранен как lightweight fallback (`model_id="local-hash-384"`), `HybridIndexStore` поддерживает подключаемые embedder-провайдеры.
  - Добавлен тест `tests/test_embedding_provider.py` (1/1 passed).
- **Выполнен PR-12 (ЭТАП 6: Persisted Event Bus):**
  - Реализован `EventBus` (`backend/app/runtime/event_bus.py`) с хранением событий в SQLite (`events.sqlite3`), дедупликацией по `dedup_key`, маршрутизацией (`subscribe` + wildcard `*`) и отслеживанием доставки.
  - Добавлен тест `tests/test_event_bus.py` (1/1 passed).
- **Выполнен PR-21 (ЭТАП 13: Commercial Entitlements):**
  - Реализованы `Edition` (`community`..`enterprise`) и `EntitlementService` (`backend/app/commercial/entitlements.py`) с гарантией, что `security`, `audit_log` и `data_export` никогда не блокируются тарифом.
  - Добавлен тест `tests/test_commercial_entitlements.py` (1/1 passed).
- **Выполнен PR-22 (ЭТАП 16: CI/CD & Release Pipeline):**
  - Добавлен GitHub Actions workflow `.github/workflows/ci.yml` для автоматического прогона `pytest -q` и сборки `dashboard` (`npm run build`) на `push` и `pull_request` в `main`.
- **Выполнен GOLD PR-1 (Design Foundation):**
  - Внедрены семантические токены GOLD v1.0 (`dark`/`light`, `prefers-reduced-motion`, `@theme inline`) в `dashboard/src/index.css`.
  - Реализован `ThemeProvider` (`dashboard/src/theme/ThemeProvider.tsx`) с режимами `dark`/`light`/`system` и сохранением в `localStorage`.
  - Добавлены `BrandMark` (`dashboard/src/components/BrandMark.tsx`) и `BrandLockup` (`dashboard/src/components/BrandLockup.tsx`) с SVG-ассетами в `dashboard/public/brand/`.
  - Синхронизированы токены `mobile/src/constants/theme.ts` с `docs/design/tokens.json` (`GOLD_TOKENS.dark` / `light`).
- **Выполнен GOLD PR-2 (UI Kit):**
  - Созданы базовые доступные UI-компоненты на семантических токенах в `dashboard/src/components/ui/`: `Button`, `Input`, `Textarea`, `Card`, `Panel`, `CardHeader`, `CardTitle`, `StatusBadge` (со статусами backend), `Dialog`.
- **Выполнен GOLD PR-3 (Dashboard Shell):**
  - В `dashboard/src/App.tsx` интегрированы `BrandMark`, переключатель темы `ThemeCycleButton` (`dark`/`light`/`system`) и семантические токены оболочки (`bg-j-background`, `bg-j-surface`, `border-j-border`, `text-j-text`).
- **Выполнен GOLD PR-4 (Mobile Theme Foundation):**
  - Добавлен `MobileThemeProvider` (`mobile/src/theme/ThemeProvider.tsx`) с поддержкой `dark`/`light`/`system` на базе `GOLD_TOKENS` из `mobile/src/constants/theme.ts` без изменения `bundleIdentifier`/`package`.
- **Выполнен GOLD PR-5 (Voice Identity):**
  - Реализован компонент `JarvisCore` (`dashboard/src/components/JarvisCore.tsx`) с состояниями `idle`, `listening`, `thinking`, `speaking`, `completed`, `error`, поддержкой `prefers-reduced-motion` и явным управлением микрофоном/стопом.
- **Выполнен GOLD PR-6 (Marketing Website):**
  - Реализован публичный лендинг `LandingPage` (`dashboard/src/components/LandingPage.tsx`) со слоганом `Your intelligence. Your infrastructure. Your rules.`, 3 ключевыми возможностями, разделом Architecture & Privacy и обзором редакций `Community`..`Enterprise`.
