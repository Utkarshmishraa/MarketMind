#!/usr/bin/env bash
# Pre-push check for agents (Codex/Claude): the release gate's own suites of one area, on a clean copy of HEAD.
# Run inside WSL as root:  wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh scripts/precheck.sh [client|python|ops|all]
# T-1531: this is a thin caller of `scripts/release-gate.sh --area <area> HEAD`, so a precheck runs exactly the gate's
# job table for that area (area_of in release-gate.sh): client = vitest, next build, client e2e (Playwright, mocked),
# dashboard JS, node --test (core/tests, tests/e2e/*.test.cjs), browser smoke and the desk browser panels; python = every core/ and ai/ pytest suite
# (sharded, TIMING files serial); ops = tests/ops, the shell tests, the Windows deploy-script tests and the Docker
# context check. `all` is the full gate (the release gate: once per release, not while developing).
# ops and all also run scripts/cleanup-check.sh (owner 18 Oct: cleanup is part of done; not a gate suite).
set -uo pipefail
WHAT="${1:-all}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
case "$WHAT" in client|python|ops|all) ;; *) echo "usage: precheck.sh client|python|ops|all" >&2; exit 2 ;; esac
# T-1494: the client checks (next build + Playwright) are refused in the change freeze, like the gate; python and ops
# stay allowed (no override, T-1773; T-3802: in session a change goes live through mm gate + mm deploy)
if [ "$WHAT" = client ] || [ "$WHAT" = all ]; then
  python3 "$REPO/scripts/market_hours_guard.py" "precheck $WHAT" || exit 2
fi
# T-1665: a precheck is one heavy run (all = the full gate: both slots); it waits, never fails, for a free slot
source "$REPO/scripts/heavy-run.sh"
if [ "$WHAT" = all ]; then heavy_run_acquire 2 "precheck all"; else heavy_run_acquire 1 "precheck $WHAT"; fi
# owner, 11 Nov 2026: 75 = the shared heavy-work lock refused it (a backtest runs or the VM is short of memory)
[ "$?" = 75 ] && { echo "PRECHECK REFUSED ($WHAT): the shared heavy-work lock (a backtest runs or the VM is short of memory)"; exit 75; }
[ -d /opt/node/bin ] && export PATH="/opt/node/bin:$PATH"
# T-657: logs live in a per-run folder that survives the run (fixed /tmp names left by a root run made every later
# build "fail" with permission denied). The gate's work dir (its own folder, T-1561) is kept until its logs are copied
# here, then freed.
LOGS="$(mktemp -d /tmp/precheck-logs.XXXXXX)"; echo "precheck logs: $LOGS"
free_gate() {
  local groot; groot="$(cat "$LOGS/gate-root" 2>/dev/null)"
  [ -n "$groot" ] && [ -d "$groot" ] || return 0
  [ -d "$groot/logs" ] && cp -r "$groot/logs/." "$LOGS/" 2>/dev/null
  rm -rf "$groot"
}
trap free_gate EXIT
fail=0
if [ "$WHAT" = ops ] || [ "$WHAT" = all ]; then
  bash "$REPO/scripts/cleanup-check.sh" || { echo "PRECHECK FAIL: cleanup (scripts/cleanup-check.sh)"; fail=1; }
fi
GATE_KEEP=1 GATE_ROOT_FILE="$LOGS/gate-root" bash "$REPO/scripts/release-gate.sh" --area "$WHAT" HEAD | tee "$LOGS/gate.out"
[ "${PIPESTATUS[0]}" = 0 ] || { echo "PRECHECK FAIL: release gate, area $WHAT (failed suites in $LOGS/gate.out)"; fail=1; }
[ "$fail" = 0 ] && echo "PRECHECK PASSED ($WHAT) for $(git -C "$REPO" rev-parse --short HEAD)" || echo "PRECHECK FAILED ($WHAT)"
exit "$fail"
