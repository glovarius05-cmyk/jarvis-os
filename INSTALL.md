# Installation Guide — Jarvis OS (v1.0.0)

## Prerequisites

- **Docker Compose (Recommended for Production):** Docker Engine 24+, Docker Compose v2, and Git.
- **Local Development:** Python 3.12+, Node.js 22+, Git.

## Option A: Production Docker Compose

1. Clone the stable release tag. This installs `v1.0.0`, not the latest commit on `main`:
   ```bash
   git clone --branch v1.0.0 --single-branch https://github.com/glovarius05-cmyk/jarvis-os.git
   cd jarvis-os
   cp .env.example .env
   ```
   Git checks out the tag in detached HEAD mode, which is expected for an installation. Use Option B if you plan to make source changes.
2. Configure `.env` (at minimum set `JARVIS_ADMIN_USER`, `JARVIS_ADMIN_PASSWORD`, `JARVIS_ALLOWED_HOSTS`, and your AI provider keys).
3. Start Jarvis OS (bound to `127.0.0.1:7777` by default):
   ```bash
   docker compose up -d
   ```
4. For public HTTPS deployment with Caddy reverse proxy:
   ```bash
   JARVIS_DOMAIN=your-domain.example JARVIS_ACME_EMAIL=you@example.com \
     docker compose --profile production up -d
   ```
5. Verify health and readiness:
   ```bash
   curl -fsS http://127.0.0.1:7777/health
   curl -fsS http://127.0.0.1:7777/ready
   ```

## Option B: Local Development (macOS / Linux)

```bash
git clone https://github.com/glovarius05-cmyk/jarvis-os.git
cd jarvis-os
./run.sh
```

## Backup & Restore

- Create an encrypted backup via API (`POST /api/system/backup`) or `BackupManager.create_backup(passphrase=...)`.
- Validate before restoring (`POST /api/system/restore` with `dry_run: true`).
- Target RPO: <= 24 hours (scheduled daily backups). Target RTO: <= 60 minutes on documented hardware.
