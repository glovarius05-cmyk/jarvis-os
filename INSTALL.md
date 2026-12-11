# Installation Guide — Jarvis OS (Direct Host Production)

Direct host execution on a dedicated Linux server (via `systemd`, without Docker Compose) is the **only supported production path**.

## Prerequisites

- **Linux host (Ubuntu 24.04+ / Debian 12+):** Python 3.12+, Node.js 22+ (with `npm`), Git, `systemd`, and a reverse proxy (Caddy or Nginx) for HTTPS.
- **Dedicated unprivileged user:** `jarvis` (no root runtime privileges).

## Production Installation (Dedicated Linux Host)

1. Create the unprivileged system user and persistent data directories:
   ```bash
   sudo useradd --system --home /opt/jarvis-os --shell /usr/sbin/nologin jarvis
   sudo mkdir -p /opt/jarvis-os /var/lib/jarvis/state /var/lib/jarvis/brains /etc/jarvis
   sudo chown -R jarvis:jarvis /opt/jarvis-os /var/lib/jarvis
   sudo chmod 750 /var/lib/jarvis /var/lib/jarvis/state /var/lib/jarvis/brains
   ```

2. Clone the repository into `/opt/jarvis-os` and run installation (separated from launch):
   ```bash
   sudo -u jarvis git clone --branch main --single-branch https://github.com/glovarius05-cmyk/jarvis-os.git /opt/jarvis-os
   cd /opt/jarvis-os
   sudo -u jarvis ./scripts/install.sh
   # Seal the installed code before starting the service; state stays with jarvis.
   sudo chown -R root:root /opt/jarvis-os
   ```
   `scripts/install.sh` creates `.venv`, installs `backend/requirements.txt`, and builds `dashboard/dist` using `npm ci` (lockfile). Any failure aborts immediately without leaving `.venv/.installed`.

3. Configure production environment `/etc/jarvis/jarvis.env` (`chmod 0600`):
   - `JARVIS_ENV=production` (enforces mandatory login and keeps unisolated agent terminal execution disabled)
   - `JARVIS_HOST=127.0.0.1` and `JARVIS_PORT=7777` (localhost-only; never expose port 7777 directly to the internet)
   - `JARVIS_ADMIN_USER`, `JARVIS_ADMIN_PASSWORD`, `JARVIS_ALLOWED_HOSTS`, and AI provider / Integration Engine OAuth credentials.

4. Install and start the `systemd` service (`journald` logging, graceful shutdown, no dependency reinstall on restart):
   ```bash
   sudo cp deploy/systemd/jarvis.service /etc/systemd/system/jarvis.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now jarvis.service
   sudo journalctl -u jarvis.service -n 50 --no-pager
   ```

5. Configure firewall (`ufw`) and terminate HTTPS in front of `127.0.0.1:7777`:
   ```bash
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow 22/tcp
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw enable
   ```
   Use Caddy (`deploy/Caddyfile`, defaults to `127.0.0.1:7777` via `$JARVIS_UPSTREAM`; Docker Compose sets `JARVIS_UPSTREAM=jarvis:7777`) or Nginx (`scripts/setup_nginx_ssl.sh`), then verify health and readiness:
   ```bash
   curl -fsS http://127.0.0.1:7777/health
   curl -fsS http://127.0.0.1:7777/ready
   ```

## Upgrade Procedure

1. Run and verify a fresh encrypted backup: `sudo systemctl start jarvis-backup.service`.
2. Prepare a separate trusted checkout of the exact reviewed GitHub commit and
   the dashboard artifact from the GitHub Actions run for that commit. Do not
   use the retired root checkout, a mutable branch on the server, or an APK
   release as the web artifact.
3. From the trusted checkout, verify the release without restarting. Only then
   apply the same inputs and verify the live service:
   ```bash
   sudo /path/to/checkout/scripts/deploy.sh --check "$SHA" /path/to/checkout /path/to/verified-dashboard
   sudo /path/to/checkout/scripts/deploy.sh --apply "$SHA" /path/to/checkout /path/to/verified-dashboard
   curl -fsS http://127.0.0.1:7777/api/health
   ```
   This guarded upgrade targets the root-owned `/opt/jarvis-os` installation
   running as `jarvis`, with persistent state in `/var/lib/jarvis` and the
   separate LibreOffice v2 systemd workers. It refuses the old root service,
   checks a candidate with isolated test data, preserves the Python environment
   and host-local settings, and reverts the code and revision on a failed
   post-start check. Changes to worker code or dependencies require a separate
   staged migration. Keep the previous code directory and encrypted backup.

### Low disk space: update refusal

Use the **new reviewed checkout's** `scripts/deploy.sh` and its sibling
`deploy_disk_guard.py` together, from an administrator-controlled checkout
and path (not service-writable). Invoking an older installed updater will
not protect the first upgrade. Do not run either script from an unreviewed
candidate, and do not copy a newer helper alongside an older updater.

Both `--check` and `--apply` verify that a **complete update** fits before
creating the staging directory on `/opt`. The estimate includes the unpacked
Git tree (the archive is streamed), the built dashboard, and a full second
copy of `.venv`, `.env`, `runtime-bin`, and `.cutover` when present, even if
the filesystem supports reflinks. Existing releases stay on disk; renaming
one for rollback does not duplicate it. Each entry is block-rounded; estimates
add 25% for overhead, 256 MiB for smoke/startup and filesystem metadata, and
keep the larger of 2 GiB or 5% of the **filesystem capacity** available.
The inode check similarly includes 25% overhead and 4,096 spare entries.
Unknown space/inode counters or unreadable estimates block the update.

Apply rechecks remaining copy requirements before copying the runtime, then
rechecks the free reserve just before stopping Jarvis. On refusal, the live
service is not stopped. Compare the reported **available / required MiB**
and inodes against `df -h /opt` and `df -i /opt`. Expand the correct volume
**and the filesystem**, or review safe cleanup separately, then rerun
`--check`. No backup or rollback is removed automatically. These are checks,
not a storage reservation against concurrent writers; a full data-restore
drill has its own capacity requirements. Free space for copying release
inputs to the server before invoking this updater is also separate.

## Local Development / Single-Host Launch

```bash
./run.sh --install-only   # install dependencies & build dashboard once
./run.sh --no-install     # start server without reinstalling or rebuilding
```

## RU / EN / PL voice and dictation

On Android and in the web dashboard, select Russian, English, or Polish in the language settings. Start a new conversation after changing the language. The web dashboard offers Gemini Live and a separate **STT + TTS** mode. Dictation and spoken replies use the selected language. The setting is stored independently on each client.

Install `ffmpeg` on the host. The browser and APK dictation endpoints use local faster-whisper `base` for Russian and Polish; the existing English recognizer is unchanged. For a fresh host, cache the `base` model once under the same user and Hugging Face cache path as the running service, before accepting voice requests:

```bash
sudo -H -u jarvis /opt/jarvis-os/.venv/bin/python -c 'from faster_whisper import WhisperModel; WhisperModel("base", device="cpu", compute_type="int8")'
```

This downloads model weights only; no recording is needed. Polish dictation does not send recordings to a cloud STT fallback, even if the cache is missing. Gemini Live is a separate Google-hosted conversation mode. In STT + TTS mode, the configured chat provider generates the reply and Edge TTS synthesizes it.

## OAuth Integrations (Google & Zoom)

- OAuth Client ID and Client Secret can be configured in the Jarvis UI (`SettingsStore`) or via environment variables (`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, `ZOOM_CLIENT_ID` / `ZOOM_CLIENT_SECRET`). Jarvis uses the same configuration source for initial connection and automatic token refresh.
- **Google Cloud 7-day Testing limit:** When a Google Cloud OAuth app is in **External → Testing** mode, Google itself expires refresh tokens after 7 days (this is enforced by Google, not Jarvis).
- For a single owner account, **Personal** mode is appropriate; for multiple users, publish as **External → In production** while complying with Google's OAuth scope and verification requirements.
- Refresh tokens are never guaranteed to be perpetual and can be revoked or expired by the provider at any time. After changing the OAuth publishing mode or OAuth client credentials (`Client ID` / `Client Secret`), you must re-authorize (reconnect) the affected account in **MCP Hub**.

## Encrypted Backups & Off-Host Replication

1. Configure `/etc/jarvis/backup.env` (`chmod 0600`, never commit to Git) based on `deploy/systemd/jarvis-backup.env.example`:
   - Set `JARVIS_BACKUP_PASSPHRASE` (e.g. `openssl rand -base64 32`).
   - Set `JARVIS_BACKUP_OFFHOST_CMD` (e.g. `rclone copy "$JARVIS_BACKUP_FILE" remote:jarvis-backups/` or `rsync` over SSH).
2. Enable the daily `systemd` timer:
   ```bash
   sudo cp deploy/systemd/jarvis-backup.service /etc/systemd/system/
   sudo cp deploy/systemd/jarvis-backup.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now jarvis-backup.timer
   ```
   Scheduled backups run with `--require-encryption` and exit non-zero on missing passphrase or off-host copy failure.
3. Always validate before restoring: `BackupManager.restore_backup(..., dry_run=True)` before `dry_run=False`.

## Rollback Procedure

1. Stop the service: `sudo systemctl stop jarvis.service`.
2. Check out the previous known-good release tag in `/opt/jarvis-os` and re-run `sudo -u jarvis ./scripts/install.sh` if dependencies changed.
3. If state rollback is needed, restore from the latest verified encrypted `.tar.gz.enc` backup into a clean staging directory first (`dry_run=True`), then apply.
4. Start the service: `sudo systemctl start jarvis.service` and verify `/health` and `/ready`.
