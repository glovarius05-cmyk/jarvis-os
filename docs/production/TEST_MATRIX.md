# Jarvis OS — Test Matrix

| Набор тестов | Команда | Последний результат |
|---|---|---|
| Backend Full Suite | `.venv/bin/pytest -q` | 173 passed in 27.68s |
| Core Reliability (Health & Circuit Breaker) | `.venv/bin/pytest tests/test_core_reliability.py -q` | 2 passed |
| Integration Engine | `.venv/bin/pytest tests/test_integrations_engine.py` | 25 passed |
| Dashboard Build | `cd dashboard && npm run build` | Passed |
