# Регламент интеграции `ego(lite)` / `ego-browser` в разработку Jarvis OS

Этот документ описывает стандартизированный процесс использования **ego(lite)** ([lite.ego.app](https://lite.ego.app/)) и Python-моста [ego_bridge.py](file:///Users/assassin05/Repa/jarvis-os/scripts/ego_bridge.py) для локального UI-тестирования, отладки и работы с авторизованными ресурсами без избыточного расхода токенов.

---

## Подготовка окружения

1. **Клонированный репозиторий `citrolabs/ego-lite`:** хранится локально в `vendor/ego-lite/` (исключён из Git через `.gitignore`).
2. **Установка macOS-приложения и бинарника `ego-browser`:**
   ```bash
   ./scripts/run_ego_browser.sh --install
   ```
   После открытия `ego lite.app` завершите первичную настройку в GUI (при желании импортируйте cookies и логины из Chrome — тогда агенту будут доступны ваши авторизованные сессии, при этом работа агента изолируется в отдельном `TaskSpace`).
3. **Проверка готовности:**
   ```bash
   ./scripts/run_ego_browser.sh --check
   ```

---

## Сценарий А: Local UI Testing (сборка + рендеринг + консольные ошибки)

Используется перед коммитом изменений во фронтенде (`dashboard/`).

1. Сборка и проверка TypeScript:
   ```bash
   cd dashboard && npm ci && npm run build && cd ..
   ```
2. Запуск локального preview-сервера или полного Jarvis OS (`http://127.0.0.1:7777` или Vite `http://127.0.0.1:4173`).
3. Автоматическая проверка через `ego_bridge.py`:
   ```bash
   .venv/bin/python scripts/ego_bridge.py \
     --url http://127.0.0.1:7777 \
     --space jarvis-local-ui-qa \
     --screenshot /tmp/jarvis-ui-check.png
   ```
4. **Критерии прохождения:**
   - `dom.bodyTextLen > 0` и `dom.rootHtmlLen > 0` (нет белого экрана / падения React).
   - `dom.scrollOverflowX === false` (нет горизонтального переполнения страницы).
   - В `events` отсутствуют необработанные runtime JS-ошибки и ответы `5xx`.

---

## Сценарий Б: Bugfix & DOM Inspection (воспроизведение и сбор артефактов)

Используется при расследовании багов вёрстки, WebSocket-соединений, тёмной/светлой темы и i18n (`RU`/`EN`/`PL`).

1. Откройте изолированный `TaskSpace` через `EgoBrowserBridge(space_name="bug-investigation")`.
2. Перейдите на проблемный URL (`navigate(...)`).
3. Соберите облегчённый слепок DOM (`get_dom_snapshot(max_chars=12000)`) — он содержит структурные `ref`-метки (`@1`, `@2`, ...) и текстовую иерархию без «сырого» HTML-шума, что экономит токены ИИ.
4. Зафиксируйте состояние экрана и события консоли:
   - `get_console_and_page_errors()` — проверяет ошибки рендера и сетевые события.
   - `take_screenshot("/abs/path/bug-before.png")` — сохраняет визуальное доказательство до фикса.
5. После исправления повторите шаг 3–4 в том же `TaskSpace` (повторный запуск не пересоздаёт вкладку с нуля) и вызовите `close()` (`task.finish({ keep: [] })`).

---

## Сценарий В: Auth-Protected Docs & Developer Consoles

Используется для чтения документации, требующей авторизации (Google Cloud Console, Meta Developers, GitHub private/settings, Stripe/bePaid dashboards, внутренняя админка `assasin-jarvis.duckdns.org`).

1. Запустите `ego lite.app` с импортированным профилем Chrome (cookies, SSO, OAuth-сессии уже активны).
2. Вызовите `ego.start_session()` и `ego.navigate("https://...")`.
   - Ваши личные вкладки в обычном пространстве браузера не затрагиваются.
   - Если сайт всё же запросил повторный вход, 2FA или CAPTCHA, не передавайте пароли через ИИ-агента: передайте управление пользователю (`task.handOff()` в `ego-browser nodejs`), дождитесь подтверждения входа и продолжите чтение в том же `TaskSpace`.
3. Извлекайте только нужный фрагмент документации через `ego.get_dom_snapshot(max_chars=16000)` вместо загрузки целых HTML-страниц.

---

## Правила безопасности

- Все пути для `take_screenshot(path)` передаются в абсолютном виде (обрабатывается автоматически через `Path(path).resolve()` в `EgoBrowserBridge`).
- Не передавайте в логах токены, cookies или секреты из `.env`.
- По завершении задачи всегда используйте контекстный менеджер `with EgoBrowserBridge(...) as ego:` или `ego.close()`, чтобы не оставлять висящих вкладок и процессов `ego-browser`.
