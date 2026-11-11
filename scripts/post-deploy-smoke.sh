#!/usr/bin/env bash
# T-1133: run the read-only Playwright smoke from WSL against the live stack. T-2123: on demand only (`mm smoke`); a
# deploy runs the HTTP post-deploy check (scripts/post_deploy_check.py) instead.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/post-deploy-smoke.sh <deployed sha>
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SHA="${1:-}"
# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL): the on-demand Playwright smoke does not run until that date
# (exit 3: not run, never a pass; no attempt folder). The deploy's HTTP post-deploy check is unaffected.
if pw_off="$(source "$REPO/scripts/heavy-run.sh" && heavy_playwright_off)"; then echo "$pw_off"; exit 3; fi
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
# T-2290: Playwright from the install that matches core/web/package-lock.json (scripts/nm-cache.sh nm_for: the cached
# `npm ci` the gate uses; the first run after a lock change installs it once), never a shared folder
. "$REPO/scripts/nm-cache.sh"
NODE_PATH="$(nm_for "$REPO/core/web")"; export NODE_PATH
# T-1575: production's URL from the one list of environments (deploy/docker/environments.json); the dev stack passes its own
PROD_URL="$(node -p 'require(process.argv[1]).environments.prod.url' "$REPO/deploy/docker/environments.json")"
BASE="${2:-${SMOKE_BASE:-$PROD_URL}}"
# T-1459 (22 Oct: a deploy rolled itself back and the rollback's smoke of the same SHA overwrote the failed attempt's
# evidence): one folder per attempt, <UTC stamp>-<sha8>, never reused; latest.txt names the newest one.
DIR="$REPO/local-data/deploy-smoke"
SHA8="${SHA:0:8}"
OUT="$DIR/$(date -u +%Y%m%dT%H%M%SZ)-${SHA8:-latest}"
base="$OUT"; n=2
while [ -e "$OUT" ]; do OUT="$base-$n"; n=$((n + 1)); done
mkdir -p "$DIR" && mkdir "$OUT" || { echo "[FAIL] post-deploy smoke: cannot create $OUT"; exit 1; }
echo "$OUT" >"$DIR/latest.txt"
printf 'sha\t%s\nbase\t%s\nstamp\t%s\npages\t%s\nstarted\t%s\n' "${SHA:-}" "$BASE" "${3:-$SHA}" "${4:-all}" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$OUT/attempt.txt"
# T-1539: the live stack's failed-request counts are compared with its last good run (last-good-run.txt names its folder)
BASELINE=""
if [ "$BASE" = "$PROD_URL" ] && [ -f "$DIR/last-good-run.txt" ]; then
  prev="$(tr -d '\r' <"$DIR/last-good-run.txt")"
  [ -f "$prev/result.json" ] && BASELINE="$prev/result.json"
fi
# T-1253: $4 = the pages to smoke, comma separated (a one-service hotfix passes its service's pages); empty = every page
if [ -z "$NODE_PATH" ]; then
  echo "[FAIL] post-deploy smoke: no node_modules matching core/web/package-lock.json (scripts/nm-cache.sh nm_for)"; code=1
else
  node "$REPO/scripts/post-deploy-smoke.cjs" --base "$BASE" ${SHA:+--sha "$SHA"} --stamp "${3:-$SHA}" ${4:+--pages "$4"} \
    ${BASELINE:+--baseline "$BASELINE"} --out "$OUT"
  code=$?
fi
printf 'exit\t%s\nended\t%s\n' "$code" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$OUT/attempt.txt"
# T-2123: this browser smoke is on demand only (`mm smoke`), never part of a deploy; the rollback history
# (good-history.txt) is written by the post-deploy check (scripts/post_deploy_check.py), its one writer.
# T-1539: a passed smoke of the live stack (every page, not a hotfix's few) is the next run's failed-request baseline
if [ "$code" -eq 0 ] && [ "$BASE" = "$PROD_URL" ] && [ -z "${4:-}" ]; then
  echo "$OUT" >"$DIR/last-good-run.txt"
fi
exit "$code"
