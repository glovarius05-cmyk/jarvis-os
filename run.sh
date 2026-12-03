#!/usr/bin/env bash
# Jarvis OS - Direct host launcher (separated from installation).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

MODE="run"
for arg in "$@"; do
    case "$arg" in
        --install-only)
            MODE="install_only"
            ;;
        --no-install)
            MODE="no_install"
            ;;
        *)
            echo "Unknown option: $arg (supported: --install-only, --no-install)" >&2
            exit 2
            ;;
    esac
done

if [ "$MODE" = "install_only" ]; then
    exec bash "$SCRIPT_DIR/scripts/install.sh"
fi

if [ "$MODE" != "no_install" ] && [ ! -f "$SCRIPT_DIR/.venv/.installed" ]; then
    bash "$SCRIPT_DIR/scripts/install.sh"
fi

VENV_PYTHON="$SCRIPT_DIR/.venv/bin/python3"
if [ ! -x "$VENV_PYTHON" ]; then
    echo "[!] ERROR: .venv is missing or incomplete. Run ./scripts/install.sh first." >&2
    exit 1
fi

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    echo "[-] Creating .env from .env.example..."
    cp .env.example .env
fi

if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    source ".env"
    set +a
fi

PORT="${JARVIS_PORT:-7777}"
HOST="${JARVIS_HOST:-127.0.0.1}"
ENV_PROFILE="${JARVIS_ENV:-production}"
export JARVIS_HOST="$HOST"
export JARVIS_PORT="$PORT"
export JARVIS_ENV="$ENV_PROFILE"

echo "============================================================"
echo " Starting Jarvis OS ($JARVIS_ENV) on http://${HOST}:${PORT}"
echo "============================================================"

exec "$VENV_PYTHON" -m uvicorn app.main:app \
    --app-dir backend \
    --host "$HOST" \
    --port "$PORT" \
    --workers 1 \
    --timeout-graceful-shutdown 25
