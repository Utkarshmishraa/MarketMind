#!/usr/bin/env bash
# Pre-push check for agents (Codex/Claude): the client and Python checks the release gate runs, on a clean copy of HEAD.
# Run inside WSL as root:  wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/precheck.sh [client|python|ops|all]
# Never links into the live node_modules (9 Oct 2026: a doubled `ln -s` wrote @scope/@scope links inside it).
set -uo pipefail
WHAT="${1:-all}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
W="$(mktemp -d /tmp/precheck.XXXXXX)"
trap 'rm -rf "$W"' EXIT
git -C "$REPO" archive HEAD | tar -x -C "$W"
fail=0
if [ "$WHAT" = client ] || [ "$WHAT" = all ]; then
  NM=/opt/marketmind/mia/athena/app/client/node_modules
  C="$W/mia/athena/app/client"
  mkdir -p "$C/node_modules"
  for e in "$NM"/* "$NM"/.bin; do b="$(basename "$e")"; [ -e "$C/node_modules/$b" ] || [ -L "$C/node_modules/$b" ] || ln -sn "$e" "$C/node_modules/$b"; done
  (cd "$C" && timeout 600 ./node_modules/.bin/vitest run) || { echo "PRECHECK FAIL: vitest"; fail=1; }
  (cd "$C" && timeout 600 ./node_modules/.bin/next build >/tmp/precheck-build.log 2>&1) || { echo "PRECHECK FAIL: next build (see /tmp/precheck-build.log)"; grep -iE "error|failed" /tmp/precheck-build.log | head -10; fail=1; }
fi
if [ "$WHAT" = python ] || [ "$WHAT" = all ]; then
  PY=/opt/marketmind/mia/.venv/bin/python
  for d in orchestrator/tests signal_engine/tests trade_tracker/tests insight_data/tests market_observability/tests; do
    (cd "$W/mia" && timeout 900 "$PY" -m pytest -q -p no:cacheprovider "$d" | tail -1) || { echo "PRECHECK FAIL: $d"; fail=1; }
  done
  (cd "$W/mia/athena/app/ai" && timeout 600 "$PY" -m pytest -q -p no:cacheprovider tests -k "not native_windows" | tail -1) || { echo "PRECHECK FAIL: athena"; fail=1; }
fi
if [ "$WHAT" = ops ] || [ "$WHAT" = all ]; then
  (cd "$W" && timeout 600 /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops | tail -1) || { echo "PRECHECK FAIL: tests/ops"; fail=1; }
fi
[ "$fail" = 0 ] && echo "PRECHECK PASSED ($WHAT) for $(git -C "$REPO" rev-parse --short HEAD)" || echo "PRECHECK FAILED ($WHAT)"
exit "$fail"
