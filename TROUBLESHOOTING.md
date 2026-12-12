# Troubleshooting Guide — Jarvis OS

## 1. `/ready` returns HTTP `503` (`degraded`)
- Check `checks` in the `/ready` response (`vault`, `database`, `approvals`, `event_bus`, `kanban`).
- Verify that `JARVIS_STATE_DIR` and `JARVIS_BRAINS_DIR` exist and are writable by the `jarvis` user (UID `10001` in Docker).

## 2. `401 Authentication required` or `4403 WebSocket origin rejected`
- In `JARVIS_ENV=production`, authentication is mandatory. Sign in via `/api/auth/login` or set `JARVIS_ADMIN_USER` / `JARVIS_ADMIN_PASSWORD` before first boot.
- Ensure `JARVIS_ALLOWED_HOSTS` includes the exact hostname/port used in your browser `Host` and `Origin` headers.

## 3. Integration action returns `status: "denied"` or `reconciliation_required`
- **`denied`:** Either `ApprovalManager` rejected/timed out the request, `run_mode` was insufficient, or multiple accounts are connected and `account_id` was not specified for a `WRITE`/`SENSITIVE` action.
- **`reconciliation_required`:** A `WRITE`/`SENSITIVE` external call timed out or lost connection after dispatch. Jarvis OS intentionally blocks automatic blind retries; verify the external service state before re-running.

## 4. `403 Unisolated local shell execution is disabled in production profile`
- Local shell execution via `/api/terminal/exec` is disabled when `JARVIS_ENV=production` unless `sandbox.mode` is set to `"docker"`.

## 5. `Budget limit exceeded`
- Check `/api/system/diagnostics` or `UsageStore.get_spend()` / `get_extended_budget_limits()` and adjust daily, monthly, per-task, or per-agent USD limits in Settings.

## 6. `413 Payload Too Large` on uploads or webhooks
- `/api/chat/upload` enforces a 50 MB limit; `/api/voice/stt` enforces 25 MB; `/hooks/{hook_id}` enforces 256 KiB (`/hooks/bepaid/{account_id}` enforces 128 KiB). Reduce payload size or verify `client_max_body_size` in Nginx.

## 7. `Too many failed login attempts` behind reverse proxy
- Verify `JARVIS_TRUSTED_PROXIES` includes your reverse proxy IP (e.g., `127.0.0.1,::1`) and that Caddy/Nginx forwards `X-Forwarded-For` so rate limiting isolates individual client IPs rather than locking out `127.0.0.1`.

## 8. Orchestrator stops during a Gemini call
- In the server log, look for `Orchestrator Gemini`. The stage, fixed category, and optional HTTP status identify the failing call without logging the prompt, API key, or provider error body.
- `api_http` is an HTTP response from the API (for example 429 or 503); `api_stream` is an explicit API error inside an otherwise successful HTTP stream.
- `max_tokens` is a generation cut off at the output limit; `incomplete` means the stream did not confirm successful completion. `empty` means it confirmed completion but had no visible text. `timeout` and `transport` indicate connection or waiting failures, not an HTTP rejection.
- These errors stop the current Orchestrator run. Diagnostics do not add retries or switch models.
