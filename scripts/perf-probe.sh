#!/usr/bin/env bash
# T-1661 part B (owner 24 Oct: "capture slowness automatically"): the live perf probe, started every
# PERF_PROBE_EVERY_MINUTES by the host watchdog (deploy/docker/watchdog.py perf_step) while PERF_CAPTURE_ENABLED=1
# (deploy/ops.conf). Read-only: one headless browser opens every page in turn (post-deploy-smoke.cjs --probe) and writes
# local-data/perf-probe/<UTC stamp>.json + latest.json. Light by design (1 browser, sequential, nice 10, 10 min cap),
# so it runs in session and off-market. By hand:
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/perf-probe.sh
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export PATH=/opt/node/bin:/usr/local/bin:/usr/bin:/bin TMPDIR=/dev/shm
export NODE_PATH=/opt/marketmind/mia/web/node_modules
# the probe keeps the newest PERF_PROBE_KEEP files (deploy/ops.conf; 48 = one day) plus latest.json
KEEP="$(sed -n 's/^PERF_PROBE_KEEP=\([0-9][0-9]*\).*/\1/p' "$REPO/deploy/ops.conf" | head -n 1)"
exec timeout 600 nice -n 10 node "$REPO/scripts/post-deploy-smoke.cjs" --probe --keep "${KEEP:-48}" \
  --out "$REPO/local-data/perf-probe" "$@"
