# Jarvis OS — Test Matrix

| Набор тестов / Проверок | Команда | Последний результат (HEAD `77ccb71`, 2026-12-02) |
|---|---|---|
| Backend Full Suite | `.venv/bin/pytest -q` | `225 passed in 34.56s` |
| Unified Security Gateway (PR-02) | `.venv/bin/pytest tests/test_security_gateway_pr02.py -q` | `5 passed` |
| Persistent Approval Center (PR-03) | `.venv/bin/pytest tests/test_approval_persistence_pr03.py -q` | `4 passed` |
| Auth, Secrets & Sandbox (PR-04) | `.venv/bin/pytest tests/test_auth_secrets_sandbox_pr04.py -q` | `6 passed` |
| Durable Execution Engine (PR-05) | `.venv/bin/pytest tests/test_durable_execution_pr05.py -q` | `4 passed` |
| Durable Event Bus (PR-06) | `.venv/bin/pytest tests/test_durable_event_bus_pr06.py -q` | `3 passed` |
| Docker Hardening (PR-07) | `.venv/bin/pytest tests/test_docker_hardening_pr07.py -q` | `3 passed` |
| Backup & Restore (PR-08) | `.venv/bin/pytest tests/test_backup_restore_pr08.py -q` | `3 passed` |
| AI Budget Controller (PR-09) | `.venv/bin/pytest tests/test_budget_controller_pr09.py -q` | `3 passed` |
| Integration Engine Hardening (PR-10) | `.venv/bin/pytest tests/test_integrations_hardening_pr10.py -q` | `4 passed` |
| Second Brain & Neural RAG (PR-11) | `.venv/bin/pytest tests/test_neural_rag_pr11.py -q` | `4 passed` |
| Observability & Reliability (PR-12) | `.venv/bin/pytest tests/test_observability_pr12.py -q` | `3 passed` |
| Core Reliability (Health & Circuit Breaker) | `.venv/bin/pytest tests/test_core_reliability.py -q` | Included in 179 passed |
| Durable Job Queue | `.venv/bin/pytest tests/test_durable_queue.py -q` | Included in 179 passed |
| Security Levels (L0-L5) | `.venv/bin/pytest tests/test_security_levels.py -q` | Included in 179 passed |
| AI Budget Controller | `.venv/bin/pytest tests/test_budget_controller.py -q` | Included in 179 passed |
| Embedding Provider Interface | `.venv/bin/pytest tests/test_embedding_provider.py -q` | Included in 179 passed |
| Persisted Event Bus | `.venv/bin/pytest tests/test_event_bus.py -q` | Included in 179 passed |
| Commercial Entitlements | `.venv/bin/pytest tests/test_commercial_entitlements.py -q` | Included in 179 passed |
| Integration Engine | `.venv/bin/pytest tests/test_integrations_engine.py -q` | Included in 179 passed |
| Dashboard Build (`tsc -b && vite build`) | `cd dashboard && npm run build` | Passed (1.77s, 61 i18n keys EN/RU/PL) |
| Mobile TypeScript Check | `cd mobile && npx tsc --noEmit` | Passed (exit 0) |
| Mobile ESLint | `cd mobile && npx expo lint` | BLOCKED (no ESLint config) |
| Docker Build | `docker build .` | BLOCKED (`docker not found` locally) |
