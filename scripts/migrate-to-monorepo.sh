#!/usr/bin/env bash
# One-time switch of an installed machine from separate clones (/opt/mia = MIA repo, /opt/aiad = AIAD repo)
# to the MarketMind monorepo layout (/opt/marketmind clone; /opt/mia and /opt/aiad symlink to its folders).
# Runtime files (venvs, node_modules, builds, data, .env.local) are MOVED (same filesystem rename, nothing
# copied or deleted); the old trees stay as /opt/mia.pre-monorepo and /opt/aiad.pre-monorepo. On a failed
# health check everything is moved back automatically.
#   sudo bash scripts/migrate-to-monorepo.sh [--ref develop]
set -Eeuo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
REF=develop; MONO=/opt/marketmind; MIA_USER=mia
while [ $# -gt 0 ]; do case "$1" in --ref) REF="$2"; shift 2 ;; *) echo "Unknown $1"; exit 2 ;; esac; done
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
LOG=/var/log/marketmind-migrate.log; exec > >(tee -a "$LOG") 2>&1
echo "=== monorepo migration $(date -Is) ref=$REF ==="
for d in /opt/mia /opt/aiad; do
  [ -L "$d" ] && { echo "$d is already a link: nothing to do"; exit 0; }
  [ -d "$d/.git" ] || { echo "$d is not a separate git clone; unexpected layout, stopping"; exit 1; }
done
[ -e "$MONO" ] && { echo "$MONO already exists; move it aside first"; exit 1; }
for d in /opt/mia /opt/aiad; do
  [ -z "$(git -C "$d" status --porcelain --untracked-files=no)" ] || { echo "$d has local changes; commit them first"; exit 1; }
done
UNITS=(mia-athena mia-orchestrator mia-tracker mia-client aiad-api aiad-web)
mkdir -p /var/lib/marketmind; echo "monorepo migration $(date -Is)" > /var/lib/marketmind/maintenance
trap 'rm -f /var/lib/marketmind/maintenance' EXIT

echo "[1/5] Clone MarketMind $REF to $MONO"
git config --system --get-all safe.directory | grep -qxF "$SUITE_DIR" || git config --system --add safe.directory "$SUITE_DIR"
git config --system --get-all safe.directory | grep -qxF "$MONO" || git config --system --add safe.directory "$MONO"
for p in "$SUITE_DIR/.git" "$MONO/.git"; do git config --system --get-all safe.directory | grep -qxF "$p" || git config --system --add safe.directory "$p"; done
install -d -o "$MIA_USER" -g "$MIA_USER" "$MONO"
runuser -u "$MIA_USER" -- git clone --quiet --branch "$REF" "$SUITE_DIR" "$MONO"
url="$(git -C "$SUITE_DIR" remote get-url origin 2>/dev/null || true)"
[ -n "$url" ] && runuser -u "$MIA_USER" -- git -C "$MONO" remote add upstream "$url" || true
echo "      $MONO @ $(git -C "$MONO" rev-parse --short HEAD)"

echo "[2/5] Stop services"
systemctl stop "${UNITS[@]}"

MOVED="/root/monorepo-migration-moved-$(date +%Y%m%d%H%M%S).txt"; : > "$MOVED"
move_runtime() { # old new: move every ignored path (runtime state) from the old tree into the new one
  local old="$1" new="$2" p
  while IFS= read -r p; do
    p="${p%/}"; [ -e "$old/$p" ] || continue
    [ -e "$new/$p" ] && { echo "      keep existing $new/$p (old copy stays in place)"; continue; }
    mkdir -p "$(dirname "$new/$p")"; mv "$old/$p" "$new/$p"; echo "$old/$p|$new/$p" >> "$MOVED"
  done < <(git -C "$old" ls-files --others --ignored --exclude-standard --directory)
}
rollback() {
  echo "ROLLBACK: restoring the separate clones"
  systemctl stop "${UNITS[@]}" || true
  for d in mia aiad; do [ -L "/opt/$d" ] && rm "/opt/$d"; [ -d "/opt/$d.pre-monorepo" ] && mv "/opt/$d.pre-monorepo" "/opt/$d"; done
  tac "$MOVED" | while IFS='|' read -r from to; do [ -e "$to" ] && mv "$to" "$from"; done
  systemctl start "${UNITS[@]}"; echo "Rolled back; $MONO left for inspection."
}
trap 'rollback; rm -f /var/lib/marketmind/maintenance' ERR

echo "[3/5] Move runtime state (data, venvs, builds, credentials) into the new tree"
move_runtime /opt/mia "$MONO/mia"
move_runtime /opt/aiad "$MONO/aiad"
echo "      $(wc -l < "$MOVED") paths moved (list: $MOVED)"

echo "[4/5] Switch links"
mv /opt/mia /opt/mia.pre-monorepo; ln -s "$MONO/mia" /opt/mia
mv /opt/aiad /opt/aiad.pre-monorepo; ln -s "$MONO/aiad" /opt/aiad
dirty="$(git -C "$MONO" status --porcelain --untracked-files=no)"
[ -z "$dirty" ] || { echo "$MONO not clean after move:"; echo "$dirty"; false; }

echo "[5/5] Start and verify"
systemctl daemon-reload; systemctl start "${UNITS[@]}"
bash /opt/mia/scripts/app.sh health --wait 150
ok=0; for _ in $(seq 1 30); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://127.0.0.1:3100/)" = 200 ] && { ok=1; break; }; sleep 3; done
[ "$ok" = 1 ] || { echo "AIAD web not answering"; false; }
trap - ERR
echo "MIGRATION OK — /opt/mia -> $MONO/mia, /opt/aiad -> $MONO/aiad; old trees kept as /opt/*.pre-monorepo"
