#!/usr/bin/env bash
# T-618: client end-to-end + visual regression on a production build of the MIA client (mia/web).
#
#   bash scripts/client-e2e.sh <client-dir> [extra playwright args, e.g. --grep "visual: dashboard"]
#
# <client-dir> must already hold a `next build` (.next/BUILD_ID) and a Linux node_modules (the release gate and
# scripts/precheck.sh link the deployed one). The build is served with `next start` on a free loopback port with dead
# backend ports (AI_PORT/ORCHESTRATOR_PORT/TRACKER_PORT=9), PLAYWRIGHT_BASE_URL points every spec at it, and the server
# is stopped on exit. Every spec mocks its backends; tests/e2e/support/test.ts answers anything unmocked with a 503.
# Prints the gate's lines:  [PASS|FAIL|SKIP] client e2e — ...   and   [PASS|FAIL|SKIP] visual regression — ...
# Exit 0 = both passed, 1 = a FAIL, 3 = SKIP (missing tooling or build; never reported as a PASS).
# UPDATE_SNAPSHOTS=1 rewrites the visual baselines that changed (tests/e2e/README.md: a baseline update needs a reason).
set -uo pipefail

C="${1:?usage: client-e2e.sh <client-dir> [playwright args]}"; shift
C="$(cd "$C" && pwd)" || exit 2
AIAD_DIR="$(cd "$C/../../aiad/apps/web" && pwd)" || exit 2   # mia/web is two levels below the repo root (T-1200)
EXTRA=("$@")
LOGDIR="${CLIENT_E2E_LOGDIR:-$(mktemp -d /tmp/client-e2e.XXXXXX)}"   # not test-results/: Playwright empties it
mkdir -p "$LOGDIR"

skip() { echo "[SKIP] client e2e — $1"; echo "[SKIP] visual regression — $1"; exit 3; }
[ -x "$C/node_modules/.bin/next" ] || skip "no next in $C/node_modules"
[ -x "$C/node_modules/.bin/playwright" ] && [ -d "$C/node_modules/@playwright/test" ] || skip "no @playwright/test in $C/node_modules"
[ -f "$C/.next/BUILD_ID" ] || skip "no production build in $C/.next (the build step failed or did not run)"
[ -x "$AIAD_DIR/node_modules/.bin/next" ] || skip "no next in $AIAD_DIR/node_modules"
[ -f "$AIAD_DIR/.next/BUILD_ID" ] || skip "no AIAD web production build in $AIAD_DIR/.next"
# Same Chromium detection as the gate's -ui.cjs suites, plus the dev user's cache when run as root (precheck).
if [ -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ]; then
  for d in "$HOME/.cache/ms-playwright" /home/utkarsh/.cache/ms-playwright; do
    if ls "$d"/chromium* >/dev/null 2>&1; then export PLAYWRIGHT_BROWSERS_PATH="$d"; break; fi
  done
fi
ls "${PLAYWRIGHT_BROWSERS_PATH:-/nonexistent}"/chromium* >/dev/null 2>&1 || skip "Chromium not found (PLAYWRIGHT_BROWSERS_PATH or ~/.cache/ms-playwright)"

PORT="$(node -e "const s=require('net').createServer();s.listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})")" || skip "no free port"
AIAD_PORT=3110
node -e "const s=require('net').createServer();s.once('error',()=>process.exit(1));s.listen($AIAD_PORT,'127.0.0.1',()=>s.close())" || skip "AIAD test port $AIAD_PORT is already in use"
export PLAYWRIGHT_BASE_URL="http://127.0.0.1:$PORT"
export AIAD_WEB_BASE_URL="http://127.0.0.1:$AIAD_PORT"
SERVER_LOG="$LOGDIR/next-start.log"
# T-788: the machine role is a fixture (the baselines show "Live machine"); without it the server read the host's
# /etc/mia/mia.conf, and the reformatted dev PC (no MIA_ROLE) rendered "Machine role not set" and failed the visuals.
(cd "$C" && exec setsid env NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 MARKETMIND_ROLE=live \
  ./node_modules/.bin/next start -p "$PORT" -H 127.0.0.1) >"$SERVER_LOG" 2>&1 &
SERVER_PID=$!
AIAD_LOG="$LOGDIR/aiad-next-start.log"
(cd "$AIAD_DIR" && exec setsid env NEXT_TELEMETRY_DISABLED=1 ./node_modules/.bin/next start -p "$AIAD_PORT" -H 127.0.0.1) >"$AIAD_LOG" 2>&1 &
AIAD_PID=$!
stop_server() {
  kill -TERM -- "-$SERVER_PID" 2>/dev/null || kill -TERM "$SERVER_PID" 2>/dev/null
  kill -TERM -- "-$AIAD_PID" 2>/dev/null || kill -TERM "$AIAD_PID" 2>/dev/null
  wait "$SERVER_PID" 2>/dev/null; wait "$AIAD_PID" 2>/dev/null
}
trap stop_server EXIT

ready=0
for _ in $(seq 1 120); do
  if node -e "fetch(process.env.PLAYWRIGHT_BASE_URL+'/dashboard').then(r=>process.exit(r.status<500?0:1),()=>process.exit(1))" 2>/dev/null; then ready=1; break; fi
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 0.5
done
if [ "$ready" != 1 ]; then
  echo "[FAIL] client e2e — next start did not serve $PLAYWRIGHT_BASE_URL"; tail -15 "$SERVER_LOG"
  echo "[FAIL] visual regression — no server"; exit 1
fi
aiad_ready=0
for _ in $(seq 1 120); do
  if node -e "fetch(process.env.AIAD_WEB_BASE_URL).then(r=>process.exit(r.status<500?0:1),()=>process.exit(1))" 2>/dev/null; then aiad_ready=1; break; fi
  kill -0 "$AIAD_PID" 2>/dev/null || break
  sleep 0.5
done
if [ "$aiad_ready" != 1 ]; then
  echo "[FAIL] client e2e — AIAD web did not serve $AIAD_WEB_BASE_URL"; tail -15 "$AIAD_LOG"
  echo "[FAIL] visual regression — no AIAD fixture server"; exit 1
fi

UPDATE="--update-snapshots=none"   # the gate never writes a baseline
[ "${UPDATE_SNAPSHOTS:-0}" = 1 ] && UPDATE="--update-snapshots=changed"
NOTESTS=(); [ "${#EXTRA[@]}" -gt 0 ] && NOTESTS=(--pass-with-no-tests)
rc=0
step() {   # label, log name, grep flag
  local label="$1" log="$LOGDIR/$2.log" filter="$3"
  local files
  files="$(cd "$C" && ./node_modules/.bin/playwright test --list "$filter" @visual "${EXTRA[@]}" 2>/dev/null | sed -n 's/.*Total: [0-9]* tests\{0,1\} in \([0-9]*\) files\{0,1\}.*/\1/p')"
  (cd "$C" && CI=1 timeout 1200 ./node_modules/.bin/playwright test "$filter" @visual --reporter=list "$UPDATE" "${NOTESTS[@]}" "${EXTRA[@]}") >"$log" 2>&1
  local code=$? passed failed skipped
  passed="$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -oE '^ *[0-9]+ passed' | tail -1 | tr -dc 0-9)"
  failed="$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -oE '^ *[0-9]+ failed' | tail -1 | tr -dc 0-9)"
  skipped="$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -oE '^ *[0-9]+ skipped' | tail -1 | tr -dc 0-9)"
  if [ "$code" = 0 ] && [ "${passed:-0}" -gt 0 ]; then
    echo "[PASS] $label — ${files:-?} specs, ${passed} tests passed${skipped:+, $skipped skipped (test.fixme quarantine)}"
  elif [ "$code" = 0 ] && [ "${#EXTRA[@]}" -gt 0 ]; then
    echo "[SKIP] $label — no tests match ${EXTRA[*]}"
  else
    echo "[FAIL] $label — ${failed:-?} tests failed in ${files:-?} specs (exit $code; log $log)"
    sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -E '^\s+[0-9]+\) |✘|Error:|expected|Received|diff' | head -30
    rc=1
  fi
}
step "client e2e" client-e2e --grep-invert
step "visual regression" visual-regression --grep
trap - EXIT; stop_server
exit "$rc"
