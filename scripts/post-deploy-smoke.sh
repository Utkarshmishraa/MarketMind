#!/usr/bin/env bash
# T-1133: run the read-only post-deploy Playwright smoke from WSL against the live stack.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/post-deploy-smoke.sh <deployed sha>
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SHA="${1:-}"
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
export NODE_PATH=/opt/marketmind/mia/web/node_modules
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
node "$REPO/scripts/post-deploy-smoke.cjs" --base "$BASE" ${SHA:+--sha "$SHA"} --stamp "${3:-$SHA}" ${4:+--pages "$4"} \
  ${BASELINE:+--baseline "$BASELINE"} --out "$OUT"
code=$?
printf 'exit\t%s\nended\t%s\n' "$code" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >>"$OUT/attempt.txt"
# T-1416 (23 Oct: in-session deploys smoked here directly never reached the history, so the cleanup dropped their
# rollback images): a passed smoke of the live stack puts its commit at the top of good-history.txt (dedup, newest 20).
# last-good.txt stays mm.ps1's (the hotfix lane's base is the last FULL deploy).
if [ "$code" -eq 0 ] && [ -n "$SHA" ] && [ "$BASE" = "$PROD_URL" ]; then
  hist="$DIR/good-history.txt"
  { echo "$SHA8"; [ -f "$hist" ] && tr -d '\r' <"$hist" | grep -vx "$SHA8"; } | grep -E '^[0-9a-f]{7,40}$' | head -20 >"$hist.tmp" && mv "$hist.tmp" "$hist"
fi
# T-1539: a passed smoke of the live stack (every page, not a hotfix's few) is the next run's failed-request baseline
if [ "$code" -eq 0 ] && [ "$BASE" = "$PROD_URL" ] && [ -z "${4:-}" ]; then
  echo "$OUT" >"$DIR/last-good-run.txt"
fi
exit "$code"
