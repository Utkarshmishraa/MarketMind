#!/usr/bin/env bash
# Build and run only the named mocked client Playwright specs from an immutable task archive.
set -euo pipefail
# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL): no Playwright run until that date (exit 3: not run, never a pass)
if pw_off="$(source "$(dirname "$0")/heavy-run.sh" && heavy_playwright_off)"; then echo "$pw_off"; exit 3; fi

C="${1:?usage: collaboration-targeted-playwright.sh <client-dir> <tests/e2e/*.spec.ts...>}"; shift
[ "$#" -gt 0 ] || { echo "no targeted Playwright specs supplied" >&2; exit 2; }
for spec in "$@"; do
  case "$spec" in tests/e2e/*.spec.js|tests/e2e/*.spec.jsx|tests/e2e/*.spec.ts|tests/e2e/*.spec.tsx) ;;
    *) echo "refusing non-E2E path: $spec" >&2; exit 2;;
  esac
  [ -f "$C/$spec" ] || { echo "missing targeted spec: $spec" >&2; exit 2; }
done

source "$(dirname "$0")/nm-cache.sh"
source "$(dirname "$0")/e2e-orchestrator-stub.sh"
CLIENT_NM="$(nm_for "$C" "${CLIENT_NM:-}")"

link_modules() {
  mkdir -p "$2"
  for entry in "$1"/* "$1"/.bin; do
    name="$(basename "$entry")"
    [ -e "$2/$name" ] || [ -L "$2/$name" ] || ln -s "$entry" "$2/$name"
  done
}
[ -x "$CLIENT_NM/.bin/next" ] && [ -d "$CLIENT_NM/@playwright/test" ] || { echo "client Next/Playwright dependencies unavailable" >&2; exit 3; }
link_modules "$CLIENT_NM" "$C/node_modules"

if [ -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ]; then
  for browser_dir in "$HOME/.cache/ms-playwright" /home/utkarsh/.cache/ms-playwright; do
    if ls "$browser_dir"/chromium* >/dev/null 2>&1; then PLAYWRIGHT_BROWSERS_PATH="$browser_dir"; break; fi
  done
fi
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}"
ls "$PLAYWRIGHT_BROWSERS_PATH"/chromium* >/dev/null 2>&1 || { echo "Chromium not found for targeted Playwright" >&2; exit 3; }

# T-1665: one heavy-run slot for the build + Playwright run; workers sized from free memory
source "$(dirname "$0")/heavy-run.sh"
heavy_run_acquire 1 "targeted Playwright ($C)"
export PW_WORKERS="$(heavy_pw_workers "${PW_WORKERS:-4}")"

free_port() {
  node -e "const s=require('net').createServer();s.listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})"
}
CLIENT_PORT="$(free_port)"
LOGDIR="$(mktemp -d /tmp/collaboration-playwright.XXXXXX)"
CLIENT_PID=""
stop_servers() {
  for pid in "$CLIENT_PID"; do
    [ -n "$pid" ] || continue
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  stop_orchestrator_stub
  rm -rf "$LOGDIR"
}
trap stop_servers EXIT

(cd "$C" && NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 ./node_modules/.bin/next build) >"$LOGDIR/client-build.log" 2>&1 || { tail -30 "$LOGDIR/client-build.log"; exit 1; }

# T-1208: server-rendered pages read MIA's config from the Orchestrator; the stub answers that one read with the fixture
start_orchestrator_stub "$C" "$LOGDIR"
(cd "$C" && exec setsid env NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 MARKETMIND_BUILD_SHA="${MARKETMIND_BUILD_SHA:-e2e0b1d5}" ./node_modules/.bin/next start -p "$CLIENT_PORT" -H 127.0.0.1) >"$LOGDIR/client-start.log" 2>&1 & CLIENT_PID=$!
export PLAYWRIGHT_BASE_URL="http://127.0.0.1:$CLIENT_PORT"
wait_ready() {
  label="$1"; url="$2"; pid="$3"; log="$4"; ready=0
  for _ in $(seq 1 120); do
    if node -e "fetch(process.argv[1]).then(r=>process.exit(r.status<500?0:1),()=>process.exit(1))" "$url" 2>/dev/null; then ready=1; break; fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.5
  done
  [ "$ready" = 1 ] || { echo "targeted $label build did not start"; tail -25 "$log"; return 1; }
}
wait_ready client "$PLAYWRIGHT_BASE_URL/dashboard" "$CLIENT_PID" "$LOGDIR/client-start.log"
result=0
log="$LOGDIR/targeted.log"
set +e
(cd "$C" && CI=1 timeout 1200 ./node_modules/.bin/playwright test "$@" --reporter=list --pass-with-no-tests) >"$log" 2>&1
code=$?
set -e
if [ "$code" = 0 ]; then
  cat "$log"
else
  tail -40 "$log"
  result=1
fi
exit "$result"
