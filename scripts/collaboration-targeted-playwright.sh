#!/usr/bin/env bash
# Build and run only the named mocked client Playwright specs from an immutable task archive.
set -euo pipefail

C="${1:?usage: collaboration-targeted-playwright.sh <client-dir> <tests/e2e/*.spec.ts...>}"; shift
AIAD_DIR="$(cd "$C/../../aiad/apps/web" && pwd)"   # mia/web is two levels below the repo root (T-1200)
[ "$#" -gt 0 ] || { echo "no targeted Playwright specs supplied" >&2; exit 2; }
for spec in "$@"; do
  case "$spec" in tests/e2e/*.spec.js|tests/e2e/*.spec.jsx|tests/e2e/*.spec.ts|tests/e2e/*.spec.tsx) ;;
    *) echo "refusing non-E2E path: $spec" >&2; exit 2;;
  esac
  [ -f "$C/$spec" ] || { echo "missing targeted spec: $spec" >&2; exit 2; }
done

source "$(dirname "$0")/nm-cache.sh"
CLIENT_NM="$(nm_for "$C" /opt/marketmind/mia/web/node_modules)"
AIAD_NM="$(nm_for "$AIAD_DIR" /opt/marketmind/aiad/apps/web/node_modules)"
CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"
AIAD_NM="${AIAD_NM:-/opt/marketmind/aiad/apps/web/node_modules}"

link_modules() {
  mkdir -p "$2"
  for entry in "$1"/* "$1"/.bin; do
    name="$(basename "$entry")"
    [ -e "$2/$name" ] || [ -L "$2/$name" ] || ln -s "$entry" "$2/$name"
  done
}
[ -x "$CLIENT_NM/.bin/next" ] && [ -d "$CLIENT_NM/@playwright/test" ] || { echo "client Next/Playwright dependencies unavailable" >&2; exit 3; }
[ -x "$AIAD_NM/.bin/next" ] || { echo "AIAD Next dependency unavailable" >&2; exit 3; }
link_modules "$CLIENT_NM" "$C/node_modules"
link_modules "$AIAD_NM" "$AIAD_DIR/node_modules"

if [ -z "${PLAYWRIGHT_BROWSERS_PATH:-}" ]; then
  for browser_dir in "$HOME/.cache/ms-playwright" /home/utkarsh/.cache/ms-playwright; do
    if ls "$browser_dir"/chromium* >/dev/null 2>&1; then PLAYWRIGHT_BROWSERS_PATH="$browser_dir"; break; fi
  done
fi
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-}"
ls "$PLAYWRIGHT_BROWSERS_PATH"/chromium* >/dev/null 2>&1 || { echo "Chromium not found for targeted Playwright" >&2; exit 3; }

free_port() {
  node -e "const s=require('net').createServer();s.listen(0,'127.0.0.1',()=>{console.log(s.address().port);s.close()})"
}
CLIENT_PORT="$(free_port)"
AIAD_PORT="$(free_port)"
while [ "$AIAD_PORT" = "$CLIENT_PORT" ]; do AIAD_PORT="$(free_port)"; done
LOGDIR="$(mktemp -d /tmp/collaboration-playwright.XXXXXX)"
CLIENT_PID=""; AIAD_PID=""
stop_servers() {
  for pid in "$CLIENT_PID" "$AIAD_PID"; do
    [ -n "$pid" ] || continue
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  rm -rf "$LOGDIR"
}
trap stop_servers EXIT

(cd "$AIAD_DIR" && NEXT_TELEMETRY_DISABLED=1 ./node_modules/.bin/next build --webpack) >"$LOGDIR/aiad-build.log" 2>&1 || { tail -30 "$LOGDIR/aiad-build.log"; exit 1; }
(cd "$C" && NEXT_PUBLIC_AIAD_URL="http://127.0.0.1:$AIAD_PORT" NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 ./node_modules/.bin/next build) >"$LOGDIR/client-build.log" 2>&1 || { tail -30 "$LOGDIR/client-build.log"; exit 1; }

(cd "$AIAD_DIR" && exec setsid env NEXT_TELEMETRY_DISABLED=1 ./node_modules/.bin/next start -p "$AIAD_PORT" -H 127.0.0.1) >"$LOGDIR/aiad-start.log" 2>&1 & AIAD_PID=$!
(cd "$C" && exec setsid env NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 ./node_modules/.bin/next start -p "$CLIENT_PORT" -H 127.0.0.1) >"$LOGDIR/client-start.log" 2>&1 & CLIENT_PID=$!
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
wait_ready AIAD "http://127.0.0.1:$AIAD_PORT" "$AIAD_PID" "$LOGDIR/aiad-start.log"
wait_ready client "$PLAYWRIGHT_BASE_URL/dashboard" "$CLIENT_PID" "$LOGDIR/client-start.log"
result=0
for filter in --grep-invert --grep; do
  marker='@visual'
  [ "$filter" = '--grep-invert' ] && marker='@visual'
  log="$LOGDIR/${filter#--grep}.log"
  set +e
  (cd "$C" && CI=1 timeout 1200 ./node_modules/.bin/playwright test "$filter" "$marker" "$@" \
    --reporter=list --update-snapshots=none --pass-with-no-tests) >"$log" 2>&1
  code=$?
  set -e
  if [ "$code" = 0 ]; then
    cat "$log"
  else
    tail -40 "$log"
    result=1
  fi
done
exit "$result"
