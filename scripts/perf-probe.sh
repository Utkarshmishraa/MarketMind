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
# T-1665: one heavy-run slot like every other browser run; a memory hold skips this probe (the next one comes in
# PERF_PROBE_EVERY_MINUTES) instead of queueing behind it. exec keeps this pid, so the slot is held until node exits.
. "$REPO/scripts/heavy-run.sh"
if heavy_run_held; then echo "[perf-probe] skipped: memory hold is on ($(head -c 200 "$HEAVY_DIR/hold" 2>/dev/null))"; exit 0; fi
# owner, 11 Nov 2026: the shared heavy-work lock skips this probe too (never queues behind a backtest)
if why="$(heavy_work_why)"; then echo "[perf-probe] skipped: $why"; exit 0; fi
# Owner, 16 Nov 2026 (that evening the probe waited off-market: "all 2 heavy-run slots are busy"): off-market the probe
# is its own light class (one browser, read-only) and takes no heavy-run slot, so it neither waits for test runs nor
# holds one back. In session (the one freeze rule) it takes a slot as before.
if heavy_in_session; then heavy_run_acquire 1 "perf probe"
else echo "[perf-probe] off-market: runs beside the heavy test runs (light, read-only; no heavy-run slot)"; fi
# T-2290: Playwright from the install that matches core/web/package-lock.json (scripts/nm-cache.sh nm_for, the gate's
# cached `npm ci`; inside the slot, so a first install after a lock change is the one heavy run), never a shared folder
. "$REPO/scripts/nm-cache.sh"
NODE_PATH="$(nm_for "$REPO/core/web")"; export NODE_PATH
[ -n "$NODE_PATH" ] || { echo "[perf-probe] FAIL: no node_modules matching core/web/package-lock.json (nm_for)"; exit 1; }
# the probe keeps the newest PERF_PROBE_KEEP files (deploy/ops.conf; 48 = one day) plus latest.json
KEEP="$(sed -n 's/^PERF_PROBE_KEEP=\([0-9][0-9]*\).*/\1/p' "$REPO/deploy/ops.conf" | head -n 1)"
exec timeout 600 nice -n 10 node "$REPO/scripts/post-deploy-smoke.cjs" --probe --keep "${KEEP:-48}" \
  --out "$REPO/local-data/perf-probe" "$@"
