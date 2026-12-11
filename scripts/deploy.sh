#!/usr/bin/env bash
# Direct-host release installation. Use an exact reviewed Git commit and a
# dashboard artifact built by CI from that commit. Never pull or install in place.
set -Eeuo pipefail
umask 022
usage() {
  echo "Usage: sudo $0 --check|--apply SHA CHECKOUT CI_DASHBOARD" >&2
  exit 2
}
[[ $# == 4 && ( "$1" == --check || "$1" == --apply ) && "$2" =~ ^[a-f0-9]{40}$ ]] || usage
mode=$1 sha=$2 checkout=$3 web=$4
app=/opt/jarvis-os
data=/var/lib/jarvis
drop=/etc/systemd/system/jarvis.service.d/zzzz-source-revision.conf
service=jarvis.service
health=http://127.0.0.1:7777
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $(id -u) == 0 ]] || die "Requires the server administrator, never the Jarvis account."
[[ $(systemctl show "$service" -p User --value) == jarvis &&
   $(systemctl show "$service" -p WorkingDirectory --value) == "$app" ]] ||
  die "The active service must point at the rootless /opt/jarvis-os installation."
[[ $(stat -c '%u' "$app") == 0 && ! -L "$app" ]] || die "Unsafe active application directory."
systemctl is-active --quiet "$service"
exec 9>/root/.jarvis-release.lock
flock -n 9 || die "Another deploy is running."
[[ $(git -C "$checkout" rev-parse --verify "$sha^{commit}") == "$sha" ]] || die "Wrong source revision."
[[ -d "$web" && ! -L "$web" && -f "$web/index.html" ]] || die "Missing CI dashboard."
[[ -z $(find "$web" -mindepth 1 ! -type f ! -type d -print -quit) ]] || die "Unsafe CI dashboard entry."
[[ -x "$app/.venv/bin/python" && -d "$data/state" && -d "$data/brains" ]] ||
  die "Missing runtime or persistent state."
old_rev=$(curl -fsS --max-time 5 "$health/api/health" | python3 -c 'import sys,json; r=json.load(sys.stdin); assert r["status"]=="ok"; print(r["revision"])')
[[ "$old_rev" =~ ^[a-f0-9]{40}$ ]] || die "Existing revision is not identifiable."
# Run the helper beside this reviewed updater, NOT code unpacked from the candidate.
disk_guard="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)/deploy_disk_guard.py"
check_disk() {
  python3 -I -B "$disk_guard" "$1" /opt "$checkout" "$sha" "$web" "$app" ||
    die "Update refused before service stop; correct disk capacity or measurement errors."
}
check_disk stage
candidate=$(mktemp -d /opt/.jarvis-candidate.XXXXXXXX)
testdir=
previous=
stopped=0 swapped=0 installed=0
verify() {
  local want=$1 i body
  for i in $(seq 1 25); do
    if body=$(curl -fsS --max-time 2 "$health/api/health" 2>/dev/null) &&
       printf '%s' "$body" | python3 -c 'import sys,json; p=json.load(sys.stdin); assert p["status"]=="ok" and p["revision"]==sys.argv[1]' "$want" 2>/dev/null; then
      [[ $(systemctl show "$service" -p User --value) == jarvis ]] || return 1
      [[ $(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{}' "$health/api/chat/upload-base64") == 401 ]] || return 1
      curl -fsS --max-time 5 "$health/api/ready" >/dev/null || return 1
      return 0
    fi
    sleep 1
  done
  return 1
}
finish() {
  local rc=$?
  trap - EXIT
  if (( rc != 0 && stopped )); then
    if (( swapped )); then
      if systemctl stop "$service"; then
        local restore_ok=1
        if (( installed )); then mv -T -- "$app" "$previous/failed-app" || restore_ok=0; fi
        if (( restore_ok )); then
          if ! mv -T -- "$previous/app" "$app"; then restore_ok=0; fi
        fi
        if (( restore_ok )); then
          if [[ -e "$previous/prior-revision.conf" ]]; then
            install -m0644 "$previous/prior-revision.conf" "$drop" || restore_ok=0
          else
            rm -f -- "$drop" || restore_ok=0
          fi
        fi
        if (( ! restore_ok )); then
          printf 'Rollback requires attention: %s\n' "$previous" >&2
          exit 1
        fi
      else
        printf 'Could not stop failed release; rollback requires attention: %s\n' "$previous" >&2
        exit 1
      fi
    fi
    if systemctl daemon-reload && systemctl start "$service" && verify "$old_rev"; then
      printf 'Previous release restored: %s\n' "$old_rev" >&2
    else
      printf 'Rollback requires attention: %s\n' "$previous" >&2
      exit 1
    fi
  fi
  if (( rc != 0 && !stopped )) && [[ -n "$previous" ]]; then
    # Only our newly created, pre-stop metadata. Never remove a rollback tree.
    rm -f -- "$previous/prior-revision.conf" "$previous/new-revision.conf"
    rmdir -- "$previous" || true
  fi
  [[ ! -d "$candidate" ]] || rm -rf -- "$candidate"
  [[ -z "$testdir" || ! -d "$testdir" ]] || rm -rf -- "$testdir"
  exit "$rc"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
chmod 0755 "$candidate"
git -C "$checkout" archive "$sha" | tar --no-same-owner -x -C "$candidate"
# This updater deliberately keeps the tested dependency profile and installed
# workers. A separate reviewed migration is needed for changes to either.
cmp -s "$app/backend/requirements.txt" "$candidate/backend/requirements.txt" || die "Dependency change requires a separate migration."
office=deploy/connectors/libreoffice
for name in extract_socket.py extract_upload.py libreoffice_mcp.py mcp_socket_bridge.py; do
  cmp -s "/opt/jarvis-libreoffice/rootless-v2/$name" "$candidate/$office/$name" ||
    die "LibreOffice worker change requires a separate migration: $name"
done
for unit in jarvis-office-extract.socket jarvis-office-export.socket jarvis-office-extract@.service jarvis-office-export@.service; do
  sed 's@ /opt/jarvis-libreoffice/@ /opt/jarvis-libreoffice/rootless-v2/@g' "$candidate/$office/systemd/$unit" |
    cmp -s - "/etc/systemd/system/$unit" || die "Office unit change requires a separate migration: $unit"
done
mkdir -p "$candidate/dashboard/dist"
rsync -a --delete --chmod=D755,F644 -- "$web/" "$candidate/dashboard/dist/"
# Check startup under the service account against disposable data, with no
# production environment file and no access to external networks.
testdir=$(mktemp -d /opt/.jarvis-smoke.XXXXXXXX)
chown jarvis:jarvis "$testdir"
systemd-run --quiet --wait --collect --pipe \
  -p User=jarvis -p Group=jarvis -p NoNewPrivileges=yes -p ProtectHome=yes \
  -p PrivateNetwork=yes -p PrivateTmp=yes -p ProtectSystem=strict \
  -p "ReadWritePaths=$testdir" -p RuntimeMaxSec=40 \
  --working-directory="$candidate" --setenv=PYTHONDONTWRITEBYTECODE=1 \
  --setenv="HOME=$testdir" --setenv="JARVIS_STATE_DIR=$testdir/state" \
  --setenv="JARVIS_BRAINS_DIR=$testdir/brains" --setenv="PYTHONPATH=$candidate/backend" \
  --setenv=JARVIS_REQUIRE_LOGIN=1 --setenv=JARVIS_DISABLE_COMPOSIO=1 \
  "$app/.venv/bin/python" - <<'PY'
from fastapi.testclient import TestClient
from app.main import create_app
with TestClient(create_app(enable_scheduler=False)) as client:
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/chat/upload-base64", json={}).status_code == 401
    assert client.get("/").status_code == 200
PY
printf 'Candidate checks passed for %s (live: %s).\n' "$sha" "$old_rev"
[[ "$mode" == --apply ]] || exit 0
[[ $(systemctl show jarvis-backup.service -p ActiveState --value) == inactive ]] ||
  die "Backup is running or failed; resolve it before deployment."
[[ -n $(find "$data/state/backups" -maxdepth 1 -type f -name 'bkp_*.tar.gz.enc' -mmin -180 -print -quit) ]] ||
  die "No recent local encrypted backup; run and verify the backup first."
# Preserve the tested environment and host-local configuration, but never
# archive or transfer state/credentials. Both code trees stay on this server.
check_disk copy
for item in .venv .env runtime-bin .cutover; do
  if [[ -e "$app/$item" ]]; then
    [[ ! -e "$candidate/$item" && ! -L "$candidate/$item" ]] || die "Release includes a host-local path: $item"
    cp -a --reflink=auto -- "$app/$item" "$candidate/"
  fi
done
previous=$(mktemp -d /opt/.jarvis-rollback.XXXXXXXX)
if [[ -f "$drop" ]]; then cp -a -- "$drop" "$previous/prior-revision.conf"; fi
[[ $(stat -c %d "$app") == "$(stat -c %d "$candidate")" &&
   $(stat -c %d "$app") == "$(stat -c %d "$previous")" ]] || die "Application is on a different filesystem."
printf '[Service]\nEnvironment=JARVIS_RELEASE_SHA=%s\n' "$sha" > "$previous/new-revision.conf"
check_disk cutover
stopped=1
systemctl stop "$service"
mv -T -- "$app" "$previous/app"
swapped=1
mv -T -- "$candidate" "$app"
installed=1
install -m0644 "$previous/new-revision.conf" "$drop"
systemctl daemon-reload
systemctl start "$service"
verify "$sha" || die "Release health/auth check failed."
stopped=0
printf 'Deployed %s; previous application preserved at %s.\n' "$sha" "$previous/app"
