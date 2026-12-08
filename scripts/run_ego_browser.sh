#!/usr/bin/env bash
# Wrapper script to locate and run ego-browser (ego lite), check readiness, or install on macOS.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
EGO_LITE_DIR="${EGO_LITE_DIR:-$ROOT_DIR/vendor/ego-lite}"
INSTALL_SH="$EGO_LITE_DIR/skills/ego-browser/scripts/install.sh"

find_ego_browser() {
  if [ -n "${EGO_BROWSER_BIN:-}" ] && [ -x "${EGO_BROWSER_BIN}" ]; then
    printf '%s\n' "${EGO_BROWSER_BIN}"
    return 0
  fi

  export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
  if command -v ego-browser >/dev/null 2>&1; then
    command -v ego-browser
    return 0
  fi

  local candidate
  for app_dir in "/Applications/ego lite.app" "$HOME/Applications/ego lite.app"; do
    if [ -d "$app_dir/Contents" ]; then
      for candidate in "$app_dir"/Contents/Frameworks/*.framework/Versions/Current/Helpers/ego-browser; do
        if [ -x "$candidate" ]; then
          printf '%s\n' "$candidate"
          return 0
        fi
      done
      candidate="$(find "$app_dir/Contents" -type f -name "ego-browser" -perm -111 2>/dev/null | head -n 1 || true)"
      if [ -n "$candidate" ]; then
        printf '%s\n' "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

case "${1:-}" in
  --install)
    if [ ! -f "$INSTALL_SH" ]; then
      echo "ERROR: ego-lite installer not found at $INSTALL_SH" >&2
      echo "Clone it first: git clone --depth 1 https://github.com/citrolabs/ego-lite.git $EGO_LITE_DIR" >&2
      exit 1
    fi
    exec sh "$INSTALL_SH"
    ;;
  --check)
    if BIN="$(find_ego_browser)"; then
      echo "Found ego-browser: $BIN"
      "$BIN" nodejs <<'EOF'
console.log("ego-browser ready");
EOF
      exit 0
    fi
    echo "ERROR: ego-browser binary not found. Run: $0 --install (and complete GUI onboarding in ego lite.app)." >&2
    exit 1
    ;;
  --skill)
    if BIN="$(find_ego_browser)"; then
      exec "$BIN" skill
    fi
    echo "ERROR: ego-browser not found. Showing local skill spec instead:" >&2
    cat "$EGO_LITE_DIR/package/ego-browser/skill-body/SKILL.md"
    exit 1
    ;;
esac

BIN="$(find_ego_browser)" || {
  echo "ERROR: ego-browser binary not found. Run: $0 --install" >&2
  exit 1
}
exec "$BIN" "$@"
