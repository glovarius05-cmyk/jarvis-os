# Jarvis OS — Architecture Overview

Модульный монолит на базе FastAPI (`backend/app/main.py`) с единым контейнером зависимостей `AppContainer` (`backend/app/container.py`), React/TypeScript Dashboard (`dashboard/`), Expo Mobile (`mobile/`) и CLI (`cli/`).

Основные слои:
- **API & WebSockets:** `backend/app/api/routes/`
- **AI Engines:** `backend/app/engines/` (Router, Consensus, Debate, Fallback)
- **Integrations:** `backend/app/integrations/` (24 провайдера, OAuth2/PKCE, Discovery, Executor, Triggers)
- **Security & Hub:** `backend/app/hub/`, `backend/app/security/`
- **Memory & Brain:** `backend/app/memory/`, `backend/app/vault/`
- **Runtime:** `backend/app/runtime/` (Kanban, Loops, Reminders, Workflows)
