# Jarvis OS — Test Matrix

| Набор тестов | Команда | Последний результат |
|---|---|---|
| Backend Full Suite | `.venv/bin/pytest -q` | 179 passed |
| Core Reliability (Health & Circuit Breaker) | `.venv/bin/pytest tests/test_core_reliability.py -q` | 2 passed |
| Durable Job Queue | `.venv/bin/pytest tests/test_durable_queue.py -q` | 1 passed |
| Security Levels (L0-L5) | `.venv/bin/pytest tests/test_security_levels.py -q` | 1 passed |
| AI Budget Controller | `.venv/bin/pytest tests/test_budget_controller.py -q` | 1 passed |
| Embedding Provider Interface | `.venv/bin/pytest tests/test_embedding_provider.py -q` | 1 passed |
| Persisted Event Bus | `.venv/bin/pytest tests/test_event_bus.py -q` | 1 passed |
| Commercial Entitlements | `.venv/bin/pytest tests/test_commercial_entitlements.py -q` | 1 passed |
| Integration Engine | `.venv/bin/pytest tests/test_integrations_engine.py` | 25 passed |
| Dashboard Build | `cd dashboard && npm run build` | Passed |
