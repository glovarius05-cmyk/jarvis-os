# Jarvis OS

> **Self-Hosted Personal Agentic Operating System & Second Brain**

Jarvis OS is an autonomous personal AI operating system designed for software engineers, researchers, and creators. It unifies multi-model reasoning, an Obsidian-compatible Second Brain, background task orchestration, Model Context Protocol (MCP) integrations, and cross-channel communication into a single private self-hosted stack.

---

## Key Highlights

- **Swappable Multi-Model Intelligence:** Seamlessly switch or debate across Google Gemini, OpenRouter, Perplexity, Qwen, Kimi, local Llama (via Ollama), and CLI subscription adapters (Codex & Antigravity).
- **Multi-Model Consensus & Debate:** Parallel model querying (`jarvis_consensus`) and multi-turn adversarial debates (`jarvis_debate`) for verifying complex technical trade-offs.
- **Obsidian-Compatible Second Brain:** Pure Markdown notes (`memory/`, `wiki/`, `sources/`, `agents/`, `skills/`, `workflows/`) with automated Git version control.
- **Hybrid Semantic Search (RAG):** Combines SQLite FTS5 BM25 keyword matching and 384-dimensional dense vector embeddings with Reciprocal Rank Fusion (RRF).
- **Live Obsidian Watcher:** Rust-backed file monitoring (`watchfiles`) that automatically synchronizes, indexes, and auto-commits external edits from Obsidian or VS Code in real time.
- **Core Memory (Letta / MemGPT Style):** Dynamic, self-editing memory blocks (`User Profile`, `Persona`, `Context & Goals`) that Jarvis updates autonomously across sessions.
- **Brain Character Cards:** Dedicated persona profiles (`memory/CHARACTER.md`) with ready-made presets: Chief Architect, Deep Researcher, Content Strategist, Executive Chief of Staff, and Default.
- **Cursor & VS Code MCP Stdio Bridge:** Connect your entire Jarvis OS (notes, tasks, web search, social actions) directly into Cursor or VS Code via standard MCP JSON-RPC.
- **Background Autonomy & Kanban:** 24/7 task worker with automated circuit breakers, interactive unblock requests (`[[NEEDS_INPUT]]`), interval loops, and 5-field cron reminders.
- **Jarvis Integration Engine:** Self-hosted Composio alternative with OAuth 2.0 PKCE, Fernet AES token encryption, multi-account routing (Gmail, Google Calendar, Google Drive, Slack), dynamic tool discovery, and risk-based Human-in-the-Loop approvals.
- **Composio Social Suite:** Autonomous drafting, reviewing, and publishing across Twitter/X, LinkedIn, Threads, Instagram, and Reddit.
- **Multi-Channel Interface:** Real-time Web Dashboard (React / Tailwind), Telegram Bot (voice audio & text), and Terminal CLI.

---

## Architecture Overview

```mermaid
flowchart TD
    subgraph Clients["Channels & Interfaces"]
        UI["Web Dashboard (React / Tailwind)"]
        TG["Telegram Bot (Voice & Text)"]
        CLI["Terminal CLI (cli/jarvis.py)"]
        IDE["Cursor / VS Code (Stdio MCP Bridge)"]
    end

    subgraph Core["Jarvis OS Core Runtime"]
        API["FastAPI HTTP & WebSocket Gateway"]
        Auth["Auth & Session Security (Fernet / TOTP)"]
        Router["Multi-Model Engine Router & Consensus"]
        Hub["MCP Hub & Built-in Tools Gateway"]
        Runtime["Autonomous Kanban & Background Scheduler"]
    end

    subgraph Memory["Second Brain Vaults"]
        Obsidian["Obsidian Vault (Markdown Notes)"]
        Watcher["Live Watcher (watchfiles)"]
        Index["Hybrid Search Index (FTS5 + Vector RRF)"]
        CoreMem["Core Memory & Character Cards"]
    end

    subgraph External["Models & External APIs"]
        LocalLLM["Local Ollama (Llama 3.2, Qwen)"]
        CloudLLM["OpenRouter / Gemini / Perplexity"]
        Integrations["Jarvis Integration Engine (Direct OAuth 2.0 / API Keys)"]
    end

    Clients --> API
    API --> Router
    API --> Hub
    API --> Runtime
    Router --> LocalLLM
    Router --> CloudLLM
    Hub --> Integrations
    Hub --> Memory
    Runtime --> Memory
    Watcher --> Index
```

---

## Quick Start (Direct Host Production Path)

Jarvis OS runs directly on a dedicated Linux host (no Docker Compose).

1. Clone the repository and run the installation script (creates `.venv`, installs backend dependencies, builds `dashboard/dist` from `package-lock.json`):

```bash
git clone --branch v1.0.0 --single-branch https://github.com/glovarius05-cmyk/jarvis-os.git
cd jarvis-os
cp .env.example .env
./scripts/install.sh
```

2. Configure `.env` (set `JARVIS_ENV=production`, `JARVIS_ADMIN_USER`, `JARVIS_ADMIN_PASSWORD`, `JARVIS_ALLOWED_HOSTS`, and your AI provider keys).
3. Start directly on `127.0.0.1:7777` (or install `deploy/systemd/jarvis.service` for 24/7 operation behind HTTPS Nginx/Caddy):

```bash
./run.sh --no-install
```

Open `http://127.0.0.1:7777` in your browser (or your HTTPS domain via Caddy/Nginx). See [INSTALL.md](INSTALL.md) for the full `systemd`, HTTPS, and encrypted backup setup.

The script will automatically set up the Python virtual environment, install dependencies, build the React dashboard, and start the server on port `7777`.

---

## Connecting Jarvis OS to Cursor / VS Code (MCP)

To use your Second Brain notes, web reader, and task tools directly inside Cursor or Claude Desktop, add the following configuration to your `cursor.json` or `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "jarvis": {
      "command": "python",
      "args": ["/absolute/path/to/jarvis-os/cli/jarvis_mcp_bridge.py"]
    }
  }
}
```

Now Cursor can natively read and search your Second Brain notes, run consensus checks, and interact with your personal OS tools.

---

## Project Structure

```text
jarvis-os/
├── backend/
│   ├── app/
│   │   ├── api/routes/      # REST API: chat, brains, models, settings, onboarding
│   │   ├── brain/           # Second Brain: hybrid search, core memory, character, watcher
│   │   ├── channels/        # Telegram bot, audio transcription, TTS
│   │   ├── engines/         # Gemini, OpenRouter, Ollama, Consensus, Debate
│   │   ├── hub/             # MCP Hub, gateway, builtin tools, permissions
│   │   ├── integrations/    # Self-hosted OAuth 2.0 PKCE engine, providers, policy
│   │   ├── runtime/         # Kanban, loops, reminders, self-learning experience
│   │   └── security/        # Auth, Fernet encryption, TOTP, SSRF protection
├── cli/
│   ├── jarvis.py            # Terminal chat client
│   └── jarvis_mcp_bridge.py # Stdio MCP bridge for Cursor / VS Code
├── dashboard/               # Modern React + Vite + Tailwind web dashboard
├── prompts/                 # Core system prompt kernel
├── system/
│   ├── mcp-catalog.json     # Curated MCP connector catalog
│   └── skills/              # 20+ specialized system skills (SKILL.md)
└── tests/                   # 160+ pytest unit tests
```

---

## Editions & Scope (`v1.0.0`)

| Edition | Intended Use | Current Scope & Limitations |
|---|---|---|
| **Community / Personal** | Single-owner self-hosted OS | Full core runtime, Second Brain, L0–L5 Security Gateway, Persistent Approval Center, Backup/Restore, AI Budget Controller. |
| **Professional** | Power users & solo operators | Extended automation workflows, multi-account integration routing, diagnostics & observability. |
| **Business / Enterprise** | Team / multi-tenant deployments | **Roadmap:** Multi-user accounts, SSO, RBAC, and tenant isolation are **not** yet implemented in `v1.0.0` and are not claimed as Enterprise-ready. |

Security, audit logging, backups, and data export are never gated behind commercial tiers.

---

## Documentation

- [Installation & Production Setup](INSTALL.md)
- [Security Policy](SECURITY.md)
- [Changelog](CHANGELOG.md)
- [Troubleshooting](TROUBLESHOOTING.md)

---

## Running the Test Suite

```bash
source .venv/bin/activate
pytest -q
```

All 225 backend unit & integration tests execute in ~35 seconds against isolated temporary directories.

---

## License

This project is open-source software provided under the MIT License.
