#!/usr/bin/env bash
# One-time move of a machine from the legacy MIA layout (services running from the Windows checkout under
# /mnt/<drive>) to the standard layout (/opt/mia, `mia` user). Data is COPIED, never moved or deleted;
# the legacy checkout stays untouched as a fallback. Rollback: scripts/rollback-legacy-mia.sh
#   sudo bash scripts/migrate-legacy-mia.sh --legacy "/mnt/d/Projects/Market Inteli Assist"
set -Eeuo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
LEGACY=""; APP=/opt/mia; REF=develop
while [ $# -gt 0 ]; do case "$1" in --legacy) LEGACY="$2"; shift 2 ;; --ref) REF="$2"; shift 2 ;; *) echo "Unknown $1"; exit 2 ;; esac; done
[ "$(id -u)" -eq 0 ] || { echo "Run as root"; exit 1; }
[ -d "$LEGACY/orchestrator" ] || { echo "Legacy checkout not found: $LEGACY"; exit 1; }
LOG=/var/log/marketmind-migrate.log; exec > >(tee -a "$LOG") 2>&1
echo "=== migrate $(date -Is) from $LEGACY ==="
# Pause the watchdog: it must not restart services while their databases are being copied.
mkdir -p /var/lib/marketmind; echo "migration $(date -Is)" > /var/lib/marketmind/maintenance
trap 'rm -f /var/lib/marketmind/maintenance' EXIT
UNITS=(mia-athena mia-orchestrator mia-tracker mia-client)

echo "[1/6] Back up current unit files and config"
BK="/root/mia-migration-backup-$(date +%Y%m%d%H%M%S)"; mkdir -p "$BK/units" "$BK/etc-mia"
for u in "${UNITS[@]}"; do cp "/etc/systemd/system/$u.service" "$BK/units/" 2>/dev/null || true; done
cp -a /etc/mia/. "$BK/etc-mia/"; echo "$BK" > /root/mia-migration-backup.latest
echo "      backup: $BK"

echo "[2/6] Install the standard layout (services keep running meanwhile)"
bash "$LEGACY/scripts/bootstrap-wsl.sh" --source "$SUITE_DIR/mia" --ref "$REF" --app-dir "$APP" \
  --skip-models --no-start --replace-units

echo "[3/6] Stop services for a consistent copy"
systemctl stop "${UNITS[@]}"

echo "[4/6] Copy runtime data (legacy copy stays untouched)"
for d in orchestrator/data trade_tracker/data telegram_bot/data athena/data athena/app/ai/data replay_lab/data replay_lab/reports athena/app/app; do
  if [ -d "$LEGACY/$d" ]; then
    mkdir -p "$APP/$d"; rsync -rlt "$LEGACY/$d/" "$APP/$d/"   # no perms: drvfs modes would dirty tracked files
    printf '      %-26s %s\n' "$d" "$(du -sh "$APP/$d" | cut -f1)"
  fi
done
chown -R mia:mia "$APP/orchestrator/data" "$APP/trade_tracker/data" "$APP/athena/data" "$APP/replay_lab" 2>/dev/null || true
for d in telegram_bot/data athena/app/ai/data athena/app/app; do [ -d "$APP/$d" ] && chown -R mia:mia "$APP/$d"; done
bad=0
while IFS= read -r -d '' db; do
  r="$(sqlite3 "$db" 'PRAGMA quick_check;' 2>&1 | head -1)"
  [ "$r" = ok ] || { echo "      INTEGRITY $db: $r"; bad=1; }
done < <(find "$APP" -path "$APP/athena/app/client" -prune -o \( -name '*.sqlite3' -o -name '*.db' \) -type f -print0)
[ "$bad" -eq 0 ] && echo "      SQLite integrity: all copies ok" || echo "      WARNING: integrity issues above (legacy originals untouched)"

echo "[5/6] Kite credentials: one file, the copy the broker accepts"
creds="$APP/athena/app/ai/.env.local"
valid() { # file -> 0 if its key/token pair is accepted by Kite (read-only profile call; values never printed)
  local k t; k="$(grep -E '^(ZERODHA|KITE)_API_KEY=' "$1" | head -1 | cut -d= -f2-)"; t="$(grep -E '^(ZERODHA|KITE)_ACCESS_TOKEN=' "$1" | head -1 | cut -d= -f2-)"
  [ -n "$k" ] && [ -n "$t" ] && [ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' -H "X-Kite-Version: 3" -H "Authorization: token $k:$t" https://api.kite.trade/user/profile)" = 200 ]
}
chosen=""
for candidate in "$LEGACY/athena/app/ai/.env.local" /etc/mia/athena.env; do
  [ -f "$candidate" ] && valid "$candidate" && { chosen="$candidate"; break; }
done
[ -z "$chosen" ] && [ -f "$LEGACY/athena/app/ai/.env.local" ] && chosen="$LEGACY/athena/app/ai/.env.local"
if [ -n "$chosen" ]; then
  { grep -vE '^(ZERODHA|KITE)_' "$LEGACY/athena/app/ai/.env.local" 2>/dev/null || true; grep -E '^(ZERODHA|KITE)_' "$chosen"; } > "$creds"
  chown mia:mia "$creds"; chmod 600 "$creds"
  valid "$creds" && echo "      Kite session valid (from ${chosen##*/})" || echo "      Kite token not currently valid: log in again via Settings"
fi
# A copy in the systemd EnvironmentFile would override every future in-app login with a stale token.
sed -i -E '/^(ZERODHA|KITE)_/d' /etc/mia/athena.env

echo "[6/6] Start the standard layout"
systemctl daemon-reload
systemctl restart "${UNITS[@]}"
if bash "$APP/scripts/app.sh" health --wait 150; then echo "MIGRATION OK — legacy checkout untouched; backup $BK"
else echo "Health check failed — roll back with: sudo bash $SUITE_DIR/scripts/rollback-legacy-mia.sh"; exit 1; fi
