#!/usr/bin/env bash
# T-1131 market-hours hotfix checks, run through scripts/mm.ps1 hotfix <service> <sha>.
# Light enough to run beside the live stack: the changed-area suites of the commits since the last good deployed SHA
# (scripts/dev-gate.sh with DEV_GATE_TESTS=1), on a git archive of the exact commit. The full gate still runs after the
# close before the same change reaches main.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"; SHA="${1:?sha}"; SERVICE="${2:-}"
BASE="$(cat "$REPO/local-data/deploy-smoke/last-good.txt" 2>/dev/null | tr -d '\r\n')"
[ -n "$BASE" ] || BASE="$(git -C "$REPO" rev-parse "$SHA~1")"
echo "[hotfix-check] $SERVICE $SHA (changes since $BASE)"
cd "$REPO" && DEV_GATE_TESTS=1 TMPDIR=/dev/shm nice -n 10 bash scripts/dev-gate.sh "$SHA" "$BASE"
