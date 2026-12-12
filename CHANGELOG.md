# Changelog — Jarvis OS

All notable changes to this project are documented in this file.

## [Unreleased]

### Fixed
- Orchestrator now distinguishes Gemini API errors, incomplete or empty answers, and connection failures. Its diagnostic logs contain only the stage, a fixed category, and an HTTP status when applicable. Gemini text requests use an API-key header rather than a URL parameter.
- Orchestrator accepts plans with multiple difficult steps. Only the separately nominated step uses DeepSeek V4 Pro; an explicit no-selection plan can escalate one failed proposal. Invalid selections stay on Gemini Flash-Lite. Each run can call Pro at most once, and risk reviews still run independently.

## [1.0.0] - 2026-12-03

### Release Readiness & Verification
- Promoted `v1.0.0-rc.1` to `v1.0.0` after all GitHub Actions CI release gates (`backend-tests`, `dashboard-build`, `mobile-checks`, `secret-scan`, `docker-smoke-and-scan`) passed on `main` (run `47073593164`).
- Verified `npx expo lint` (0 errors), `npx tsc --noEmit` (0 errors), Android APK build, and end-to-end server smoke check (`scripts/smoke_rc.py`).
- Upgraded base Debian packages in `Dockerfile` and added edge-case security unit tests to maintain >=90% coverage on `redaction.py` and `secrets.py`.

## [1.0.0-rc.1] - 2026-12-02

### Security (PR-02, PR-03, PR-04, PR-14)
- Added unified `ExecutionContext` and L0–L5 `SecurityLevel` enforcement across all channels, REST, MCP JSON-RPC, OpenAI-compatible API, Voice Live, Telegram, and Kanban/Workflows.
- Fixed fail-open behavior in `IntegrationPolicy.check_approval` and `MCPHubGateway.call_tool`; prevented `auto_approve_tools` from bypassing `RiskLevel.SENSITIVE` and destructive actions.
- Removed hardcoded `run_mode="full"` in Voice Live, Telegram, and `/v1/chat/completions`; unknown modes downgrade to `L0_OBSERVE` (`suggest`).
- Upgraded `ApprovalManager` to SQLite persistence (`approvals.sqlite3`) with `pending`, `approved`, `rejected`, `expired`, `cancelled`, `consumed` states, `canonical_args_hash` binding, and safe restart recovery.
- Hashed session tokens (`sha256:`) in `.sessions.json`, enforced login and Docker-sandboxed shell in `JARVIS_ENV=production`, added `MultiFernet` key rotation, trusted proxy checks, WebSocket `Origin` validation, and centralized secret redaction (`backend/app/security/redaction.py`).
- Disabled global `android:usesCleartextTraffic` in production Android builds (`mobile/plugins/withCleartextTraffic.js`) and enforced `https://` by default for remote hosts.

### Reliability & Execution (PR-05, PR-06, PR-07, PR-08, PR-09, PR-10, PR-12)
- Added `lease_owner`, monotonic `fencing_token`, background heartbeat, stage checkpoints, exponential backoff retries, and `execution_ledger` (`idempotency_key`, `reconciliation_required`) to `KanbanRuntime`.
- Upgraded `EventBus` with `event_deliveries`, atomic claiming, consumer idempotency, retries/backoff, DLQ/replay, retention, `schema_version`, `event_outbox`, and wired it into `AppContainer` and `lifespan`.
- Hardened `Dockerfile` (non-root `jarvis` user, `HEALTHCHECK`, `--workers 1`, `STOPSIGNAL SIGTERM`), `.dockerignore`, `docker-compose.yml` (loopback binding, `cap_drop: ALL`, `no-new-privileges`, resource limits), and `deploy/Caddyfile`.
- Added `BackupManager` with SQLite Online Backup API (WAL-safe), SHA-256 manifest, optional PBKDF2+Fernet archive encryption, `dry_run` validation, retention, and clean-install restore.
- Enforced pre-call AI budget reservations (`UsageStore` + `BudgetEnforcedEngine` in `EngineRouter`) across daily, monthly, per-task, and per-agent limits.
- Hardened `IntegrationExecutor` with single-flight token refresh, explicit account selection for ambiguous `WRITE`/`SENSITIVE` actions, schema/scope validation, and structured outcomes (`success`/`denied`/`failed`/`reconciliation_required`).
- Separated `/health`, `/ready` (safe component checks without exception leaks), and authenticated `/api/system/diagnostics`, with `X-Request-ID` correlation and structured logging.

### Second Brain, UI & CI (PR-11, PR-13, PR-15)
- Added configurable neural embedding providers (`bge-m3`, `multilingual-e5`, `qwen-embedding`, `local-hash-384` fallback), `index_meta` fingerprint/schema checks, `atomic_reindex_brain`, `build_rag_context` with prompt-injection boundaries, `evaluate_retrieval` (Recall@K/MRR), and conflict-safe `VaultManager.write_text_safe`.
- Added GOLD `StateView`, extended `StatusBadge`, System Health / Approvals / Backups panel in Dashboard, and EN/RU/PL i18n parity.
- Expanded `.github/workflows/ci.yml` with coverage gates, `ruff`, `pip-audit`, `npm audit`, `mobile` typecheck, `gitleaks`, Docker smoke test, `trivy`, and SPDX SBOM generation.
