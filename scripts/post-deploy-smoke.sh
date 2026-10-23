#!/usr/bin/env bash
# T-1133: run the read-only post-deploy Playwright smoke from WSL against the live stack.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/post-deploy-smoke.sh <deployed sha>
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SHA="${1:-}"
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
export NODE_PATH=/opt/marketmind/mia/web/node_modules
BASE="${2:-${SMOKE_BASE:-http://127.0.0.1:3300}}"   # T-1137: the dev stack passes http://127.0.0.1:3400
# T-1253: $4 = the pages to smoke, comma separated (a one-service hotfix passes its service's pages); empty = every page
node "$REPO/scripts/post-deploy-smoke.cjs" --base "$BASE" ${SHA:+--sha "$SHA"} --stamp "${3:-$SHA}" ${4:+--pages "$4"} \
  --out "$REPO/local-data/deploy-smoke/${SHA:-latest}"
code=$?
# T-1416 (23 Oct: in-session deploys smoked here directly never reached the history, so the cleanup dropped their
# rollback images): a passed smoke of the live stack puts its commit at the top of good-history.txt (dedup, newest 20).
# last-good.txt stays mm.ps1's (the hotfix lane's base is the last FULL deploy).
if [ "$code" -eq 0 ] && [ -n "$SHA" ] && [ "$BASE" = "http://127.0.0.1:3300" ]; then
  hist="$REPO/local-data/deploy-smoke/good-history.txt"; sha8="${SHA:0:8}"
  { echo "$sha8"; [ -f "$hist" ] && tr -d '\r' <"$hist" | grep -vx "$sha8"; } | grep -E '^[0-9a-f]{7,40}$' | head -20 >"$hist.tmp" && mv "$hist.tmp" "$hist"
fi
exit "$code"
