# Jarvis OS — Release Checklist (`v1.0.0`)

- [x] Все P0-проблемы в `BACKLOG.md` закрыты (`P0-01`..`P0-05`).
- [x] Все P1-проблемы в `BACKLOG.md` закрыты (`P1-02`..`P1-07`).
- [x] `227+` тестов `pytest -q` проходят без ошибок (включая `>=90%` coverage на `redaction.py` и `secrets.py`).
- [x] Сборка `dashboard` (`npm run build`: `tsc -b && vite build`) проходит без ошибок.
- [x] TypeScript-проверка `mobile` (`npx tsc --noEmit`) проходит без ошибок.
- [x] Проверен encrypted backup и восстановление `state/` и `brains/` на отдельной чистой инсталляции (`tests/test_backup_restore_pr08.py`).
- [x] Проверены `/health`, `/ready`, `/api/system/status`, `/api/system/diagnostics` и E2E `scripts/smoke_rc.py` (`smoke_passed: True`).
- [x] Live `docker build` + runtime smoke-тест контейнера + Trivy scan + SPDX SBOM пройдены в CI (`47073593164`).
- [x] `mobile` `npx expo lint --quiet` (0 ошибок) и `Build Android APK` пройдены.
- [x] Live GitHub Actions CI run на `main` полностью зелёный (`47073593164`: 5/5 jobs passed).
