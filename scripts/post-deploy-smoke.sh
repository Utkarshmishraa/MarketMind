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
exec node "$REPO/scripts/post-deploy-smoke.cjs" --base "$BASE" ${SHA:+--sha "$SHA"} --stamp "${3:-$SHA}" ${4:+--pages "$4"} \
  --out "$REPO/local-data/deploy-smoke/${SHA:-latest}"
