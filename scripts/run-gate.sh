#!/bin/bash
# The one way to run the full release gate on this checkout's HEAD (docs/COMMANDS.md). Run from PowerShell:
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/run-gate.sh
# It sets the environment the gate needs (Node, TMPDIR in RAM), writes the full log to /dev/shm/gate-<sha>.log, prints
# the failures and the verdict, and copies the evidence to local-data/gate-logs/<sha> (WSL restarts clear /tmp).
# Do not edit scripts/release-gate.sh while a gate runs: bash reads it lazily and dies mid-run.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 9
# T-1494: the change freeze is refused here too, not only by `mm gate` (GATE_IN_SESSION=1 + a reason overrides, logged)
python3 "$REPO/scripts/market_hours_guard.py" "release gate" || exit 2
export PATH=/opt/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR=/dev/shm GATE_KEEP=1
# 23 Oct: the commit argument was ignored (always HEAD of this checkout); now passed through to release-gate.sh
ref="${1:-HEAD}"
sha=$(git -c safe.directory='*' rev-parse --short=8 "$ref") || exit 2
log=/dev/shm/gate-$sha.log
bash scripts/release-gate.sh "$ref" >"$log" 2>&1
rc=$?
echo "EXIT=$rc" >>"$log"
grep -E '^\[(FAIL|RETRY)|^FAILED|RELEASE GATE|Total wall time|EXIT=' "$log" | tail -30
out="$REPO/local-data/gate-logs/$sha"
work=$(ls -td /tmp/release-gate.* 2>/dev/null | head -1)
mkdir -p "$out" && cp "$log" "$out/" && { [ -z "$work" ] || cp -r "$work/logs/." "$out/" 2>/dev/null; }
[ -z "$work" ] || rm -rf "$work"                                   # evidence copied; free /tmp
ls -dt "$REPO"/local-data/gate-logs/*/ 2>/dev/null | tail -n +6 | xargs -r rm -rf   # keep the last 5 runs
echo "logs kept in $out"
exit "$rc"
