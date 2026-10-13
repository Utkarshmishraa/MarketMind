set -euo pipefail
cd /mnt/c/DONOTDELETE/MarketMind/.worktrees/codex-T-678-r2-1/mia/athena/app/client
export AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 PLAYWRIGHT_BASE_URL=http://127.0.0.1:33118
./node_modules/.bin/next start -p 33118 -H 127.0.0.1 >/tmp/mm-t678-next.log 2>&1 &
server=$!
cleanup(){ kill "$server" 2>/dev/null || true; wait "$server" 2>/dev/null || true; }
trap cleanup EXIT
ready=0
for i in $(seq 1 80); do
  if curl -fsS "$PLAYWRIGHT_BASE_URL/portfolio" >/dev/null 2>&1; then ready=1; break; fi
  sleep .25
done
test "$ready" = 1
CI=1 ./node_modules/.bin/playwright test tests/e2e/t678-shell-page-names.spec.ts --grep 'page title and visible tab use the same name: /portfolio|active portfolio tab' --repeat-each=10 --workers=4 --reporter=list