# Jarvis OS — Test Matrix

| Набор тестов | Команда | Последний результат |
|---|---|---|
| Backend Full Suite | `.venv/bin/pytest -q` | 174 passed in 27.96s |
| Core Reliability (Health & Circuit Breaker) | `.venv/bin/pytest tests/test_core_reliability.py -q` | 2 passed |
| Durable Job Queue | `.venv/bin/pytest tests/test_durable_queue.py -q` | 1 passed |
| Integration Engine | `.venv/bin/pytest tests/test_integrations_engine.py` | 25 passed |
| Dashboard Build | `cd dashboard && npm run build` | Passed |
