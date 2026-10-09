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
      --cred "$APP/athena/app/ai/.env.local=600:$ME:$GRP" --cred "$ETC/orchestrator.env=600:$ME:$GRP")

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
ok "777 directories -> 2750 (setgid, D-11)" '[ "$(mode "$APP/orchestrator/data")" = 2750 ] && [ "$(mode "$APP/replay_lab/data/live_sessions")" = 2750 ]'
ok "0700 directory -> 2750" '[ "$(mode "$VAR/archive")" = 2750 ]'
ok "every runtime directory is setgid (D-11)" '[ -z "$(find "$APP/orchestrator/data" "$APP/replay_lab/data" "$APP/athena/app/ai/data" "$VAR" -type d ! -perm -2000)" ]'
ok "a file created later inherits the service group" '(umask 0027; touch "$APP/replay_lab/data/live_sessions/new.jsonl") && [ "$(stat -c %G "$APP/replay_lab/data/live_sessions/new.jsonl")" = "$GRP" ]'
ok "no secret is group-readable after fix" '[ -z "$(find "$APP/athena/app/ai/.env.local" "$ETC/orchestrator.env" "$VAR/session_token" -perm /0044)" ]'
ok "644 tracked file -> 640" '[ "$(mode "$APP/athena/app/ai/data/migrations/001.sql")" = 640 ]'
ok "600 secret file stays 600" '[ "$(mode "$VAR/session_token")" = 600 ]'
ok "755 executable -> 750 (x kept)" '[ "$(mode "$VAR/helper.sh")" = 750 ]'
ok "fifo loses other bits" '[ "$(mode "$APP/orchestrator/data/fifo")" = 640 ]'
ok "symlink target outside the root untouched" '[ "$(mode "$T/outside/target")" = 777 ]'
ok "symlinked directory outside the root untouched" '[ "$(mode "$T/outside")" = "$outside_mode" ]'
ok ".env.local -> 600" '[ "$(mode "$APP/athena/app/ai/.env.local")" = 600 ]'
ok "/etc/mia env -> 600 (D-11)" '[ "$(mode "$ETC/orchestrator.env")" = 600 ]'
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

ok "default credential list covers /etc/aiad/aiad.env at 600 root:root (F-7, D-11)" 'grep -q "/etc/aiad/aiad.env=600:root:root" "$PERMS"'
ok "default credential list: /etc/mia env files 600 root:root (D-11)" 'grep -q "/etc/mia/athena.env=600:root:root" "$PERMS" && grep -q "/etc/mia/orchestrator.env=600:root:root" "$PERMS"'
ok "default credential list: .env.local 600 service user" 'grep -q "athena/app/ai/.env.local=600:\$MIA_USER:\$MIA_USER" "$PERMS"'
ok "no default credential is group-readable" '! grep -E "\.env[a-z.]*=6[4-7]0:" "$PERMS"'
ok "installer creates aiad.env 0600 root:root (F-7, D-11)" 'grep -q "chown root:root \"\$ENVA\"; chmod 0600 \"\$ENVA\"" "$HERE/install-suite.sh"'
ok "bootstrap creates /etc/mia env files 0600 root:root (D-11)" 'grep -q "chown root:root \"/etc/mia/\$name.env\"; chmod 0600" "$HERE/../mia/scripts/bootstrap-wsl.sh"'
ok "installer: AIAD data and archive roots are setgid 2750 (D-11)" '[ "$(grep -c "install -d -o \"\$MIA_USER\" -g \"\$MIA_USER\" -m 2750" "$HERE/install-suite.sh")" -ge 2 ] && ! grep -q "install -d -o \"\$MIA_USER\" -g \"\$MIA_USER\" -m 0750" "$HERE/install-suite.sh"'
ok "installer adds the operator to the service group (D-11)" 'grep -q "operator-group.sh\" apply --group" "$HERE/install-suite.sh"'

# T-228 / D-11: operator detection (fake passwd; detect never changes anything).
PW="$T/passwd"
printf '%s\n' 'root:x:0:0:root:/root:/bin/bash' 'mia:x:998:998::/var/lib/mia:/usr/sbin/nologin' \
  'nobody:x:65534:65534::/nonexistent:/usr/sbin/nologin' 'svc:x:1001:1001::/home/svc:/usr/sbin/nologin' \
  'alice:x:1000:1000::/home/alice:/bin/bash' 'bob:x:1002:1002::/home/bob:/bin/bash' > "$PW"
OG="$HERE/operator-group.sh"
ok "detect: SUDO_USER wins" '[ "$(SUDO_USER=bob bash "$OG" detect --passwd "$PW")" = bob ]'
ok "detect: no SUDO_USER -> first uid>=1000 login account" '[ "$(env -u SUDO_USER -u MM_OPERATOR bash "$OG" detect --passwd "$PW")" = alice ]'
ok "detect: SUDO_USER=root is ignored" '[ "$(SUDO_USER=root bash "$OG" detect --passwd "$PW")" = alice ]'
ok "detect: never the service user" '[ "$(SUDO_USER=mia bash "$OG" detect --passwd "$PW" --service-user mia)" = alice ]'
ok "detect: a nologin account is never the operator" '[ "$(SUDO_USER=svc bash "$OG" detect --passwd "$PW")" = alice ]'
ok "detect: --operator overrides" '[ "$(SUDO_USER=alice bash "$OG" detect --passwd "$PW" --operator bob)" = bob ]'
printf '%s\n' 'root:x:0:0:root:/root:/bin/bash' 'mia:x:998:998::/var/lib/mia:/usr/sbin/nologin' > "$T/passwd-none"
ok "detect: no operator account -> empty (installer skips)" '[ -z "$(env -u SUDO_USER -u MM_OPERATOR bash "$OG" detect --passwd "$T/passwd-none")" ]'
if [ "$(id -u)" -ne 0 ]; then
  out="$(bash "$OG" apply --passwd "$PW" 2>&1)"; rc=$?
  ok "apply refuses without root" '[ $rc -ne 0 ] && grep -q "must run as root" <<<"$out"'
fi
ok "operator-group.sh never touches credential files" '! grep -qE "\.env|chmod" "$OG"'

echo; echo "runtime-perms self-test: $pass pass, $failn fail"
[ "$failn" -eq 0 ]
