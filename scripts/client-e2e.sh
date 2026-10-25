#!/usr/bin/env bash
# T-618: client end-to-end tests (Playwright, every backend mocked, fixed clock) on a production build of the MIA client
# (mia/web). Owner 24 Oct 2026: no pixel baselines or screenshots; the look of a page is checked live in Chrome.
#
#   bash scripts/client-e2e.sh <client-dir> [extra playwright args, e.g. --grep "T-1515"]
#
# <client-dir> must already hold a `next build` (.next/BUILD_ID) and a Linux node_modules (the release gate and
# scripts/precheck.sh link the deployed one). The build is served with `next start` on a free loopback port with dead
# backend ports (AI_PORT/ORCHESTRATOR_PORT/TRACKER_PORT=9), PLAYWRIGHT_BASE_URL points every spec at it, and the server
# is stopped on exit. Every spec mocks its backends; tests/e2e/support/test.ts answers anything unmocked with a 503.
# Prints the gate's line:  [PASS|FAIL|SKIP] client e2e — ...
# T-1225: the separate AIAD web app is retired, so only the MIA build is served.
# Exit 0 = passed, 1 = a FAIL, 3 = SKIP (missing tooling or build; never reported as a PASS).
set -uo pipefail

C="${1:?usage: client-e2e.sh <client-dir> [playwright args]}"; shift
C="$(cd "$C" && pwd)" || exit 2
EXTRA=("$@")
LOGDIR="${CLIENT_E2E_LOGDIR:-$(mktemp -d /tmp/client-e2e.XXXXXX)}"   # not test-results/: Playwright empties it
mkdir -p "$LOGDIR"

skip() { echo "[SKIP] client e2e — $1"; exit 3; }
# T-1921 (build once, test the artifact): CLIENT_E2E_IMAGE=marketmind/web:<tag> serves the specs from that built web
# image (the one the deploy then ships) in a capped container instead of `next start` on a local build; GATE_DOCKER is
# the docker client (the Windows docker.exe through WSL interop: scripts/mm.ps1 gate passes it). Unset = as before.
IMAGE="${CLIENT_E2E_IMAGE:-}"
if [ -z "$IMAGE" ]; then
  [ -x "$C/node_modules/.bin/next" ] || skip "no next in $C/node_modules"
fi
[ -x "$C/node_modules/.bin/playwright" ] && [ -d "$C/node_modules/@playwright/test" ] || skip "no @playwright/test in $C/node_modules"
if [ -z "$IMAGE" ]; then
  [ -f "$C/.next/BUILD_ID" ] || skip "no production build in $C/.next (the build step failed or did not run)"
fi
# Same Chromium detection as the gate's -ui.cjs suites, plus the dev user's cache when run as root (precheck).
if [ -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ]; then
  for d in "$HOME/.cache/ms-playwright" /home/utkarsh/.cache/ms-playwright; do
    if ls "$d"/chromium* >/dev/null 2>&1; then export PLAYWRIGHT_BROWSERS_PATH="$d"; break; fi
  done
fi
ls "${PLAYWRIGHT_BROWSERS_PATH:-/nonexistent}"/chromium* >/dev/null 2>&1 || skip "Chromium not found (PLAYWRIGHT_BROWSERS_PATH or ~/.cache/ms-playwright)"

# T-1665: at most HEAVY_RUN_SLOTS heavy runs on the machine (a gate or precheck already holds its slots); workers
# sized from free memory, never above the caller's PW_WORKERS
source "$(dirname "$0")/heavy-run.sh"
heavy_run_acquire 1 "client e2e ($C)"
export PW_WORKERS="$(heavy_pw_workers "${PW_WORKERS:-4}")"

if [ -n "$IMAGE" ]; then
  . "$(dirname "$0")/client-e2e-image.sh"
  start_image_server "$C" "$IMAGE" "$LOGDIR" || exit 1   # sets PLAYWRIGHT_BASE_URL, prints its own [FAIL] line
  trap stop_image_server EXIT
  stop_server() { stop_image_server; }
else
PORT="$(node -e "const s=require('net').createServer();s.listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})")" || skip "no free port"
export PLAYWRIGHT_BASE_URL="http://127.0.0.1:$PORT"
SERVER_LOG="$LOGDIR/next-start.log"
# T-1208: server-rendered pages read MIA's config from the Orchestrator; the stub answers that one read with the fixture
source "$(dirname "$0")/e2e-orchestrator-stub.sh"
start_orchestrator_stub "$C" "$LOGDIR" || { echo "[FAIL] client e2e — no Orchestrator stub"; exit 1; }
# T-788: the machine role is a fixture ("Live machine"); without it the server read the host's /etc/mia/mia.conf, and
# the reformatted dev PC (no MIA_ROLE) rendered "Machine role not set".
# T-1810: the build stamp is the server's run-time environment (a fixture here, as the container's in Docker)
(cd "$C" && exec setsid env NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 MARKETMIND_ROLE=live \
  MARKETMIND_BUILD_SHA="${MARKETMIND_BUILD_SHA:-e2e0b1d5}" ./node_modules/.bin/next start -p "$PORT" -H 127.0.0.1) >"$SERVER_LOG" 2>&1 &
SERVER_PID=$!
stop_server() {
  kill -TERM -- "-$SERVER_PID" 2>/dev/null || kill -TERM "$SERVER_PID" 2>/dev/null
  wait "$SERVER_PID" 2>/dev/null
  stop_orchestrator_stub
}
trap stop_server EXIT

ready=0
for _ in $(seq 1 120); do
  if node -e "fetch(process.env.PLAYWRIGHT_BASE_URL+'/dashboard').then(r=>process.exit(r.status<500?0:1),()=>process.exit(1))" 2>/dev/null; then ready=1; break; fi
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 0.5
done
if [ "$ready" != 1 ]; then
  echo "[FAIL] client e2e — next start did not serve $PLAYWRIGHT_BASE_URL"; tail -15 "$SERVER_LOG"; exit 1
fi
fi
NOTESTS=(); [ "${#EXTRA[@]}" -gt 0 ] && NOTESTS=(--pass-with-no-tests)
rc=0
# Gate aaab946c: the page-load budget specs (wall-clock first-content limits, tests/e2e/t1515-*, t1439-*) failed at
# 1509-1892 ms against 1500 while 8 Playwright workers and the gate's Python shards shared the CPUs; alone they take
# 290-520 ms on the same build. Specs tagged @timing therefore run after the rest, on ONE worker, inside the same
# "client e2e" verdict (the Python TIMING files' rule in release-gate.sh). Budgets and assertions are unchanged.
count() { sed 's/\x1b\[[0-9;]*m//g' "$1" | grep -oE "^ *[0-9]+ $2" | tail -1 | tr -dc 0-9; }
step() {   # label, log name, grep flag, pattern
  local label="$1" log="$LOGDIR/$2.log" filter="$3" pattern="$4"
  local files
  files="$(cd "$C" && ./node_modules/.bin/playwright test --list "$filter" "$pattern" "${EXTRA[@]}" 2>/dev/null | sed -n 's/.*Total: [0-9]* tests\{0,1\} in \([0-9]*\) files\{0,1\}.*/\1/p')"
  (cd "$C" && CI=1 timeout 1200 ./node_modules/.bin/playwright test "$filter" "$pattern" --reporter=list "${NOTESTS[@]}" "${EXTRA[@]}") >"$log" 2>&1
  local code=$? passed failed skipped
  passed="$(count "$log" passed)"; failed="$(count "$log" failed)"; skipped="$(count "$log" skipped)"
  if [ "$2" = client-e2e ]; then   # the @timing specs, alone on one worker, into the same verdict
    local tlog="$LOGDIR/client-e2e-timing.log" tcode
    (cd "$C" && CI=1 PW_WORKERS=1 timeout 600 ./node_modules/.bin/playwright test --grep @timing --reporter=list --pass-with-no-tests "${EXTRA[@]}") >"$tlog" 2>&1
    tcode=$?
    cat "$tlog" >>"$log"
    [ "$tcode" = 0 ] || code=$tcode
    local tp tf
    tp="$(count "$tlog" passed)"; tf="$(count "$tlog" failed)"
    passed=$(( ${passed:-0} + ${tp:-0} ))
    [ -n "$tf" ] && failed=$(( ${failed:-0} + tf ))
  fi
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
step "client e2e" client-e2e --grep-invert @timing
trap - EXIT; stop_server
exit "$rc"
