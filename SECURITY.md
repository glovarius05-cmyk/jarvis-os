# Security Policy — Jarvis OS

## Supported Versions

| Version | Supported |
|---|---|
| `1.0.x` (`main`) | Yes (Production Release) |
| `< 1.0.0` | No |

## Security Architecture Highlights

- **Unified Security Gateway (L0–L5):** Every tool invocation across Web Chat, Mobile, Telegram, Voice Live, REST API, MCP JSON-RPC, OpenAI-compatible API, Kanban, Workflows, and Scheduled Jobs is evaluated by `ExecutionContext` and `evaluate_security_gate()` (`L0_OBSERVE`..`L5_ADMINISTRATOR`). Unknown execution modes downgrade safely to `L0_OBSERVE` (`suggest`).
- **Fail-Closed Approval Center:** `IntegrationPolicy` and `MCPHubGateway` deny critical/sensitive operations if `ApprovalManager` is unavailable. `auto_approve_tools` cannot bypass `RiskLevel.SENSITIVE` (`L4_CRITICAL`) or destructive actions. Approvals are persisted in SQLite (`approvals.sqlite3`), bound to `canonical_args_hash`, and single-use (`consumed`).
- **Authentication & Sessions:** Passwords use `scrypt`; session tokens are stored as SHA-256 hashes (`.sessions.json`) with `HttpOnly`, `SameSite=Lax`, and trusted-proxy-aware `Secure` cookies. Production profile (`JARVIS_ENV=production`) enforces login unconditionally.
- **Encryption at Rest:** Secrets (including nested `integrations.*.client_secret` OAuth credentials) are encrypted via Fernet (`SecretStore`) with `MultiFernet` key rotation (`rotate_key()`, `reencrypt()`) and never returned in plaintext via `/api/settings`.
- **Redaction, Escaping & Sandboxing:** Centralized `redact_text` / `redact_payload` masks credentials, tokens, and URL secrets in logs, Voice Live WebSocket errors, and audits. OAuth callback HTML responses escape all reflected values (`html.escape` + JSON serialization with same-origin `postMessage`). Unisolated local shell execution is disabled in `JARVIS_ENV=production` without Docker sandbox isolation, and Git vault remotes allow only `https://`, `http://`, `ssh://`, or `git@host:path`.
- **SSRF, Size Caps, WebSocket & Proxy Protection:** Web fetch tools enforce public-IP DNS/IP validation on every redirect hop (`follow_redirects=False`). Uploads and webhook receivers enforce streaming size limits (`413 Payload Too Large`). `SecurityMiddleware` enforces `JARVIS_ALLOWED_HOSTS`, CSRF origin checks, `X-Request-ID`, trusted-proxy `X-Forwarded-For` login rate limiting, and WebSocket `Origin` validation (`4403`).

## Reporting a Vulnerability

Please report security vulnerabilities privately to the repository maintainers via GitHub Security Advisories at:
https://github.com/glovarius05-cmyk/jarvis-os/security/advisories

Do not open public issues for unpatched security vulnerabilities.
