#!/usr/bin/env bash
# T-215 self-test for scripts/runtime-perms.sh on a throwaway tree. No root needed, touches nothing outside mktemp.
#   wsl -d Ubuntu-22.04 -- bash /mnt/d/Projects/MarketMind/scripts/test-runtime-perms.sh
# Must run on a Linux filesystem (WSL /tmp), not on /mnt/<drive> where NTFS ignores chmod.
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PERMS="$HERE/runtime-perms.sh"
ME="$(id -un)"; GRP="$(id -gn)"
T="$(mktemp -d /tmp/mm-perms-test.XXXXXX)"; trap 'chmod -R u+rwx "$T" 2>/dev/null; rm -rf "$T"' EXIT
pass=0; failn=0
ok() { if eval "$2"; then printf '\033[32m[PASS]\033[0m %s\n' "$1"; pass=$((pass+1)); else printf '\033[31m[FAIL]\033[0m %s  (%s)\n' "$1" "$2"; failn=$((failn+1)); fi; }
mode() { stat -c %a "$1"; }

# Tree shaped like the deployed install: app data roots, a /var/lib-style root, credential files.
APP="$T/opt/mia"; VAR="$T/var/lib/mia/insight-data"; ETC="$T/etc/mia"
mkdir -p "$APP/orchestrator/data" "$APP/replay_lab/data/live_sessions/2026-10-05" "$APP/athena/app/ai/data/logs" \
         "$APP/athena/app/ai/data/migrations" "$VAR/archive" "$ETC" "$T/outside"
for f in orchestrator/data/orchestrator.sqlite3 orchestrator/data/orchestrator.sqlite3-wal orchestrator/data/orchestrator.sqlite3-shm \
         orchestrator/data/orchestrator.log replay_lab/data/replay.sqlite3 replay_lab/data/live_sessions/2026-10-05/bars.jsonl \
         athena/app/ai/data/logs/athena.log; do echo data > "$APP/$f"; chmod 0777 "$APP/$f"; done
echo sql > "$APP/athena/app/ai/data/migrations/001.sql"; chmod 0644 "$APP/athena/app/ai/data/migrations/001.sql"
echo tok > "$VAR/session_token"; chmod 0600 "$VAR/session_token"
printf '#!/bin/sh\n' > "$VAR/helper.sh"; chmod 0755 "$VAR/helper.sh"
echo snap > "$VAR/snapshots.db"; chmod 0644 "$VAR/snapshots.db"
chmod 0777 "$APP/orchestrator/data" "$APP/replay_lab/data" "$APP/replay_lab/data/live_sessions" "$APP/athena/app/ai/data/logs"
chmod 0700 "$VAR/archive"
echo outside > "$T/outside/target"; chmod 0777 "$T/outside/target"
ln -s "$T/outside/target" "$APP/replay_lab/data/link-out"          # a symlink must never be followed
ln -s "$T/outside" "$APP/orchestrator/data/dirlink"
mkfifo "$APP/orchestrator/data/fifo" && chmod 0666 "$APP/orchestrator/data/fifo"
printf 'SECRET=never-printed\n' > "$APP/athena/app/ai/.env.local"; chmod 0644 "$APP/athena/app/ai/.env.local"
printf 'X=1\n' > "$ETC/orchestrator.env"; chmod 0666 "$ETC/orchestrator.env"
outside_mode="$(stat -c %a "$T/outside")"
sha_before="$(sha256sum "$APP/athena/app/ai/.env.local" "$ETC/orchestrator.env")"

ARGS=(--user "$ME" --app-dir "$APP" --root "$APP/orchestrator/data" --root "$APP/replay_lab/data"
      --root "$APP/athena/app/ai/data" --root "$APP/trade_tracker/data" --root "$VAR"
      --cred "$APP/athena/app/ai/.env.local=600:$ME:$GRP" --cred "$ETC/orchestrator.env=640:$ME:$GRP")

out="$(bash "$PERMS" check "${ARGS[@]}" 2>&1)"; rc=$?
ok "check fails on the 777 tree" '[ $rc -eq 1 ]'
ok "check names world-writable paths" 'grep -q "world-writable: .*orchestrator.sqlite3" <<<"$out"'
ok "check reports credential modes" 'grep -q "env.local is 644" <<<"$out"'
ok "check never prints credential contents" '! grep -q never-printed <<<"$out"'

out="$(bash "$PERMS" fix "${ARGS[@]}" 2>&1)"; rc=$?
ok "fix exits 0" '[ $rc -eq 0 ]'
ok "fix never prints credential contents" '! grep -q never-printed <<<"$out"'
ok "777 database -> 640" '[ "$(mode "$APP/orchestrator/data/orchestrator.sqlite3")" = 640 ]'
ok "777 -wal/-shm -> 640" '[ "$(mode "$APP/orchestrator/data/orchestrator.sqlite3-wal")" = 640 ] && [ "$(mode "$APP/orchestrator/data/orchestrator.sqlite3-shm")" = 640 ]'
ok "777 log -> 640" '[ "$(mode "$APP/athena/app/ai/data/logs/athena.log")" = 640 ]'
ok "777 directories -> 750" '[ "$(mode "$APP/orchestrator/data")" = 750 ] && [ "$(mode "$APP/replay_lab/data/live_sessions")" = 750 ]'
ok "0700 directory -> 750" '[ "$(mode "$VAR/archive")" = 750 ]'
ok "644 tracked file -> 640" '[ "$(mode "$APP/athena/app/ai/data/migrations/001.sql")" = 640 ]'
ok "600 secret file stays 600" '[ "$(mode "$VAR/session_token")" = 600 ]'
ok "755 executable -> 750 (x kept)" '[ "$(mode "$VAR/helper.sh")" = 750 ]'
ok "fifo loses other bits" '[ "$(mode "$APP/orchestrator/data/fifo")" = 640 ]'
ok "symlink target outside the root untouched" '[ "$(mode "$T/outside/target")" = 777 ]'
ok "symlinked directory outside the root untouched" '[ "$(mode "$T/outside")" = "$outside_mode" ]'
ok ".env.local -> 600" '[ "$(mode "$APP/athena/app/ai/.env.local")" = 600 ]'
ok "/etc/mia env -> 640" '[ "$(mode "$ETC/orchestrator.env")" = 640 ]'
ok "credential contents unchanged" '[ "$(sha256sum "$APP/athena/app/ai/.env.local" "$ETC/orchestrator.env")" = "$sha_before" ]'
ok "no world-writable path left" '[ -z "$(find "$APP" "$VAR" \( -type f -o -type d \) -perm -0002 ! -path "*/outside*")" ]'
ok "missing root (trade_tracker/data) is skipped, not created" '[ ! -e "$APP/trade_tracker/data" ]'
ok "service user can still write the database" 'echo more >> "$APP/orchestrator/data/orchestrator.sqlite3"'

out="$(bash "$PERMS" check "${ARGS[@]}" 2>&1)"; rc=$?
ok "check passes after fix" '[ $rc -eq 0 ]'
out="$(bash "$PERMS" fix "${ARGS[@]}" 2>&1)"
ok "second fix changes nothing (idempotent)" 'grep -q "perms: 0 change(s)" <<<"$out"'

out="$(bash "$PERMS" fix --user "$ME" --root / --cred "/nonexistent=600:$ME:$GRP" 2>&1)"; rc=$?
ok "refuses / as a root" '[ $rc -ne 0 ] && grep -q "not a dedicated data directory" <<<"$out"'
out="$(bash "$PERMS" fix --user "$ME" --root /etc/mia --cred "/nonexistent=600:$ME:$GRP" 2>&1)"; rc=$?
ok "refuses /etc paths" '[ $rc -ne 0 ] || [ ! -e /etc/mia ]'
out="$(bash "$PERMS" fix --user "$ME" --app-dir "$APP" --root "$APP" --cred "/nonexistent=600:$ME:$GRP" 2>&1)"; rc=$?
ok "refuses the whole app directory" '[ $rc -ne 0 ] && grep -q "not a dedicated data directory" <<<"$out"'

ok "default credential list covers /etc/aiad/aiad.env at 640 (F-7)" 'grep -q "/etc/aiad/aiad.env=640:root:" "$PERMS"'
ok "installer creates aiad.env 0640 (F-7)" 'grep -q "chmod 0640 .*F-7: not world-readable" "$HERE/install-suite.sh"'

echo; echo "runtime-perms self-test: $pass pass, $failn fail"
[ "$failn" -eq 0 ]
