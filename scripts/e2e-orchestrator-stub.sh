# shellcheck shell=bash
# T-1208: sourced by the client e2e runners (scripts/client-e2e.sh, scripts/collaboration-targeted-playwright.sh).
# Server-rendered pages read MIA's config from the Orchestrator (GET /api/orchestrator/config-context), where
# Playwright's routes cannot reach; this starts the stub that answers that one read with the generated fixture
# (core/web/tests/e2e/support/orchestrator-stub.cjs) and drops everything else, like the dead backend port.
#   start_orchestrator_stub <client-dir> <log-dir>   sets ORCH_STUB_PID and ORCHESTRATOR_INTERNAL_URL (exported)
#   stop_orchestrator_stub

start_orchestrator_stub() {
  local port_file="$2/orchestrator-stub.port"
  rm -f "$port_file"
  node "$1/tests/e2e/support/orchestrator-stub.cjs" "$port_file" >"$2/orchestrator-stub.log" 2>&1 &
  ORCH_STUB_PID=$!
  for _ in $(seq 1 100); do
    [ -s "$port_file" ] && break
    kill -0 "$ORCH_STUB_PID" 2>/dev/null || break
    sleep 0.1
  done
  [ -s "$port_file" ] || { echo "e2e Orchestrator stub did not start"; tail -5 "$2/orchestrator-stub.log"; return 1; }
  export ORCHESTRATOR_INTERNAL_URL="http://127.0.0.1:$(cat "$port_file")"
}

stop_orchestrator_stub() {
  [ -n "${ORCH_STUB_PID:-}" ] || return 0
  kill -TERM "$ORCH_STUB_PID" 2>/dev/null
  wait "$ORCH_STUB_PID" 2>/dev/null
  ORCH_STUB_PID=""
  return 0
}
