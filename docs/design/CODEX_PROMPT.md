# JARVIS OS — GOLD DESIGN SYSTEM / IMPLEMENTATION PROMPT

Ты — Principal Product Designer, Senior React/TypeScript Engineer, React Native Engineer и Accessibility Engineer. Внедри дизайн-систему GOLD в существующий Jarvis OS (glovarius05-cmyk/jarvis-os). Цель — премиальный, спокойный и профессиональный интерфейс Private Intelligence. Не переписывай приложение, не меняй функциональность, разрешения, API и runtime ради внешнего вида.

## 0. Аудит и источники
- Прочитай актуальные AGENTS.md (включая mobile/AGENTS.md), README, docs/production, зависимости и package scripts. Проверь рабочую ветку и незакоммиченные изменения.
- Изучи dashboard/src/App.tsx, index.css, components, i18n, mobile/src/constants/theme.ts, mobile/App.tsx, mobile/app.json, assets и экраны. Пути подтверждай в актуальной версии репозитория.
- Используй приложенные Brandbook PDF, logos/*.svg, tokens.css и tokens.json как единственный источник визуальных значений. preview.html — иллюстрация, не готовый production frontend. Не заявляй существование новых функций по макету.
- Составь карту существующих экранов, прямых классов amber/zinc и общих компонентов. Зафиксируй исходные скриншоты, команды тестов и baseline ошибок.

## 1. Foundation (PR-1)
- Перенеси tokens.css в общий слой темы dashboard. В Tailwind v4 используй совместимое отображение semantic tokens через @theme inline либо существующую конфигурацию. Не переопределяй глобально utility-классы amber и zinc: мигрируй смысловые роли.
- Введи типизированный ThemeProvider с dark/light/system, локальным сохранением выбора и корректным начальным применением темы без вспышки. Dark — начальный default, если настройки не заданы. Учитывай prefers-color-scheme, prefers-reduced-motion и изменения системной темы.
- Manrope (400/500/600/700) и JetBrains Mono (400/500), кириллица и латиница. Подключай локальные лицензированные файлы, проверяй источники и OFL/лицензии; если их нет, используй системный fallback. Не скачивай и не коммить случайные файлы шрифтов. Применяй font-display: swap, tabular-nums для метрик.
- Введи BrandMark и BrandLockup с SVG из комплекта; адаптируй цветовую версию под тему. Alt для смыслового изображения, aria-hidden для декоративного. Логотип от 32 CSS px; favicon использует усиленную версию. Не изменяй геометрию знака.
- Добавь брендовые ассеты в существующий pipeline web/mobile. Для Expo экспортируй PNG из SVG: иконка 1024×1024 без встроенной маски для iOS, Android adaptive foreground с безопасной областью, отдельный background/monochrome, splash и favicon. Не меняй bundleIdentifier или package name. Проверь отображение на устройствах. Не заменяй assets до проверки.
- Токены мобильной темы сгенерируй или синхронизируй из tokens.json, избегай дублирования значений вручную. Обнови StatusBar и системные цвета согласно теме.

## 2. UI kit (PR-2)
Создай/расширь общие компоненты, не дублируя имеющиеся: Button (primary/secondary/ghost/destructive, hover/focus/disabled/loading), IconButton, Input, Textarea, Select, Search, Card, Panel, Dialog, Tabs, Sidebar, Status, Tooltip, Toast, Progress, Skeleton, EmptyState, ErrorState, Table, ApprovalDialog, ChatComposer, AgentCard. Используй существующий icon set (Lucide на web, подходящие Expo icons на mobile). Не изобретай второй набор без причины.
- Шаг 4 px, размеры отступов 4/8/12/16/24/32/48/64. Радиусы 6/10/16/24. Web основные контролы min-height 40–44 px; mobile touch target ориентир 44–48 dp. Границы тонкие, без лишних теней. Золото только для primary action, выделения и бренда.
- Нормальный текст ≥4.5:1, крупный ≥3:1, необходимые визуальные границы/индикаторы ≥3:1. Применяй focus-visible, клавиатурную навигацию, aria labels, focus trap/restore, живые уведомления и состояния ошибок. Не полагайся только на цвет. Проверяй реальный контраст в каждом состоянии; contrast.md проверяет только базовые пары.
- Статусы привязаны к backend: queued, running, blocked/needs input, waiting approval, review, done, cancelled, failed, unknown result. Не показывай success, пока backend не подтвердил результат. Опасные операции сохраняют существующие подтверждения.

## 3. Web Dashboard (PR-3/4)
- Сохрани текущее дерево навигации, маршруты, API client, сокеты, i18n, авторизацию, управление моделями, настройку и действия. Применяй новые компоненты последовательно: оболочка, ChatView, BrainsView, TasksView, ConnectionsView, StudioView, ModelsView, LearnUsageView, ChannelsView, TerminalView, VoiceCallModal, OnboardingModal; проверь актуальные имена.
- Command Center: реальные статусы системы, последние задачи, события и запросы подтверждения, доступные показатели Usage Store. Если endpoint/данные отсутствуют, покажи честное empty state или скрой панель; не создавай выдуманные метрики. Не обещай новые роли/функции до их реализации.
- Чат: модель, brain, история, поток ответа, tool activity, прерывание, ошибки; не теряй существующие возможности. Сообщения читабельны, длинные ответы/код/таблицы не ломают ширину. Вторичные технические детали можно сворачивать.
- Задачи: состояние, шаги, результат и явное действие пользователя. Интеграции: различай registered/configured/connected/tested/error. Second Brain: навигация по vault, источники и результаты поиска. Approvals: полное действие, аккаунт, параметры, риск, подтверждение/отклонение. Никаких новых разрешений из UI.
- Desktop 1280/1440/1920, tablet 768–1024, mobile web 320/375/430. Sidebar collapsible, drawer с доступным управлением. Не допускай горизонтального скролла всей страницы.

## 4. Voice и Mobile (PR-5)
- Используй тот же знак и semantic tokens. Сохрани ChatScreen, VoiceScreen, TasksScreen, VaultScreen, ServerSetupScreen, sync и credentials storage. Не меняй API ради дизайна.
- Mobile: 4 базовые вкладки Чат/Голос/Задачи/База, настройки доступны отдельно. Учитывай safe area, клавиатуру, dynamic type/font scaling, accessibility labels и управление с TalkBack/VoiceOver. Подтверждения и уведомления добавляй только при наличии соответствующего backend.
- Голосовой Core: idle статично, listening мягкий импульс, thinking медленная орбита, speaking амплитуда по фактическому аудиосигналу, error/permission denied текстом и иконкой. Микрофон и stop всегда доступны, не симулируй состояние. Учитывай reduce motion и не запускать фоновое прослушивание без согласия.
- Звуки короткие, отключаемые, без имитации защищённых аудиосигнатур и персонажей. Сохрани выбор голосов.

## 5. Marketing (PR-6)
- Лендинг — отдельный публичный маршрут/сайт, не изменяющий авторизацию dashboard. Структура: hero (Your intelligence. Your infrastructure. Your rules.), 3 проверенные возможности, демонстрация рабочего сценария, architecture/privacy, editions/pricing, FAQ, documentation, CTA «Запросить демо»/«Документация».
- Self-hosted не равен полностью offline: объясни зависимость от выбранных облачных провайдеров. Не обещай сертификацию, SLA, мультипользовательский режим и корпоративные возможности до подтверждения. Согласуй цены и юридические утверждения с владельцем.
- Редакции Community/Personal/Professional/Business/Enterprise — одна марка, текстовые дескрипторы и вторичные цвета (не отдельные логотипы). Не превращай оформление в контроль entitlements. Проверка прав остаётся на backend.
- Прежде чем публиковать бренд, проверь название и знак в целевых юрисдикциях, лицензии шрифтов и ассетов. Не копируй визуальную идентичность Marvel.

## 6. Проверка и Definition of Done
- Запусти актуальные lint/typecheck/tests/build из package scripts; dashboard npm run build, mobile npx tsc --noEmit и backend pytest там, где применимо. Не меняй тесты для сокрытия регрессий.
- Проверь реальные маршруты, авторизацию, чаты, сокеты, потоковую генерацию, выбор моделей, разрешения, ошибки и восстановление соединения. Playwright или существующий E2E — light/dark, 320/375/768/1440, клавиатура, reduced motion. Сделай baseline/after скриншоты, проверку axe (если доступен) и ручную проверку контраста. Тестируй устройства/эмуляторы, не объявляй проверку iOS/Android, если её не было.
- Ни одного фиктивного показателя или неработающего основного действия. Нет потери данных, регрессии разрешений, отключённых функций или скрытых ошибок. Не изменяй production без разрешения. Обнови docs/design/ и docs/production/PROGRESS.md.
- Каждый PR: цель, список файлов, дизайн-решения, actual test results, скриншоты, блокеры. Если нет среды/credentials/шрифтов — явно укажи, что не проверено. Не публикуй релиз, не меняй лицензию, не форсируй push без разрешения.

Начни с аудита и PR-1. Реализуй минимальный законченный foundation, запусти проверки, документируй. Переходи дальше последовательно, не объединяй всё в гигантский рефакторинг.
