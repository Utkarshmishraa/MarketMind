# shellcheck shell=bash
# T-1208: sourced by the client e2e runners (scripts/client-e2e.sh, scripts/collaboration-targeted-playwright.sh).
# Server-rendered pages read core's config from the ideas service (GET /api/ideas/config-context), where
# Playwright's routes cannot reach; this starts the stub that answers that one read with the generated fixture
# (core/web/tests/e2e/support/ideas-stub.cjs) and drops everything else, like the dead backend port.
#   start_ideas_stub <client-dir> <log-dir>   sets ORCH_STUB_PID and ORCHESTRATOR_INTERNAL_URL (exported)
#   stop_ideas_stub

start_ideas_stub() {
  local port_file="$2/ideas-stub.port"
  rm -f "$port_file"
  node "$1/tests/e2e/support/ideas-stub.cjs" "$port_file" >"$2/ideas-stub.log" 2>&1 &
  ORCH_STUB_PID=$!
  for _ in $(seq 1 100); do
    [ -s "$port_file" ] && break
    kill -0 "$ORCH_STUB_PID" 2>/dev/null || break
    sleep 0.1
  done
  [ -s "$port_file" ] || { echo "e2e ideas stub did not start"; tail -5 "$2/ideas-stub.log"; return 1; }
  export ORCHESTRATOR_INTERNAL_URL="http://127.0.0.1:$(cat "$port_file")"
}

stop_ideas_stub() {
  [ -n "${ORCH_STUB_PID:-}" ] || return 0
  kill -TERM "$ORCH_STUB_PID" 2>/dev/null
  wait "$ORCH_STUB_PID" 2>/dev/null
  ORCH_STUB_PID=""
  return 0
}
