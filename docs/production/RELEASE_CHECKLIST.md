# Jarvis OS — Release Checklist (`v1.0.0-rc.1`)

- [x] Все P0-проблемы в `BACKLOG.md` закрыты (`P0-01`..`P0-05`).
- [x] Все P1-проблемы в `BACKLOG.md` закрыты (`P1-02`..`P1-07`).
- [x] `225` тестов `pytest -q` проходят без ошибок.
- [x] Сборка `dashboard` (`npm run build`: `tsc -b && vite build`) проходит без ошибок.
- [x] TypeScript-проверка `mobile` (`npx tsc --noEmit`) проходит без ошибок.
- [x] Проверен encrypted backup и восстановление `state/` и `brains/` на отдельной чистой инсталляции (`tests/test_backup_restore_pr08.py`).
- [x] Проверены `/health`, `/ready`, `/api/system/status`, `/api/system/diagnostics`.
- [ ] Live `docker build` + runtime smoke-тест контейнера (ожидает выполнения в CI / среде с Docker).
- [ ] `mobile` `npx expo lint` (ожидает установки `eslint` / `eslint-config-expo` в среде с сетью).
- [ ] Live GitHub Actions CI run на `v1.0.0-rc.1`.
