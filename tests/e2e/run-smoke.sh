#!/usr/bin/env bash
# Browser smoke stage (T-255). Starts the Orchestrator and the Tracker from MIA_DIR (the archived release commit)
# on spare ports with temp databases and NO Kite credentials, then runs tests/e2e/smoke.cjs against them.
#   bash tests/e2e/run-smoke.sh [MIA_DIR]          env: MIA_PY, PLAYWRIGHT_MODULE, GATE_ALLOW_NO_BROWSER=1
# Exit 0 pass, 1 assertions failed, 2 browser unavailable (a FAIL unless GATE_ALLOW_NO_BROWSER=1), 3 setup error.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIA_DIR="${1:-$(cd "$HERE/../../mia" && pwd)}"
MIA_PY="${MIA_PY:-/opt/marketmind/mia/.venv/bin/python}"
PW="${PLAYWRIGHT_MODULE:-/opt/marketmind/mia/web/node_modules/@playwright/test}"
TMP="$(mktemp -d /tmp/mm-smoke.XXXXXX)"; pids=()
cleanup() {
  for p in "${pids[@]:-}"; do [ -n "$p" ] && kill "$p" 2>/dev/null; done
  sleep 0.5
  for p in "${pids[@]:-}"; do [ -n "$p" ] && kill -9 "$p" 2>/dev/null; done
  rm -rf "$TMP"
}
trap cleanup EXIT

if [ ! -d "$PW" ] || ! ls "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"/chromium* >/dev/null 2>&1; then
  if [ "${GATE_ALLOW_NO_BROWSER:-0}" = 1 ]; then echo "[SKIP] browser smoke - Chromium/Playwright unavailable (GATE_ALLOW_NO_BROWSER=1)"; exit 0; fi
  echo "[FAIL] browser smoke - Playwright/Chromium not found ($PW, ${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}). The gate never skips silently: install it, or set GATE_ALLOW_NO_BROWSER=1 knowingly."
  exit 2
fi
free_port() { "$MIA_PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()'; }
OP="$(free_port)"; TP="$(free_port)"
export PYTHONPATH="$MIA_DIR" PYTHONDONTWRITEBYTECODE=1 MARKET_TELEMETRY_URL="http://127.0.0.1:1/none"
export ORCHESTRATOR_DB_PATH="$TMP/orchestrator.sqlite3" ORCHESTRATOR_PORT="$OP" ORCHESTRATOR_HOST=127.0.0.1
export TRADE_TRACKER_URL="http://127.0.0.1:$TP" SERVER_KITE_ENV_FILE="$TMP/no-kite.env"
export TRACKER_DB_PATH="$TMP/tracker.sqlite3" APPROVAL_INBOX_URL="http://127.0.0.1:$OP/api/orchestrator/inbox/events" ORCHESTRATOR_API_BASE_URL="http://127.0.0.1:$OP"
export ORCHESTRATOR_TRADING_MODE=SHADOW
# T-1190: every write route needs the service token; a throwaway one for this run (smoke.cjs adds it to the Desk's
# writes the way the web proxy does in production)
"$MIA_PY" -c 'import secrets,sys; open(sys.argv[1],"w").write(secrets.token_hex(32))' "$TMP/service-token"
export MARKETMIND_SERVICE_TOKEN_FILE="$TMP/service-token"
# the Desk is served from this random port; like production (its default port), its own origin may write (web_guard)
export MIA_ALLOWED_ORIGINS="http://127.0.0.1:$OP,http://localhost:$OP"
(cd "$MIA_DIR" && exec "$MIA_PY" -m uvicorn trade_tracker.api:create_app --factory --host 127.0.0.1 --port "$TP" >"$TMP/tracker.log" 2>&1) &
pids+=($!)
(cd "$MIA_DIR" && exec "$MIA_PY" -m uvicorn orchestrator.main:app --host 127.0.0.1 --port "$OP" >"$TMP/orch.log" 2>&1) &
pids+=($!)
up=0
for _ in $(seq 1 60); do
  if curl -s -m 2 -o /dev/null "http://127.0.0.1:$OP/health" && curl -s -m 2 -o /dev/null "http://127.0.0.1:$TP/api/tracker/status"; then up=1; break; fi
  sleep 1
done
if [ "$up" != 1 ]; then echo "[FAIL] browser smoke - servers did not start on :$OP/:$TP"; tail -20 "$TMP/orch.log" "$TMP/tracker.log"; exit 3; fi
echo "Smoke servers up: Orchestrator :$OP, Tracker :$TP (temp databases, no Kite)"
ORCH_URL="http://127.0.0.1:$OP" PLAYWRIGHT_MODULE="$PW" timeout 150 node "$HERE/smoke.cjs"; rc=$?
if [ "$rc" -ne 0 ]; then echo "--- orchestrator log tail"; tail -15 "$TMP/orch.log"; fi
exit $rc
