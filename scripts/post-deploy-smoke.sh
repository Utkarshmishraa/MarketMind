#!/usr/bin/env bash
# T-1133: run the read-only post-deploy Playwright smoke from WSL against the live stack.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/post-deploy-smoke.sh <deployed sha>
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SHA="${1:-}"
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
export NODE_PATH=/opt/marketmind/mia/athena/app/client/node_modules
exec node "$REPO/scripts/post-deploy-smoke.cjs" --base "${SMOKE_BASE:-http://127.0.0.1:3300}" ${SHA:+--sha "$SHA"} \
  --out "$REPO/local-data/deploy-smoke/${SHA:-latest}"
