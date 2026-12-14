import type { AppLanguage } from './appLanguage';

const labels: Readonly<Record<string, readonly [string, string]>> = {
  "Только текущий текст. История, вложения и интеграции недоступны. Не вставляйте личные данные.": ["Current text only. History, attachments and integrations are unavailable. Do not paste private data.", "Tylko bieżący tekst. Historia, załączniki i integracje są niedostępne. Nie wklejaj prywatnych danych."],
  "Платная": ["Paid", "Płatny"],
  "Музыка по умолчанию": ["Default music service", "Domyślny serwis muzyczny"],
  "Результаты откроются в выбранном сервисе. Воспроизведение не запускается автоматически.": ["Results open in the selected service. Playback does not start automatically.", "Wyniki otworzą się w wybranej usłudze. Odtwarzanie nie rozpocznie się automatycznie."],
  "Подключаюсь к Jarvis OS...": [
    "Connecting to Jarvis OS…",
    "Łączenie z Jarvis OS…"
  ],
  "Синхронизация Obsidian": [
    "Obsidian sync",
    "Synchronizacja Obsidian"
  ],
  "Ошибка синхронизации": [
    "Sync error",
    "Błąd synchronizacji"
  ],
  "Папка Obsidian": [
    "Obsidian folder",
    "Folder Obsidian"
  ],
  "Загружено на сервер": [
    "Uploaded to server",
    "Przesłano na serwer"
  ],
  "Скачано на телефон": [
    "Downloaded to phone",
    "Pobrano na telefon"
  ],
  "Без изменений": [
    "Unchanged",
    "Bez zmian"
  ],
  "Ошибки": [
    "Errors",
    "Błędy"
  ],
  "Чат": [
    "Chat",
    "Czat"
  ],
  "Общение": [
    "Voice",
    "Rozmowa"
  ],
  "Заметки": [
    "Notes",
    "Notatki"
  ],
  "Задачи": [
    "Tasks",
    "Zadania"
  ],
  "Ошибка сессий": [
    "Could not load chats",
    "Nie udało się wczytać czatów"
  ],
  "Требуется подтверждение действия": [
    "This action requires confirmation",
    "Ta czynność wymaga potwierdzenia"
  ],
  "Не удалось открыть ссылку": ["Could not open the link", "Nie udało się otworzyć linku"],
  "Ошибка модели": [
    "Model error",
    "Błąd modelu"
  ],
  "Неизвестная ошибка": [
    "Unknown error",
    "Nieznany błąd"
  ],
  "Ошибка подтверждения": [
    "Confirmation error",
    "Błąd potwierdzenia"
  ],
  "Новый чат": [
    "New chat",
    "Nowy czat"
  ],
  "Ошибка": [
    "Error",
    "Błąd"
  ],
  "Ошибка загрузки файла": [
    "File upload failed",
    "Nie udało się przesłać pliku"
  ],
  "Прикрепить файл": [
    "Attach file",
    "Dołącz plik"
  ],
  "Выберите источник": [
    "Choose a source",
    "Wybierz źródło"
  ],
  "Фото из галереи": [
    "Photo library",
    "Zdjęcie z galerii"
  ],
  "Снять на камеру": [
    "Take a photo",
    "Zrób zdjęcie"
  ],
  "Документ": [
    "Document",
    "Dokument"
  ],
  "Отмена": [
    "Cancel",
    "Anuluj"
  ],
  "Ошибка отправки": [
    "Could not send",
    "Nie udało się wysłać"
  ],
  "Микрофон": [
    "Microphone",
    "Mikrofon"
  ],
  "Разрешите доступ к микрофону для голосового ввода.": [
    "Allow microphone access for voice input.",
    "Zezwól na dostęp do mikrofonu, aby korzystać z dyktowania."
  ],
  "Откройте Jarvis на экране и попробуйте снова.": [
    "Bring Jarvis to the foreground and try again.",
    "Otwórz Jarvis na ekranie i spróbuj ponownie.",
  ],
  "Не удалось начать запись. Попробуйте ещё раз.": [
    "Could not start recording. Try again.",
    "Nie udało się rozpocząć nagrywania. Spróbuj ponownie.",
  ],
  "Ошибка микрофона": [
    "Microphone error",
    "Błąd mikrofonu"
  ],
  "Голосовой ввод": [
    "Voice input",
    "Dyktowanie"
  ],
  "Не удалось сохранить аудиозапись с микрофона.": [
    "Could not save the microphone recording.",
    "Nie udało się zapisać nagrania z mikrofonu."
  ],
  "Речь не распознана. Проверьте микрофон или ключ STT/Gemini на сервере.": [
    "No speech recognized. Check the microphone or the STT/Gemini key on the server.",
    "Nie rozpoznano mowy. Sprawdź mikrofon lub klucz STT/Gemini na serwerze."
  ],
  "Ошибка диктовки": [
    "Dictation error",
    "Błąd dyktowania"
  ],
  "Полный доступ к инструментам (опасные действия просят подтверждение)": [
    "Full access to tools (sensitive actions require confirmation)",
    "Pełny dostęp do narzędzi (wrażliwe działania wymagają potwierdzenia)"
  ],
  "Безопасный рабочий режим: почта, заметки и задачи без full-команд": [
    "Safe work mode: mail, notes and tasks without full-access commands",
    "Bezpieczny tryb pracy: poczta, notatki i zadania bez poleceń pełnego dostępu"
  ],
  "Только чтение и советы без изменений и отправки данных": [
    "Read and advise only, without edits or sending data",
    "Tylko odczyt i porady, bez zmian ani wysyłania danych"
  ],
  "Несколько моделей отвечают параллельно и собирают единый консенсус": [
    "Multiple models answer in parallel and reach a consensus",
    "Kilka modeli odpowiada równolegle i dochodzi do porozumienia"
  ],
  "Модели проверяют и оспаривают аргументы друг друга до вывода": [
    "Models challenge each other's arguments before concluding",
    "Modele sprawdzają i kwestionują wzajemne argumenty przed wnioskami"
  ],
  "Звук": [
    "Sound",
    "Dźwięk"
  ],
  "Чаты": [
    "Chats",
    "Czaty"
  ],
  "Проверить почту": ["Check email", "Sprawdź pocztę"],
  "Проверить календарь": ["Check calendar", "Sprawdź kalendarz"],
  "Сводка писем за сегодня": ["Summary of today's emails", "Podsumowanie dzisiejszych wiadomości"],
  "Встречи и события на эту неделю": ["Meetings and events this week", "Spotkania i wydarzenia w tym tygodniu"],
  "Проверь мою почту за сегодня: покажи отправителей, темы и краткое содержание. Не меняй статус писем, ничего не отправляй. Если почта не подключена, сообщи об этом.": [
    "Check today's email: list senders, subjects and brief summaries. Do not mark messages as read or send anything. If email is not connected, say so.",
    "Sprawdź dzisiejszą pocztę: podaj nadawców, tematy i krótkie streszczenia. Nie zmieniaj statusu wiadomości i nic nie wysyłaj. Jeśli poczta nie jest połączona, powiedz o tym.",
  ],
  "Какие встречи и события у меня в Google Календаре на этой неделе? Ничего не создавай и не меняй. Если календарь не подключён, сообщи об этом.": [
    "What meetings and events are in my Google Calendar this week? Do not create or change events. If the calendar is not connected, say so.",
    "Jakie spotkania i wydarzenia mam w Kalendarzu Google w tym tygodniu? Niczego nie twórz ani nie zmieniaj. Jeśli kalendarz nie jest połączony, powiedz o tym.",
  ],
  "Jarvis OS готов к работе": [
    "Jarvis OS is ready",
    "Jarvis OS jest gotowy"
  ],
  "Спросите что угодно, продиктуйте голосом или прикрепите фото/файл.": [
    "Ask anything, dictate, or attach a photo or file.",
    "Zapytaj o cokolwiek, podyktuj wiadomość lub dołącz zdjęcie albo plik."
  ],
  "Стоп": [
    "Stop",
    "Stop"
  ],
  "Озвучить": [
    "Read aloud",
    "Przeczytaj na głos"
  ],
  "Jarvis думает...": [
    "Jarvis is thinking…",
    "Jarvis myśli…"
  ],
  "Подтверждение:": [
    "Confirmation:",
    "Potwierdzenie:"
  ],
  "Разрешить": [
    "Allow",
    "Zezwól"
  ],
  "Отклонить": [
    "Reject",
    "Odrzuć"
  ],
  "Файл": [
    "File",
    "Plik"
  ],
  "Голос": [
    "Voice",
    "Głos"
  ],
  "Отправить": [
    "Send",
    "Wyślij"
  ],
  "Сообщение для Jarvis...": [
    "Message Jarvis…",
    "Wiadomość do Jarvisa…"
  ],
  "Выбор модели ИИ": [
    "Choose an AI model",
    "Wybierz model AI"
  ],
  "● Готов": [
    "● Ready",
    "● Gotowy"
  ],
  "○ Не настроен": [
    "○ Not configured",
    "○ Nieskonfigurowany"
  ],
  "Своя модель": [
    "Custom model",
    "Własny model"
  ],
  "Введите ID модели...": [
    "Enter model ID…",
    "Wpisz identyfikator modelu…"
  ],
  "Сохранено": [
    "Saved",
    "Zapisano"
  ],
  "Модель по умолчанию": [
    "Default model",
    "Model domyślny"
  ],
  "Сделать текущей моделью по умолчанию": [
    "Set as default model",
    "Ustaw jako model domyślny"
  ],
  "Фильтр по названию чата...": [
    "Filter by chat title…",
    "Filtruj według nazwy czatu…"
  ],
  "сообщ.": [
    "messages",
    "wiadomości"
  ],
  "Разбивает задачу на шаги и делегирует их моделям.": ["Breaks the task into steps and delegates them to models.", "Dzieli zadanie na kroki i zleca je modelom."],
  "Оркестратор": ["Orchestrator", "Orkiestrator"],
  "Gemini Flash‑Lite + DeepSeek V4 Pro": ["Gemini Flash‑Lite + DeepSeek V4 Pro", "Gemini Flash‑Lite + DeepSeek V4 Pro"],
  "Разбивает задачу на шаги и делегирует их моделям. Текущий запрос и результаты шагов отправляются облачным моделям Gemini Flash‑Lite и DeepSeek V4 Pro. Без истории, вложений и интеграций. Режим предлагает решения, но не меняет файлы и не запускает команды.": ["Breaks the task into steps and delegates them to models. The current request and step results are sent to the cloud models Gemini Flash‑Lite and DeepSeek V4 Pro. No history, attachments, or integrations. It can propose changes but cannot edit files or run commands.", "Dzieli zadanie na kroki i zleca je modelom. Bieżące polecenie i wyniki kroków są wysyłane do modeli w chmurze: Gemini Flash‑Lite i DeepSeek V4 Pro. Bez historii, załączników i integracji. Tryb proponuje zmiany, ale nie edytuje plików ani nie uruchamia poleceń."],
  "Режим работы моделей": [
    "Model operating mode",
    "Tryb pracy modeli"
  ],
  "Закрыть": [
    "Close",
    "Zamknij"
  ],
  "Выбрать Brain Vault": [
    "Choose a Brain Vault",
    "Wybierz Brain Vault"
  ],
  "заметок": [
    "notes",
    "notatek"
  ],
  "Укажите адрес сервера Jarvis OS": [
    "Enter the Jarvis OS server address",
    "Podaj adres serwera Jarvis OS"
  ],
  "Не удалось подключиться к": [
    "Could not connect to",
    "Nie udało się połączyć z"
  ],
  "Введите логин и пароль (минимум 8 символов)": [
    "Enter your username and password (at least 8 characters)",
    "Wpisz nazwę użytkownika i hasło (co najmniej 8 znaków)"
  ],
  "Ошибка входа": [
    "Sign-in error",
    "Błąd logowania"
  ],
  "Подключите свой VPS или локальный сервер для чата, голоса Gemini Live, Obsidian Vault и задач": [
    "Connect your VPS or local server for chat, Gemini Live, Obsidian Vault, and tasks",
    "Połącz swój VPS lub serwer lokalny, aby korzystać z czatu, Gemini Live, Obsidian Vault i zadań"
  ],
  "Адрес сервера": [
    "Server address",
    "Adres serwera"
  ],
  "Перепроверить сервер": [
    "Check server again",
    "Sprawdź serwer ponownie"
  ],
  "Подключиться к серверу": [
    "Connect to server",
    "Połącz z serwerem"
  ],
  "Вход в аккаунт": [
    "Sign in",
    "Zaloguj się"
  ],
  "Создание владельца (Admin)": [
    "Create owner account (Admin)",
    "Utwórz konto właściciela (Admin)"
  ],
  "Сервер требует авторизацию. Сессия сохранится безопасно в хранилище устройства.": [
    "The server requires sign-in. Your session is saved securely on this device.",
    "Serwer wymaga logowania. Sesja zostanie bezpiecznie zapisana na tym urządzeniu."
  ],
  "Логин": [
    "Username",
    "Nazwa użytkownika"
  ],
  "Пароль": [
    "Password",
    "Hasło"
  ],
  "Минимум 8 символов": [
    "At least 8 characters",
    "Co najmniej 8 znaków"
  ],
  "Код 2FA (TOTP)": [
    "2FA code (TOTP)",
    "Kod 2FA (TOTP)"
  ],
  "6-значный код": [
    "6-digit code",
    "6-cyfrowy kod"
  ],
  "Войти": [
    "Sign in",
    "Zaloguj się"
  ],
  "Создать и войти": [
    "Create and sign in",
    "Utwórz konto i zaloguj się"
  ],
  "К выполнению": [
    "To do",
    "Do zrobienia"
  ],
  "В работе": [
    "In progress",
    "W toku"
  ],
  "Ждёт ответа": [
    "Awaiting reply",
    "Czeka na odpowiedź"
  ],
  "Проверка": [
    "Review",
    "Do sprawdzenia"
  ],
  "Готово": [
    "Done",
    "Gotowe"
  ],
  "Отменена": [
    "Cancelled",
    "Anulowano"
  ],
  "Ошибка загрузки": [
    "Could not load",
    "Błąd wczytywania"
  ],
  "Напоминания": [
    "Reminders",
    "Przypomnienia"
  ],
  "Авто-исполнение Kanban 24/7": [
    "24/7 Kanban automation",
    "Automatyzacja Kanban 24/7"
  ],
  "Фоновый планировщик для задач": [
    "Background task scheduler",
    "Harmonogram zadań w tle"
  ],
  "Все": [
    "All",
    "Wszystkie"
  ],
  "Задач пока нет": [
    "No tasks yet",
    "Nie ma jeszcze zadań"
  ],
  "Вопрос от Jarvis:": [
    "Question from Jarvis:",
    "Pytanie od Jarvisa:"
  ],
  "Запустить": [
    "Start",
    "Uruchom"
  ],
  "Ответить": [
    "Reply",
    "Odpowiedz"
  ],
  "Принять": [
    "Accept",
    "Zaakceptuj"
  ],
  "Отменить": [
    "Cancel",
    "Anuluj"
  ],
  "Напоминаний пока нет": [
    "No reminders yet",
    "Nie ma jeszcze przypomnień"
  ],
  "Разовое": [
    "One-time",
    "Jednorazowe"
  ],
  "Запущено": [
    "Started",
    "Uruchomiono"
  ],
  "Напоминание выполнено": [
    "Reminder processed",
    "Przypomnienie wykonane"
  ],
  "Выполнить сейчас": [
    "Run now",
    "Uruchom teraz"
  ],
  "Удалить заметку": ["Delete note", "Usuń notatkę"],
  "Переместить заметку в корзину?": ["Move this note to trash?", "Przenieść notatkę do kosza?"],
  "Несохранённые изменения будут потеряны.": ["Unsaved changes will be discarded.", "Niezapisane zmiany zostaną utracone."],
  "Перемещаю в корзину…": ["Moving to trash…", "Przenoszenie do kosza…"],
  "Не удалось переместить заметку в корзину.": ["Could not move note to trash.", "Nie udało się przenieść notatki do kosza."],
  "Удалить": [
    "Delete",
    "Usuń"
  ],
  "Новая задача в Kanban": [
    "New Kanban task",
    "Nowe zadanie Kanban"
  ],
  "Название задачи": [
    "Task title",
    "Nazwa zadania"
  ],
  "Подробное описание (необязательно)": [
    "Description (optional)",
    "Opis (opcjonalny)"
  ],
  "Создать": [
    "Create",
    "Utwórz"
  ],
  "Ответ для задачи": [
    "Task reply",
    "Odpowiedź do zadania"
  ],
  "Ваш ответ...": [
    "Your reply…",
    "Twoja odpowiedź…"
  ],
  "Новое напоминание / Cron": [
    "New reminder / cron",
    "Nowe przypomnienie / cron"
  ],
  "Название, например: Утренняя сводка": [
    "Title, e.g. Morning briefing",
    "Nazwa, np. Poranne podsumowanie"
  ],
  "Cron (например 0 9 * * *)": [
    "Cron (e.g. 0 9 * * *)",
    "Cron (np. 0 9 * * *)"
  ],
  "Промпт для Jarvis...": [
    "Prompt for Jarvis…",
    "Polecenie dla Jarvisa…"
  ],
  "Ошибка Vault": [
    "Vault error",
    "Błąd Vault"
  ],
  "Ошибка поиска": [
    "Search failed",
    "Błąd wyszukiwania"
  ],
  "Загрузка...": [
    "Loading…",
    "Wczytywanie…"
  ],
  "Не удалось прочитать заметку:": [
    "Could not read the note:",
    "Nie udało się odczytać notatki:"
  ],
  "Ошибка сохранения": [
    "Save failed",
    "Błąd zapisu"
  ],
  "Путь пуст": [
    "Path is empty",
    "Ścieżka jest pusta"
  ],
  "Укажите имя заметки, например notes/idea.md": [
    "Enter a note path, e.g. notes/idea.md",
    "Wpisz ścieżkę, np. notes/pomysl.md"
  ],
  "Ошибка создания": [
    "Could not create",
    "Błąd tworzenia"
  ],
  "Мозг": [
    "Brain",
    "Brain"
  ],
  "Поиск по Vault (гибридный)...": [
    "Search the Vault (hybrid)…",
    "Szukaj w Vault (hybrydowo)…"
  ],
  "Подключить папку Obsidian": [
    "Connect an Obsidian folder",
    "Połącz folder Obsidian"
  ],
  "Синхронизировано": ["Synced", "Zsynchronizowano"],
  "Синхронизация…": ["Syncing…", "Synchronizowanie…"],
  "Синхронизация с ошибками": ["Sync completed with errors", "Synchronizacja zakończona z błędami"],
  "Закрепить": ["Pin", "Przypnij"],
  "Открепить": ["Unpin", "Odepnij"],
  "В архив": ["Archive", "Archiwizuj"],
  "Вернуть из архива": ["Restore from archive", "Przywróć z archiwum"],
  "Сравнить версии": ["Compare versions", "Porównaj wersje"],
  "Конфликты синхронизации": ["Sync conflicts", "Konflikty synchronizacji"],
  "Просмотр не изменяет файлы.": ["Viewing does not change files.", "Podgląd nie zmienia plików."],
  "На телефоне": ["On this phone", "Na telefonie"],
  "На сервере": ["On the server", "Na serwerze"],
  "Файл отсутствует": ["File not found", "Brak pliku"],
  "Пустая заметка": ["Empty note", "Pusta notatka"],
  "Не удалось прочитать версии. Повторить": ["Could not read the versions. Retry", "Nie udało się odczytać wersji. Spróbuj ponownie"],
  "Заметка изменилась. Откройте её заново.": ["The note changed. Reopen it.", "Notatka się zmieniła. Otwórz ją ponownie."],
  "Не удалось изменить статус заметки.": ["Could not change the note status.", "Nie udało się zmienić stanu notatki."],
  "Сохранение…": ["Saving…", "Zapisywanie…"],
  "Есть конфликты: версии не перезаписаны": ["Conflicts found: versions were not overwritten", "Konflikty: wersje nie zostały nadpisane"],
  "Конфликт синхронизации": ["Sync conflict", "Konflikt synchronizacji"],
  "Ни одна сторона не перезаписана. Сравните версии на телефоне и сервере, сохраните одинаковый текст и повторите.": ["Neither copy was overwritten. Compare the phone and server copies, save the same text on both, then sync again.", "Żadnej kopii nie nadpisano. Porównaj wersje, zapisz ten sam tekst po obu stronach i ponów synchronizację."],
  "Лента": ["Feed", "Strumień"],
  "Библиотека": ["Library", "Biblioteka"],
  "Обычные": ["Active", "Aktywne"],
  "Закреплённые": ["Pinned", "Przypięte"],
  "Архив": ["Archive", "Archiwum"],
  "Подборки": ["Collections", "Kolekcje"],
  "Текст заметки": ["Note text", "Treść notatki"],
  "Тег заметки": ["Note tag", "Tag notatki"],
  "Дата создания": ["Creation date", "Data utworzenia"],
  "Только незакрытые чек-листы": ["Only open checklists", "Tylko otwarte listy zadań"],
  "Найти": ["Search", "Szukaj"],
  "Сбросить": ["Clear", "Wyczyść"],
  "Новее": ["Newer", "Nowsze"],
  "Старее": ["Older", "Starsze"],
  "Нет подходящих заметок": ["No matching notes", "Brak pasujących notatek"],
  "Введите корректную дату ГГГГ-ММ-ДД": ["Enter a valid date YYYY-MM-DD", "Wpisz poprawną datę RRRR-MM-DD"],
  "Не удалось загрузить ленту": ["Could not load feed", "Nie udało się wczytać strumienia"],
  "Лента требует обновления сервера. Библиотека доступна.": ["Update the server to use the feed. The library is available.", "Strumień wymaga aktualizacji serwera. Biblioteka jest dostępna."],
  "В больших заметках просмотрен только начальный фрагмент": ["Only the beginning of large notes was searched", "W dużych notatkach przeszukano tylko początek"],
  "Готово к синхронизации": [
    "Ready to sync",
    "Gotowe do synchronizacji"
  ],
  "Выберите локальный Vault на телефоне для авто-синхронизации": [
    "Choose a local Vault on your phone for automatic sync",
    "Wybierz lokalny Vault w telefonie do automatycznej synchronizacji"
  ],
  "Авто ВКЛ": [
    "Auto on",
    "Auto wł."
  ],
  "Авто ВЫКЛ": [
    "Auto off",
    "Auto wył."
  ],
  "Отключить папку?": [
    "Disconnect the folder?",
    "Odłączyć folder?"
  ],
  "Отключить автосинхронизацию папки?": [
    "Stop auto-sync for this folder?",
    "Wyłączyć automatyczną synchronizację folderu?"
  ],
  "Отвязать": [
    "Disconnect",
    "Odłącz"
  ],
  "Ничего не найдено по запросу": [
    "No search results",
    "Brak wyników"
  ],
  "Загрузка заметок...": [
    "Loading notes…",
    "Wczytywanie notatek…"
  ],
  "Заметок пока нет. Нажмите + чтобы создать первую.": [
    "No notes yet. Tap + to create one.",
    "Nie ma jeszcze notatek. Dotknij +, aby dodać pierwszą."
  ],
  "Сохранить": [
    "Save",
    "Zapisz"
  ],
  "Править": [
    "Edit",
    "Edytuj"
  ],
  "Новая заметка в": [
    "New note in",
    "Nowa notatka w"
  ],
  "Укажите название заметки": ["Enter a note title", "Podaj tytuł notatki"],
  "Название заметки (папка «Заметки»)": ["Note title (Notes folder)", "Tytuł notatki (folder Notatki)"],
  "Путь, например notes/idea.md": [
    "Path, e.g. notes/idea.md",
    "Ścieżka, np. notes/pomysl.md"
  ],
  "Текст заметки (Markdown)...": [
    "Note text (Markdown)…",
    "Treść notatki (Markdown)…"
  ],
  "Создать новый Brain Vault": [
    "Create a Brain Vault",
    "Utwórz Brain Vault"
  ],
  "Например: Work Brain": [
    "E.g. Work Brain",
    "Np. Work Brain"
  ],
  "Подготовка микрофона…": [
    "Preparing the microphone…",
    "Przygotowywanie mikrofonu…"
  ],
  "Не удалось воспроизвести ответ Gemini Live.": [
    "Could not play the Gemini Live reply.",
    "Nie udało się odtworzyć odpowiedzi Gemini Live."
  ],
  "Gemini Live нужен доступ к микрофону. Разрешите его в настройках Android.": [
    "Gemini Live needs microphone access. Allow it in Android settings.",
    "Gemini Live wymaga dostępu do mikrofonu. Zezwól na to w ustawieniach Androida."
  ],
  "Откройте Jarvis на экране и повторите запуск Gemini Live.": [
    "Bring Jarvis to the foreground and start Gemini Live again.",
    "Otwórz Jarvis na ekranie i uruchom ponownie Gemini Live."
  ],
  "Настраиваю звук…": [
    "Setting up audio…",
    "Konfigurowanie dźwięku…"
  ],
  "Подключаюсь к Gemini Live…": [
    "Connecting to Gemini Live…",
    "Łączenie z Gemini Live…"
  ],
  "Не удалось запустить звук или соединение Gemini Live. Повторите попытку.": [
    "Could not start audio or connect to Gemini Live. Try again.",
    "Nie udało się uruchomić dźwięku lub połączyć z Gemini Live. Spróbuj ponownie."
  ],
  "Gemini Live не ответил вовремя. Повторите попытку или выберите STT + TTS.": [
    "Gemini Live timed out. Try again or choose STT + TTS.",
    "Gemini Live nie odpowiedział na czas. Spróbuj ponownie lub wybierz STT + TTS."
  ],
  "Android не смог воспроизвести звук Gemini Live. Повторите или выберите STT + TTS.": [
    "Android could not play Gemini Live audio. Try again or choose STT + TTS.",
    "Android nie odtworzył dźwięku Gemini Live. Spróbuj ponownie lub wybierz STT + TTS."
  ],
  "Запускаю микрофон…": [
    "Starting the microphone…",
    "Uruchamianie mikrofonu…"
  ],
  "Соединение открыто, но Android не запустил микрофон.": [
    "Connected, but Android did not start the microphone.",
    "Połączono, ale Android nie uruchomił mikrofonu."
  ],
  "Gemini Live подключён. Говорите...": [
    "Gemini Live is connected. Start speaking…",
    "Połączono z Gemini Live. Zacznij mówić…"
  ],
  "Инструмент:": [
    "Tool:",
    "Narzędzie:"
  ],
  "Не удалось открыть действие. Повтори команду.": [
    "Could not open the action. Repeat the command.",
    "Nie udało się otworzyć czynności. Powtórz polecenie."
  ],
  "Gemini Live вернул ошибку сервера. Повторите попытку или выберите STT + TTS.": [
    "Gemini Live returned a server error. Try again or choose STT + TTS.",
    "Gemini Live zwrócił błąd serwera. Spróbuj ponownie lub wybierz STT + TTS."
  ],
  "Ошибка звука Gemini Live. Повторите или выберите STT + TTS.": [
    "Gemini Live audio error. Try again or choose STT + TTS.",
    "Błąd dźwięku Gemini Live. Spróbuj ponownie lub wybierz STT + TTS."
  ],
  "Не удалось открыть соединение Gemini Live. Проверьте сеть и повторите попытку.": [
    "Could not connect to Gemini Live. Check the network and try again.",
    "Nie udało się połączyć z Gemini Live. Sprawdź sieć i spróbuj ponownie."
  ],
  "Соединение с Gemini Live закрыто. Нажмите «Начать разговор», чтобы подключиться снова.": [
    "Gemini Live disconnected. Tap “Start conversation” to reconnect.",
    "Rozłączono Gemini Live. Dotknij „Rozpocznij rozmowę”, aby połączyć się ponownie."
  ],
  "Поиск не удался.": [
    "Search failed.",
    "Wyszukiwanie nie powiodło się."
  ],
  "Не удалось открыть ссылку. Проверь, что на телефоне есть браузер.": [
    "Could not open the link. Check that a browser is installed.",
    "Nie udało się otworzyć linku. Sprawdź, czy masz zainstalowaną przeglądarkę."
  ],
  "Не удалось открыть Square. Проверьте, что приложение установлено, и повторите.": [
    "Could not open Square. Check that it is installed and try again.",
    "Nie udało się otworzyć Square. Sprawdź, czy aplikacja jest zainstalowana, i spróbuj ponownie.",
  ],
  "Распознана команда телефона. Действие откроется после выбора.": [
    "Phone command recognized. Choose an action to continue.",
    "Rozpoznano polecenie telefonu. Wybierz czynność, aby kontynuować."
  ],
  "Разрешите доступ к микрофону в настройках.": [
    "Allow microphone access in Settings.",
    "Zezwól na dostęp do mikrofonu w ustawieniach."
  ],
  "Аудио не записано": [
    "No audio recorded",
    "Nie zarejestrowano dźwięku"
  ],
  "Речь не распознана, попробуйте ещё раз": [
    "No speech recognized. Try again.",
    "Nie rozpoznano mowy. Spróbuj ponownie."
  ],
  "Ошибка STT": [
    "Transcription error",
    "Błąd transkrypcji"
  ],
  "Голос:": [
    "Voice:",
    "Głos:"
  ],
  "Gemini API ключ не настроен на сервере - переключитесь на вкладку «STT + Edge TTS» выше.": [
    "The server has no Gemini API key. Switch to “STT + Edge TTS” above.",
    "Na serwerze nie ustawiono klucza API Gemini. Przełącz się na „STT + Edge TTS” powyżej."
  ],
  "Начать Gemini Live": [
    "Start Gemini Live",
    "Uruchom Gemini Live"
  ],
  "Остановить Gemini Live": [
    "Stop Gemini Live",
    "Zatrzymaj Gemini Live"
  ],
  "Начать разговор": [
    "Start conversation",
    "Rozpocznij rozmowę"
  ],
  "Остановить": [
    "Stop",
    "Zatrzymaj"
  ],
  "Голосовой режим Gemini Live": [
    "Gemini Live voice mode",
    "Tryb głosowy Gemini Live"
  ],
  "Jarvis отвечает...": [
    "Jarvis is replying…",
    "Jarvis odpowiada…"
  ],
  "Микрофон на паузе": [
    "Microphone paused",
    "Mikrofon wstrzymany"
  ],
  "Слушаю вас в реальном времени...": [
    "Listening live…",
    "Słucham na żywo…"
  ],
  "Перебить ответ": [
    "Interrupt reply",
    "Przerwij odpowiedź"
  ],
  "Включить микрофон": [
    "Unmute microphone",
    "Włącz mikrofon"
  ],
  "Пауза микрофона": [
    "Mute microphone",
    "Wycisz mikrofon"
  ],
  "Идёт запись... Нажмите снова для отправки": [
    "Recording… Tap again to send",
    "Nagrywanie… Dotknij ponownie, aby wysłać"
  ],
  "Распознаю и готовлю ответ...": [
    "Transcribing and preparing a reply…",
    "Rozpoznaję mowę i przygotowuję odpowiedź…"
  ],
  "Озвучиваю ответ... (нажмите микрофон чтобы задать новый)": [
    "Reading reply… Tap the microphone to ask again",
    "Czytam odpowiedź… Dotknij mikrofonu, aby zadać kolejne pytanie"
  ],
  "Скажи «Позвони Александру» или «Открой YouTube»": [
    "Say “Call Alex” or “Open YouTube”",
    "Powiedz „Zadzwoń do Aleksandra” lub „Otwórz YouTube”"
  ],
  "Здесь будет отображаться стенограмма вашего голосового диалога.": [
    "Your voice conversation transcript appears here.",
    "Tutaj zobaczysz transkrypcję rozmowy głosowej."
  ],
  "Вы": [
    "You",
    "Ty"
  ],
  "Система": [
    "System",
    "System"
  ],
  "Версия Jarvis OS": [
    "Jarvis OS version",
    "Wersja Jarvis OS"
  ],
  "Написать в живую сессию...": [
    "Type in the live conversation…",
    "Napisz w rozmowie na żywo…"
  ],
  "Спросить голосовой движок текстом...": [
    "Type a question for voice mode…",
    "Wpisz pytanie w trybie głosowym…"
  ],
  "Закрыть результаты": [
    "Close results",
    "Zamknij wyniki"
  ],
  "Открыть": [
    "Open",
    "Otwórz"
  ],
  "Ищу…": [
    "Searching…",
    "Szukam…"
  ],
  "Запрос:": [
    "Query:",
    "Zapytanie:"
  ],
  "Ничего не найдено.": [
    "No results found.",
    "Nie znaleziono wyników."
  ],
  "Открыть в": [
    "Open in",
    "Otwórz w"
  ],
  "Открыть поиск в": [
    "Open search in",
    "Otwórz wyszukiwanie w"
  ],
  "Выбор голоса Jarvis (12 голосов)": [
    "Choose a Jarvis voice (12 voices)",
    "Wybierz głos Jarvisa (12 głosów)"
  ],
  "Доступ к контактам не предоставлен. Можно повторить поиск или продиктовать номер.": [
    "Contacts access was not granted. Try again or dictate a number.",
    "Nie udzielono dostępu do kontaktów. Spróbuj ponownie lub podyktuj numer."
  ],
  "Доступ к контактам выключен. Разреши его в настройках Android или продиктуй номер.": [
    "Contacts access is off. Enable it in Android settings or dictate a number.",
    "Dostęp do kontaktów jest wyłączony. Włącz go w ustawieniach Androida lub podyktuj numer."
  ],
  "Поиск контактов доступен в новой сборке Jarvis для Android.": [
    "Contact search is available in the latest Jarvis Android build.",
    "Wyszukiwanie kontaktów jest dostępne w najnowszej wersji Jarvis na Androida."
  ],
  "Не удалось прочитать контакты. Можно повторить поиск или указать номер.": [
    "Could not read contacts. Try again or enter a number.",
    "Nie udało się odczytać kontaktów. Spróbuj ponownie lub podaj numer."
  ],
  "Открыть черновик SMS": [
    "Open SMS draft",
    "Otwórz szkic SMS"
  ],
  "Открыть звонилку": [
    "Open dialer",
    "Otwórz klawiaturę telefonu"
  ],
  "Команда телефона": [
    "Phone action",
    "Polecenie telefonu"
  ],
  "Поиск выполняется только в адресной книге телефона.": [
    "Search is limited to contacts on this phone.",
    "Wyszukiwanie obejmuje tylko kontakty w tym telefonie."
  ],
  "Имя контакта": [
    "Contact name",
    "Nazwa kontaktu"
  ],
  "Имя в контактах": [
    "Name in contacts",
    "Nazwa w kontaktach"
  ],
  "Совпадений нет. Попробуй полное имя или номер.": [
    "No matches. Try a full name or number.",
    "Brak wyników. Podaj pełną nazwę lub numer."
  ],
  "Найти в контактах": [
    "Search contacts",
    "Szukaj w kontaktach"
  ],
  "Настройки Android": [
    "Android settings",
    "Ustawienia Androida"
  ],
  "Выбрать другой номер": [
    "Choose another number",
    "Wybierz inny numer"
  ],
  "Звонок не начнётся, пока ты не нажмёшь кнопку вызова.": [
    "The call won't start until you tap the call button.",
    "Połączenie nie rozpocznie się, dopóki nie naciśniesz przycisku połączenia."
  ],
  "Сообщение не будет отправлено автоматически.": [
    "The message will not be sent automatically.",
    "Wiadomość nie zostanie wysłana automatycznie."
  ],
  "Не удалось открыть приложение Android. Попробуй снова.": [
    "Could not open the Android app. Try again.",
    "Nie udało się otworzyć aplikacji Android. Spróbuj ponownie."
  ],
  "Открываю…": [
    "Opening…",
    "Otwieram…"
  ],
  "Найти контакт:": [
    "Find contact:",
    "Znajdź kontakt:"
  ],
  "Найти получателя SMS:": [
    "Find SMS recipient:",
    "Znajdź odbiorcę SMS:"
  ],
  "Открыть камеру": [
    "Open camera",
    "Otwórz aparat"
  ],
  "Открыть настройки Wi-Fi": [
    "Open Wi-Fi settings",
    "Otwórz ustawienia Wi-Fi"
  ],
  "Будильник на": [
    "Alarm at",
    "Budzik na"
  ],
  "Черновик SMS для": [
    "SMS draft for",
    "Szkic SMS do"
  ],
  "Укажи время в формате 07:30.": [
    "Enter the time in 07:30 format.",
    "Podaj godzinę w formacie 07:30."
  ],
  "Укажи имя из адресной книги или обычный номер телефона.": [
    "Enter a contact name or phone number.",
    "Podaj nazwę kontaktu lub numer telefonu."
  ],
  "Укажи имя или номер и текст до 500 символов: «Подготовь SMS Анне: текст».": [
    "Enter a name or number and up to 500 characters of text: “Draft SMS to Anna: text”.",
    "Podaj nazwę lub numer i tekst do 500 znaków: „Napisz SMS do Anny: tekst”."
  ],
  "Укажи название трека или исполнителя до 120 символов в одной строке.": [
    "Enter a track or artist, up to 120 characters on one line.",
    "Wpisz utwór lub wykonawcę, do 120 znaków w jednym wierszu."
  ],
  "Не удалось прочитать список треков.": [
    "Could not read the track list.",
    "Nie udało się odczytać listy utworów."
  ],
  "Войди в Jarvis ещё раз, чтобы искать треки здесь.": [
    "Sign in to Jarvis again to search for tracks here.",
    "Zaloguj się ponownie do Jarvisa, aby wyszukiwać tutaj utwory."
  ],
  "Spotify временно ограничил поиск. Можно открыть запрос в Spotify.": [
    "Spotify temporarily limited search. You can open the query in Spotify.",
    "Spotify tymczasowo ograniczył wyszukiwanie. Możesz otworzyć zapytanie w Spotify."
  ],
  "Медиа": ["Media", "Multimedia"],
  "Устройство по умолчанию": ["Default device", "Urządzenie domyślne"],
  "Без устройства по умолчанию": ["No default device", "Brak urządzenia domyślnego"],
  "Не удалось получить устройства": ["Could not load devices", "Nie udało się pobrać urządzeń"],
  "Нет доступных устройств": ["No devices available", "Brak dostępnych urządzeń"],
  "Не удалось сохранить настройки на сервере": ["Could not save settings to the server", "Nie udało się zapisać ustawień na serwerze"],
  "Каталог Spotify ещё не подключён к Jarvis. Можно открыть поиск в Spotify.": [
    "Spotify's catalog isn't connected to Jarvis. You can search inside Spotify.",
    "Katalog Spotify nie jest połączony z Jarvisem. Możesz wyszukać w Spotify."
  ],
  "Jarvis не получил ответ Spotify. Можно открыть поиск в Spotify.": [
    "Jarvis received no reply from Spotify. You can search inside Spotify.",
    "Jarvis nie otrzymał odpowiedzi ze Spotify. Możesz wyszukać w Spotify."
  ],
  "Укажи запрос до 120 символов, без переноса строк.": [
    "Enter a query up to 120 characters with no line breaks.",
    "Wpisz zapytanie do 120 znaków bez nowych wierszy."
  ],
  "YouTube не вернул результаты. Проверь подключение в Jarvis.": [
    "YouTube returned no results. Check the connection in Jarvis.",
    "YouTube nie zwrócił wyników. Sprawdź połączenie w Jarvisie."
  ],
  "Не удалось прочитать результаты YouTube.": [
    "Could not read YouTube results.",
    "Nie udało się odczytać wyników YouTube."
  ],
  "Видео YouTube": [
    "YouTube video",
    "Film YouTube"
  ],
  "Войди в Jarvis ещё раз.": [
    "Sign in to Jarvis again.",
    "Zaloguj się ponownie do Jarvisa."
  ],
  "Этот сервер Jarvis не поддерживает поиск YouTube.": [
    "This Jarvis server does not support YouTube search.",
    "Ten serwer Jarvis nie obsługuje wyszukiwania YouTube."
  ],
  "Подключи или повторно авторизуй YouTube в настройках Jarvis.": [
    "Connect or reconnect YouTube in Jarvis settings.",
    "Połącz ponownie YouTube w ustawieniach Jarvisa."
  ],
  "Лимит поиска YouTube исчерпан. Попробуй позже.": [
    "The YouTube search limit was reached. Try again later.",
    "Osiągnięto limit wyszukiwania YouTube. Spróbuj później."
  ],
  "Не удалось выполнить поиск YouTube. Проверь подключение и попробуй снова.": [
    "YouTube search failed. Check the connection and try again.",
    "Wyszukiwanie YouTube nie powiodło się. Sprawdź połączenie i spróbuj ponownie."
  ],
  "YouTube не ответил вовремя. Попробуй ещё раз.": [
    "YouTube timed out. Try again.",
    "YouTube nie odpowiedział na czas. Spróbuj ponownie."
  ],
  "Не удалось связаться с Jarvis. Проверь подключение к сети.": [
    "Could not reach Jarvis. Check your network connection.",
    "Nie udało się połączyć z Jarvisem. Sprawdź sieć."
  ],
  "Не удалось прочитать ответ Jarvis.": [
    "Could not read the Jarvis reply.",
    "Nie udało się odczytać odpowiedzi Jarvisa."
  ],
  "Сервер не подключён": [
    "Server is not connected",
    "Serwer nie jest połączony"
  ],
  "только что": [
    "just now",
    "przed chwilą"
  ],
  "мин назад": [
    "min ago",
    "min temu"
  ],
  "ч назад": [
    "h ago",
    "godz. temu"
  ],
  "Полный": [
    "Full",
    "Pełny"
  ],
  "Авто": [
    "Auto",
    "Automatyczny"
  ],
  "Совет": [
    "Suggest",
    "Doradczy"
  ],
  "Консенсус": [
    "Consensus",
    "Konsensus"
  ],
  "Дебаты": [
    "Debate",
    "Debata"
  ],
  "J.A.R.V.I.S. (Charon · Мужской)": [
    "J.A.R.V.I.S. (Charon · Male)",
    "J.A.R.V.I.S. (Charon · Męski)"
  ],
  "Спокойный интеллигентный баритон": [
    "Calm, refined baritone",
    "Spokojny, wyważony baryton"
  ],
  "Командор (Orus · Мужской)": [
    "Commander (Orus · Male)",
    "Komandor (Orus · Męski)"
  ],
  "Уверенный, глубокий, чёткий деловой голос": [
    "Confident, deep and clear professional voice",
    "Pewny, głęboki i wyraźny głos"
  ],
  "Ночной диктор (Umbriel · Мужской)": [
    "Night announcer (Umbriel · Male)",
    "Nocny lektor (Umbriel · Męski)"
  ],
  "Бархатный расслабленный бас": [
    "Soft, relaxed bass",
    "Aksamitny, spokojny bas"
  ],
  "Старк / Драйв (Fenrir · Мужской)": [
    "Stark / Drive (Fenrir · Male)",
    "Stark / Energia (Fenrir · Męski)"
  ],
  "Энергичный и выразительный голос": [
    "Energetic, expressive voice",
    "Energiczny, wyrazisty głos"
  ],
  "Напарник (Puck · Мужской)": [
    "Partner (Puck · Male)",
    "Partner (Puck · Męski)"
  ],
  "Лёгкий и быстрый молодой голос": [
    "Light, brisk young voice",
    "Lekki, szybki młody głos"
  ],
  "Дмитрий (RU · Мужской)": [
    "Dmitry (RU · Male)",
    "Dmitrij (RU · Męski)"
  ],
  "Чёткий русский дикторский голос": [
    "Clear Russian announcer voice",
    "Wyraźny rosyjski głos lektorski"
  ],
  "F.R.I.D.A.Y. (Aoede · Женский)": [
    "F.R.I.D.A.Y. (Aoede · Female)",
    "F.R.I.D.A.Y. (Aoede · Żeński)"
  ],
  "Тёплый, живой и естественный голос": [
    "Warm, lively, natural voice",
    "Ciepły, żywy i naturalny głos"
  ],
  "Афина (Kore · Женский)": [
    "Athena (Kore · Female)",
    "Atena (Kore · Żeński)"
  ],
  "Собранный и чёткий тактический голос": [
    "Focused, clear tactical voice",
    "Skupiony, wyraźny głos taktyczny"
  ],
  "Алиса (Leda · Женский)": [
    "Alice (Leda · Female)",
    "Alicja (Leda · Żeński)"
  ],
  "Лёгкий и свежий женский голос": [
    "Light, fresh female voice",
    "Lekki, świeży głos żeński"
  ],
  "Спаркл (Zephyr · Женский)": [
    "Sparkle (Zephyr · Female)",
    "Sparkle (Zephyr · Żeński)"
  ],
  "Яркий, звонкий и жизнерадостный тембр": [
    "Bright, clear and cheerful tone",
    "Jasna, dźwięczna i pogodna barwa"
  ],
  "Ева (Despina · Женский)": [
    "Eva (Despina · Female)",
    "Ewa (Despina · Żeński)"
  ],
  "Плавный и спокойный вечерний голос": [
    "Smooth, calm evening voice",
    "Płynny, spokojny wieczorny głos"
  ],
  "Светлана (RU · Женский)": [
    "Svetlana (RU · Female)",
    "Swietłana (RU · Żeński)"
  ],
  "Чёткий русский женский голос": [
    "Clear Russian female voice",
    "Wyraźny żeński głos rosyjski"
  ],
  "Full (MCP)": [
    "Full (MCP)",
    "Pełny (MCP)"
  ],
  "Auto (Safe)": [
    "Auto (Safe)",
    "Auto (bezpieczny)"
  ],
  "Suggest": [
    "Suggest",
    "Doradczy"
  ],
  "Consensus (Multi-AI)": [
    "Consensus (Multi-AI)",
    "Konsensus (wiele modeli)"
  ],
  "Debate (Multi-AI)": [
    "Debate (Multi-AI)",
    "Debata (wiele modeli)"
  ],
  "FULL": [
    "FULL",
    "PEŁNY"
  ],
  "AUTO": [
    "AUTO",
    "AUTO"
  ],
  "SUGGEST": [
    "SUGGEST",
    "DORADCZY"
  ],
  "CONSENSUS": [
    "CONSENSUS",
    "KONSENSUS"
  ],
  "DEBATE": [
    "DEBATE",
    "DEBATA"
  ],
  "Скопировать": [
    "Copy",
    "Kopiuj"
  ],
  "Режим": [
    "Mode",
    "Tryb"
  ],
  "Добавить": [
    "Add",
    "Dodaj"
  ],
  "Назад": [
    "Back",
    "Wstecz"
  ],
  "Сервер и токен": [
    "Server & token",
    "Serwer i token"
  ],
  "Настройки": [
    "Settings",
    "Ustawienia"
  ],
  "Язык интерфейса, диктовки и ответов": [
    "App, dictation and reply language",
    "Język interfejsu, dyktowania i odpowiedzi"
  ]
};

export function translate(language: AppLanguage, russian: string): string {
  if (language === 'ru' || !Object.prototype.hasOwnProperty.call(labels, russian)) return russian;
  return labels[russian][language === 'en' ? 0 : 1];
}
