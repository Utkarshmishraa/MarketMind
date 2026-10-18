#!/usr/bin/env bash
# Pre-push check for agents (Codex/Claude): the client and Python checks the release gate runs, on a clean copy of HEAD.
# Run inside WSL as root:  wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/precheck.sh [client|python|ops|all]
# `client` = vitest, next build, client e2e and visual regression (scripts/client-e2e.sh), exactly as the release gate.
# Never links into the live node_modules (9 Oct 2026: a doubled `ln -s` wrote @scope/@scope links inside it).
set -uo pipefail
WHAT="${1:-all}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
W="$(mktemp -d /tmp/precheck.XXXXXX)"
trap 'rm -rf "$W"' EXIT
# T-657: logs live in a per-run folder that survives the run (fixed /tmp names left by a root run made every later
# build "fail" with permission denied, and the e2e logs vanished with $W).
LOGS="$(mktemp -d /tmp/precheck-logs.XXXXXX)"; echo "precheck logs: $LOGS"
git -C "$REPO" archive HEAD | tar -x -C "$W"
fail=0
if [ "$WHAT" = client ] || [ "$WHAT" = all ]; then
  NM=/opt/marketmind/mia/athena/app/client/node_modules
  C="$W/mia/athena/app/client"
  AIAD_NM=/opt/marketmind/aiad/apps/web/node_modules
  A="$W/aiad/apps/web"
  . "$REPO/scripts/nm-cache.sh"   # T-659: the commit's own lock when it differs from the deployed one
  NM="$(nm_for "$C" "$NM")"; NM="${NM:-/opt/marketmind/mia/athena/app/client/node_modules}"
  AIAD_NM="$(nm_for "$A" "$AIAD_NM")"; AIAD_NM="${AIAD_NM:-/opt/marketmind/aiad/apps/web/node_modules}"
  mkdir -p "$C/node_modules"
  for e in "$NM"/* "$NM"/.bin; do b="$(basename "$e")"; [ -e "$C/node_modules/$b" ] || [ -L "$C/node_modules/$b" ] || ln -sn "$e" "$C/node_modules/$b"; done
  mkdir -p "$A/node_modules"
  for e in "$AIAD_NM"/* "$AIAD_NM"/.bin; do b="$(basename "$e")"; [ -e "$A/node_modules/$b" ] || [ -L "$A/node_modules/$b" ] || ln -sn "$e" "$A/node_modules/$b"; done
  (cd "$C" && timeout 600 ./node_modules/.bin/vitest run) || { echo "PRECHECK FAIL: vitest"; fail=1; }
  # Same as the release gate: dead backend ports in the build, then client e2e + visual regression on it (T-618).
  (cd "$A" && NEXT_TELEMETRY_DISABLED=1 timeout 600 ./node_modules/.bin/next build --webpack >$LOGS/aiad-build.log 2>&1) || { echo "PRECHECK FAIL: AIAD web build (see $LOGS/aiad-build.log)"; grep -iE "error|failed" $LOGS/aiad-build.log | head -10; fail=1; }
  (cd "$C" && NEXT_PUBLIC_AIAD_URL=http://127.0.0.1:3110 NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 timeout 600 ./node_modules/.bin/next build >$LOGS/client-build.log 2>&1) || { echo "PRECHECK FAIL: next build (see $LOGS/client-build.log)"; grep -iE "error|failed" $LOGS/client-build.log | head -10; fail=1; }
  CLIENT_E2E_LOGDIR="$LOGS/client-e2e-logs" bash "$W/scripts/client-e2e.sh" "$C" | tee "$LOGS/client-e2e.out"
  grep -q '^\[PASS\] client e2e' "$LOGS/client-e2e.out" || { echo "PRECHECK FAIL: client e2e"; fail=1; }
  grep -q '^\[PASS\] visual regression' "$LOGS/client-e2e.out" || { echo "PRECHECK FAIL: visual regression"; fail=1; }
  # UPDATE_SNAPSHOTS=1: copy the regenerated baselines back into the checkout for review (tests/e2e/README.md).
  if [ "${UPDATE_SNAPSHOTS:-0}" = 1 ]; then cp -r "$C/tests/e2e/__screenshots__/." "$REPO/mia/athena/app/client/tests/e2e/__screenshots__/" && git -C "$REPO" status --short -- mia/athena/app/client/tests/e2e/__screenshots__; fi
fi
if [ "$WHAT" = python ] || [ "$WHAT" = all ]; then
  PY=/opt/marketmind/mia/.venv/bin/python
  for d in orchestrator/tests signal_engine/tests trade_tracker/tests insight_data/tests market_observability/tests strategy_lab/tests data_quality/tests data_backup/tests; do
    (cd "$W/mia" && timeout 900 "$PY" -m pytest -q -p no:cacheprovider "$d" | tail -1) || { echo "PRECHECK FAIL: $d"; fail=1; }
  done
  (cd "$W/mia/athena/app/ai" && timeout 600 "$PY" -m pytest -q -p no:cacheprovider tests -k "not native_windows" | tail -1) || { echo "PRECHECK FAIL: athena"; fail=1; }
fi
if [ "$WHAT" = ops ] || [ "$WHAT" = all ]; then
  bash "$REPO/scripts/cleanup-check.sh" || { echo "PRECHECK FAIL: cleanup (scripts/cleanup-check.sh)"; fail=1; }   # owner 18 Oct: cleanup is part of done
  (cd "$W" && timeout 600 /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops | tail -1) || { echo "PRECHECK FAIL: tests/ops"; fail=1; }
fi
[ "$fail" = 0 ] && echo "PRECHECK PASSED ($WHAT) for $(git -C "$REPO" rev-parse --short HEAD)" || echo "PRECHECK FAILED ($WHAT)"
exit "$fail"
