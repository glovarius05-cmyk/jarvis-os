#!/usr/bin/env bash
# Jarvis OS - Idempotent installation script (backend venv + lockfile dashboard build).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR"

echo "[-] Installing Jarvis OS in $ROOT_DIR..."

if [ ! -d ".venv" ]; then
    echo "[-] Creating virtual environment (.venv)..."
    python3 -m venv .venv
fi

VENV_PYTHON="$ROOT_DIR/.venv/bin/python3"

# Remove stale marker before installing so a failed run never leaves a success marker
rm -f "$ROOT_DIR/.venv/.installed"

echo "[-] Installing backend Python dependencies..."
"$VENV_PYTHON" -m pip install --upgrade pip
"$VENV_PYTHON" -m pip install -r backend/requirements.txt

echo "[-] Building web dashboard from lockfile (npm ci)..."
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v npm >/dev/null 2>&1; then
    echo "[!] ERROR: npm is required to build dashboard/dist from package-lock.json." >&2
    exit 1
fi
(cd dashboard && npm ci --no-audit --no-fund && npm run build)

if [ ! -f "dashboard/dist/index.html" ]; then
    echo "[!] ERROR: dashboard/dist/index.html was not produced." >&2
    exit 1
fi

touch "$ROOT_DIR/.venv/.installed"
echo "[+] Jarvis OS installation completed successfully."
