#!/bin/bash
# The one way to run the full release gate on this checkout's HEAD (docs/COMMANDS.md). Run from PowerShell:
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/run-gate.sh
# It sets the environment the gate needs (Node, TMPDIR in RAM), writes the full log to /dev/shm/gate-<sha>.log, prints
# the failures and the verdict, and copies the evidence to local-data/gate-logs/<sha> (the full suite: nightly-<sha>;
# WSL restarts clear /tmp).
# Do not edit scripts/release-gate.sh while a gate runs: bash reads it lazily and dies mid-run.
#   bash scripts/run-gate.sh --cleanup   removes leftover gate work dirs and logs, never those of a gate still running
# T-1561: one gate at a time (a lock), and this run copies and frees only its own work dir (release-gate.sh writes its
# path to GATE_ROOT_FILE). The old `ls -td /tmp/release-gate.* | head -1` + `rm -rf` freed "the newest" dir, which was
# another gate's while two ran, and the COMMANDS.md cleanup `rm -rf /tmp/release-gate.*` hit live gates too.
set -u
# owner 29 Oct 2026 (heat: 98 % memory, 85 C): every gate process runs at nice 10 or lower priority (children inherit)
if [ "$(nice 2>/dev/null || echo 10)" -lt 10 ] && [ -z "${MM_GATE_NICED:-}" ]; then
  export MM_GATE_NICED=1; exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"
fi
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 9
GATE_RUNS="${GATE_RUNS:-/var/tmp/marketmind-gate-runs}"; export GATE_RUNS
SHM="${GATE_SHM:-/dev/shm}"

in_use() {   # path -> 0 when a running process has its cwd, an open file or a command-line argument under path
  local p f
  for p in /proc/[0-9]*; do
    [ "${p#/proc/}" = "$$" ] && continue
    case "$(readlink "$p/cwd" 2>/dev/null)" in "$1"|"$1"/*) return 0 ;; esac
    tr '\0' '\n' <"$p/cmdline" 2>/dev/null | grep -qF -- "$1" && return 0
    for f in "$p"/fd/*; do case "$(readlink "$f" 2>/dev/null)" in "$1"|"$1"/*) return 0 ;; esac; done
  done
  return 1
}
gate_alive() {   # work dir -> 0 when the release-gate.sh that made it still runs
  local pid; pid="$(cat "$1/gate.pid" 2>/dev/null)" || return 1
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q 'release-gate'
}
# T-2635: the evidence folders kept: the newest GATE_LOGS_KEEP (5) change-impact runs and, apart from them, the newest
# GATE_LOGS_KEEP_FULL (3) full-suite runs (the nightly report; its log says "mode: full suite"), so a night's run no
# longer pushes a release's gate evidence out, nor do five releases a nightly log.
keep_gate_logs() {   # dir
  local d full=0 impact=0
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    if grep -qs '^mode: full suite' "$d"gate-*.log; then
      full=$((full + 1)); [ "$full" -le "${GATE_LOGS_KEEP_FULL:-3}" ] && continue
    else
      impact=$((impact + 1)); [ "$impact" -le "${GATE_LOGS_KEEP:-5}" ] && continue
    fi
    rm -rf "$d"
  done < <(ls -dt "$1"/*/ 2>/dev/null)
}
if [ "${1:-}" = "--cleanup" ]; then
  kept=0; removed=0
  for d in "$GATE_RUNS"/run.* "${GATE_LEGACY_TMP:-/tmp}"/release-gate.*; do   # /tmp: dirs left by gates before T-1561
    [ -d "$d" ] || continue
    if gate_alive "$d" || in_use "$d"; then echo "kept (gate running): $d"; kept=$((kept + 1)); continue; fi
    rm -rf "$d" && removed=$((removed + 1))
  done
  for f in "$SHM"/gate-*.log; do
    [ -f "$f" ] || continue
    if in_use "$f"; then echo "kept (gate running): $f"; kept=$((kept + 1)); continue; fi
    rm -f "$f" && removed=$((removed + 1))
  done
  echo "gate cleanup: removed $removed, kept $kept in use"
  exit 0
fi

# T-2123 (owner 28-29 Oct 2026: only mandatory tests, releases in minutes): --impact [--base <sha>] runs THE release
# gate, the change-impact gate (scripts/impact-gate.sh: guards + syntax + the tests the change reaches; scripts/mm.ps1
# gate runs this). Without it this is the FULL suite (scripts/release-gate.sh, Playwright included): the nightly
# off-market report (scripts/mm.ps1 nightly), never a release blocker. Same lock, log and evidence for both.
MODE=full; IMPACT_BASE=""
if [ "${1:-}" = --impact ]; then
  MODE=impact; shift
  if [ "${1:-}" = --base ]; then IMPACT_BASE="${2:-}"; shift 2; fi
fi
# T-1494 / T-1521: release-gate.sh refuses the change freeze itself; asked here first as well, so a refused run takes no
# lock and writes no gate log (a refusal must never rotate a passed gate's evidence out of local-data/gate-logs). The
# change-impact gate is allowed in the freeze: it runs at low priority with few processes (impact-gate.sh).
[ "$MODE" = impact ] || python3 "$REPO/scripts/market_hours_guard.py" "release gate" || exit 2
export PATH=/opt/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR=/dev/shm GATE_KEEP=1
mkdir -p "$GATE_RUNS" || exit 2
exec 9>"$GATE_RUNS/run-gate.lock"
flock -n 9 || { echo "another release gate is running (lock $GATE_RUNS/run-gate.lock): one gate at a time"; exit 3; }
# T-1665: the gate takes both heavy-run slots (it waits, with the reason printed, for other test runs to finish)
source "$REPO/scripts/heavy-run.sh"
# owner, 11 Nov 2026: and the shared heavy-work lock (no gate beside a backtest in the jobs container or on a VM short of
# memory): after HEAVY_WORK_WAIT_MINUTES it refuses with one line and the run stops here (no gate log, no verdict)
if [ "$MODE" = impact ]; then heavy_run_acquire 1 "change-impact gate"; else heavy_run_acquire 2 "release gate"; fi
[ "$?" = 75 ] && { echo "gate not started: the shared heavy-work lock refused it (see the REFUSED line); run it again later"; exit 75; }
# 23 Oct: the commit argument was ignored (always HEAD of this checkout); now passed through to release-gate.sh
ref="${1:-HEAD}"
sha=$(git -c safe.directory='*' rev-parse --short=8 "$ref") || exit 2
log="$SHM/gate-$sha.log"
rootfile="$(mktemp "$GATE_RUNS/root.XXXXXX")"
# owner 24 Oct 2026: when the distro's cgroup has the memory controller, the gate runs in a systemd scope with
# deploy/ops.conf GATE_MEMORY_HIGH / GATE_MEMORY_MAX (the limit counts page cache, so the gate cannot grow the VM to its
# cap); without it, or without systemd, it runs as before. GATE_NO_SCOPE=1 skips the scope.
# owner 29 Oct 2026: the limits are sized from the WSL memory limit (heavy_gate_memory: ops.conf, at most 3.5 / 4.5 GB
# below a 10 GB WSL)
scope=()
if [ "${GATE_NO_SCOPE:-0}" != 1 ] && grep -qw memory "${GATE_CGROUP_CONTROLLERS:-/sys/fs/cgroup/cgroup.controllers}" 2>/dev/null \
   && command -v systemd-run >/dev/null 2>&1 && systemd-run --scope --quiet true >/dev/null 2>&1; then
  read -r _hi _max <<<"$(heavy_gate_memory)" || true
  case "${_hi:-}${_max:-}" in ''|*[!0-9]*) echo "cannot size the gate scope (deploy/ops.conf GATE_MEMORY_HIGH/MAX)"; exit 2 ;; esac
  scope=(systemd-run --scope --quiet -p "MemoryHigh=${_hi}M" -p "MemoryMax=${_max}M")
fi
{ [ "${#scope[@]}" -gt 0 ] && echo "memory limit: ${scope[*]:3}" || echo "memory limit: none (no cgroup memory controller or systemd)"; } >"$log"
# T-2387 (30 Oct 07:35: the owner stopped a morning nightly run with `pkill run-gate.sh`; its Playwright runner kept
# running into the 08:00 morning start): stopping this script stops every process it started. The suite runs in the
# background and this shell waits for it, so a TERM / INT / HUP is handled at once (bash runs no trap while a
# foreground child runs), and the handler stops the whole tree of descendants from one process snapshot (a runner that
# made its own process group is still a descendant).
gate_tree() {   # every descendant pid of $1
  ps -e -o pid= -o ppid= | awk -v root="$1" '{ up[$1] = $2 } END { for (p in up) { q = p
    while ((q in up) && q != 1 && q != 0) { q = up[q]; if (q == root) { print p; break } } } }'
}
stop_gate() {
  trap - TERM INT HUP
  local pids; pids="$(gate_tree $$)"
  [ -z "$pids" ] || kill -TERM $pids 2>/dev/null
  echo "STOPPED: run-gate.sh was stopped; its whole process tree was stopped with it" >>"$log"
  exit 143
}
trap stop_gate TERM INT HUP
if [ "$MODE" = impact ]; then
  echo "mode: change-impact gate (scripts/impact-gate.sh)" >>"$log"
  export MM_IMPACT_DETAIL_DIR="$REPO/local-data/gate-logs/$sha/details"
  "${scope[@]}" bash scripts/impact-gate.sh "$ref" ${IMPACT_BASE:+--base "$IMPACT_BASE"} >>"$log" 2>&1 9>&- &
else
  echo "mode: full suite (scripts/release-gate.sh)" >>"$log"
  GATE_ROOT_FILE="$rootfile" "${scope[@]}" bash scripts/release-gate.sh "$ref" >>"$log" 2>&1 9>&- &
fi
wait $!
rc=$?
trap - TERM INT HUP
echo "EXIT=$rc" >>"$log"
# deploy evidence is matched by git tree too (a merge or rebase of the same content keeps its gate evidence)
echo "TREE=$(git -c safe.directory='*' rev-parse "$ref^{tree}")" >>"$log"
grep -E '^\[(FAIL|RETRY)|^FAILED|RELEASE GATE|Jobs reported|Total wall time|EXIT=' "$log" | tail -30
# T-3322 (12 Nov 05:36: the nightly full suite wrote its FAILED log into gate-logs/<sha8>, over the passed change-impact
# gate of the same SHA, and the deploy of that SHA was then refused): the full suite keeps its evidence in its own folder
# gate-logs/nightly-<sha8>; gate-logs/<sha8> is the change-impact gate's alone (the folder the deploy reads first).
if [ "$MODE" = impact ]; then out="$REPO/local-data/gate-logs/$sha"; else out="$REPO/local-data/gate-logs/nightly-$sha"; fi
work="$(cat "$rootfile" 2>/dev/null)"; rm -f "$rootfile"
case "$work" in "$GATE_RUNS"/run.*) ;; *) work="" ;; esac           # only this run's own work dir
mkdir -p "$out" && cp "$log" "$out/" && { [ -z "$work" ] || cp -r "$work/logs/." "$out/" 2>/dev/null; }
[ -z "$work" ] || rm -rf "$work"                                   # evidence copied; free the work dir
keep_gate_logs "$REPO/local-data/gate-logs"
echo "logs kept in $out"
# owner 24 Oct 2026 (a gate left the VM at 76 % memory, 7.3 GB of it page cache): hand the caches back with the one
# reclaim step. Run through scripts/wsl-run.sh (mm gate, the pre-push hook) that step already runs after the script.
[ "${MM_WSL_RUN:-0}" = 1 ] || [ "${MM_KEEP_CACHE:-0}" = 1 ] || sh "$REPO/deploy/docker/wsl-cache-drop.sh" --always || true
exit "$rc"
