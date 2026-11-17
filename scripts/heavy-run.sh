#!/usr/bin/env bash
# T-1665 (owner 24 Oct 2026: "again memory is throttling ... we should cleanup this automatically"). Development
# tooling: one machine-wide limit on heavy test runs (Playwright, precheck, the release gate) inside WSL.
# Measured 24 Oct: Windows 25.9 / 31.4 GB used, WSL 12.1 GB of its 14 GB cap, one agent's Playwright run alone held
# ~12 headless Chromium + a next-server.
#
# Library (source it):
#   heavy_run_acquire <slots> <label>   wait (printing why) for <slots> of the HEAVY_RUN_SLOTS machine-wide slots and
#                                       for no memory hold; the slots are held until the calling script exits. Never fails,
#                                       except for the shared heavy-work lock below: it returns 75 with one REFUSED line
#                                       after HEAVY_WORK_WAIT_MINUTES (MM_HEAVY_NO_WAIT=1: at once), and the caller stops
#   heavy_work_why                      owner, 11 Nov 2026 ("make the heavy processes lighter ... so they do not break our
#                                       system at run time"): the shared heavy-work lock. 0 and one reason while the jobs
#                                       container runs a backtest (the host watchdog's HEAVY_WORK_FILE, fresh within
#                                       HOLD_MAX_MIN), Windows has less than WINDOWS_FREE_FLOOR_MB free (T-3202, the
#                                       same file) or the WSL VM has less than VM_FREE_HOLD_MB free; else 1
#   heavy_run_slots [-v]                owner, 16 Nov 2026 ("every work can happen in parallel without blocking
#                                       anything"): how many heavy-run slots the machine takes NOW. In session (the one
#                                       freeze rule, scripts/market_hours_guard.py --held; an unknown answer counts as in
#                                       session): HEAVY_RUN_SLOTS. Off-market: min(HEAVY_RUN_SLOTS_MAX, slots in use + VM
#                                       free MB / HEAVY_RUN_SLOT_MB, CPUs / 4), at least 1; HEAVY_RUN_SLOTS again while a
#                                       backtest runs in the jobs container. -v: the one plain line saying why
#   heavy_in_session                    0 inside the session's change freeze (or when it cannot be told), else 1
#   heavy_run_held                      0 while the guard is on and a memory hold is active (never waits): a periodic
#                                       run that must not queue (the perf probe) skips instead
#   heavy_pw_workers [default]          Playwright workers sized from free memory: one per PW_GB_PER_WORKER GB of
#                                       MemAvailable, at least 1, at most the default (PW_WORKERS or 4)
#   heavy_gate_jobs <cpu cap>           release gate slots from free memory (GATE_MB_PER_SLOT after GATE_MEM_RESERVE_MB)
#   heavy_mem_low                       0 while free memory is below GATE_MIN_FREE_MB (the gate starts no new job then)
#   heavy_cpu_cap <jobs>                min(jobs, available CPUs / 2), at least 1 (owner 29 Oct 2026, heat)
#   heavy_freeze_jobs                   processes of a gate inside the change freeze: CPUs / 4, at least 2 (T-2384)
#   heavy_gate_memory                   "<MemoryHigh MB> <MemoryMax MB>" of the gate's systemd scope, sized from the WSL
#                                       memory limit (MemTotal): GATE_MEMORY_HIGH / _MAX, at most 3.5 / 4.5 GB below 10 GB
#   heavy_playwright_off                owner, 11 Nov 2026: 0 and ONE line on stdout while today (IST) is on or before
#                                       deploy/ops.conf PLAYWRIGHT_OFF_UNTIL: every Playwright run is off (the gate's
#                                       browser set and its next build, the full suite's client e2e, the targeted runner,
#                                       the on-demand smoke); 1 otherwise (empty or malformed date: Playwright runs)
#   heavy_release_fast                  owner, 12 Nov 2026 ("can these times also be optimised until 2 Dec?"): 0 and ONE
#                                       line while today (IST) is on or before deploy/ops.conf RELEASE_FAST_UNTIL: a
#                                       release reuses work already done on the same content (a guard pass of the same
#                                       tree, also from `mm guards`); 1 otherwise (empty or malformed date: no reuse)
#   heavy_guards_key <tree> <record>    the guard stamp key of the gates: the tree alone while RELEASE_FAST_UNTIL holds,
#                                       else the tree and the branch record's digest (T-2312)
#   heavy_tmp_space <dir> <who>         T-2628: 0 when the temp dir has HEAVY_TMP_MIN_FREE_MB free, else one plain line
#                                       (dir, free MB, the floor) and 1; heavy_tmp_report <dir>: its entries, size, age
# CLI (the host watchdog runs it through scripts/wsl-run.sh, which drops the page cache after the run):
#   bash scripts/heavy-run.sh hold "<reason>"   new heavy runs wait (expires HOLD_MAX_MIN after the last refresh)
#   bash scripts/heavy-run.sh release           lift the hold
#   bash scripts/heavy-run.sh status            slots in use and the hold
#   bash scripts/heavy-run.sh tmp-report [dir]  T-2628: what fills a temp dir (default /dev/shm), read-only
# Values: deploy/ops.conf (DEV_MEMORY_GUARD = the one on/off switch, HEAVY_RUN_SLOTS(_MAX), HEAVY_RUN_SLOT_MB,
# PW_GB_PER_WORKER, GATE_*); registered in
# core/config/settings_registry.yaml. Retirement: docs/OPERATIONS.md "Dev memory guard".
# How a slot is held: a small background holder takes flock on <dir>/slot.<n> and lives while the caller's shell does,
# so no test process inherits the lock and a crashed caller frees its slot within 2 s. A run that already holds slots
# exports MM_HEAVY_SLOT_HELD, so nested callers (gate -> client-e2e.sh) never wait for themselves.
HEAVY_DIR="${MM_HEAVY_LOCK_DIR:-/var/lock/marketmind-heavy}"
HEAVY__CONF="${MM_OPS_CONF:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/deploy/ops.conf}"
HEAVY_POLL_S="${MM_HEAVY_POLL_S:-5}"

heavy__conf() {   # key default -> the ops.conf value (quotes stripped) or the default
  local v
  v="$(sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}[[:space:]]*\$/\1/p" "$HEAVY__CONF" 2>/dev/null | tail -1)"
  echo "${v:-$2}"
}
heavy_run_enabled() { [ "${MM_DEV_MEMORY_GUARD:-$(heavy__conf DEV_MEMORY_GUARD 1)}" = 1 ]; }
heavy__until() {   # KEY -> 0 while today (IST) is on or before that deploy/ops.conf date (inclusive); 1 otherwise
  # The date is the whole switch: the day after it every caller is back to normal with no code change. MM_NOW fixes the
  # clock only under tests (MM_TEST_CLOCK=1), as scripts/market_hours_guard.py. The IST day is UTC + 5:30 (India keeps
  # no daylight saving), so no time-zone database is needed. Empty or malformed date = off.
  local until today now
  until="$(heavy__conf "$1" "")"
  [[ "$until" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || return 1
  if [ "${MM_TEST_CLOCK:-}" = 1 ] && [ -n "${MM_NOW:-}" ]; then now="$(date -d "$MM_NOW" +%s)" || return 1
  else now="$(date +%s)"; fi
  today="$(date -u -d "@$(( now + 19800 ))" +%F)" || return 1
  [[ "$today" > "$until" ]] && return 1
  return 0
}
heavy_playwright_off() {   # -> 0 + the one line while PLAYWRIGHT_OFF_UNTIL (an IST date, inclusive) has not passed
  # Owner, 11 Nov 2026 ("identify the areas which are slowing our development ... Playwright tests ... switch them off
  # for 3 weeks").
  heavy__until PLAYWRIGHT_OFF_UNTIL || return 1
  echo "[OFF] Playwright browser set: off until $(heavy__conf PLAYWRIGHT_OFF_UNTIL "") inclusive by the owner's decision ($(heavy__conf PLAYWRIGHT_OFF_WHY "the owner's decision")); the specs stay and run again from the next day (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL)"
  return 0
}
heavy_release_fast() {   # -> 0 + the one line while RELEASE_FAST_UNTIL (an IST date, inclusive) has not passed
  # Owner, 12 Nov 2026 ("one gate, deploy the app, then deploy the collector ... can these times also be optimised until
  # 2 Dec?"). Only reuse of a result of the SAME content (never a skipped check of new content); the safety, integrity
  # and collector tests always run.
  heavy__until RELEASE_FAST_UNTIL || return 1
  echo "[FAST] release reuse on until $(heavy__conf RELEASE_FAST_UNTIL "") inclusive ($(heavy__conf RELEASE_FAST_WHY "the owner's decision")): a guard pass of the same tree is not run again (deploy/ops.conf RELEASE_FAST_UNTIL)"
  return 0
}

heavy_test_timeout() {   # -> seconds one pytest test may run in the gate and the precheck (T-4049; 0 = no limit)
  # deploy/ops.conf GATE_TEST_TIMEOUT_S once its settings-registry row exists; 300 s = 5x the slowest test the gate has
  # recorded (ai test_t3099_news_grouping, 58.5 s; ~/.cache/marketmind-gate/durations-impact-*.json, 17 Nov 2026)
  local v; v="$(heavy__conf GATE_TEST_TIMEOUT_S 300)"
  [[ "$v" =~ ^[0-9]+$ ]] && echo "$v" || echo 300
}

heavy_guards_key() {   # <tree id> <branch record file> -> the guard stamp key (scripts/guards.sh GUARDS_TREE_KEY)
  # T-2312: the tree and a digest of the branch record. The record names the commit, so a merge commit or the main merge
  # of a gated tree never matched. While RELEASE_FAST_UNTIL holds (owner, 12 Nov 2026) the key is the tree alone:
  # guards.sh checks the record itself on every run before it reads a stamp.
  if heavy__until RELEASE_FAST_UNTIL; then echo "$1"; return 0; fi
  echo "$1-$( { [ -s "${2:-}" ] && sha256sum "$2" || echo none; } | cut -c1-16)"
}

heavy__hold_active() {   # 0 while a hold file exists and was refreshed within HOLD_MAX_MIN
  local f="$HEAVY_DIR/hold" max
  [ -f "$f" ] || return 1
  max="$(heavy__conf HOLD_MAX_MIN 15)"
  [ -n "$(find "$f" -mmin -"$max" 2>/dev/null)" ]
}

heavy_run_held() { heavy_run_enabled && heavy__hold_active; }

HEAVY__REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
heavy_in_session() {   # -> 0 inside today's change freeze on a session day (or when that cannot be told), else 1
  # The one session rule (scripts/market_hours_guard.py over core/shared/session.py; MM_NOW counts only with
  # MM_TEST_CLOCK=1), never an own clock rule. A missing reader or any answer other than "not held" fails closed.
  local g="$HEAVY__REPO/scripts/market_hours_guard.py" rc
  [ -f "$g" ] || return 0
  python3 "$g" --held >/dev/null 2>&1; rc=$?
  [ "$rc" = 1 ] && return 1
  return 0
}

heavy__backtest_running() {   # -> 0 while the watchdog's heavy-work file says a backtest runs (fresh within HOLD_MAX_MIN)
  local f at
  f="${MM_HEAVY_WORK_FILE:-$(heavy__conf HEAVY_WORK_FILE "")}"
  [ -n "$f" ] && [ -f "$f" ] && grep -q '"backtest": *true' "$f" 2>/dev/null || return 1
  at="$(sed -n 's/.*"at_epoch": *\([0-9][0-9]*\).*/\1/p' "$f" | head -1)"
  [ -n "$at" ] && [ $(( $(date +%s) - at )) -le $(( 60 * $(heavy__conf HOLD_MAX_MIN 15) )) ]
}

heavy__slots_calc() {   # sets HEAVY__SLOTS and HEAVY__SLOTS_WHY; HEAVY__SESSION (1/0) is asked once per caller
  # Memory counts the slots in use plus what fits in the free memory: a running test already took its share out of
  # MemAvailable, so free / HEAVY_RUN_SLOT_MB alone would count it twice and shrink the count under its own runs.
  local fixed cap per cpus free used by_mem by_cpu n
  fixed="$(heavy__conf HEAVY_RUN_SLOTS 2)"
  [ -n "${HEAVY__SESSION:-}" ] || { if heavy_in_session; then HEAVY__SESSION=1; else HEAVY__SESSION=0; fi; }
  if [ "$HEAVY__SESSION" = 1 ]; then
    HEAVY__SLOTS="$fixed"; HEAVY__SLOTS_WHY="in session (or the session cannot be told): the fixed HEAVY_RUN_SLOTS"; return 0
  fi
  if heavy__backtest_running; then
    HEAVY__SLOTS="$fixed"; HEAVY__SLOTS_WHY="off-market, but a backtest runs in the jobs container: the fixed HEAVY_RUN_SLOTS"
    return 0
  fi
  cap="$(heavy__conf HEAVY_RUN_SLOTS_MAX 6)"; per="$(heavy__conf HEAVY_RUN_SLOT_MB 2500)"
  [ "${per:-0}" -gt 0 ] 2>/dev/null || per=2500
  cpus="${MM_NPROC:-$(nproc 2>/dev/null || echo 2)}"; free="$(heavy__avail_mb)"
  used="$(ls "$HEAVY_DIR"/slot.*.owner 2>/dev/null | wc -l)"
  by_cpu=$(( cpus / 4 ))
  if [ -n "$free" ]; then by_mem=$(( used + free / per )); else by_mem="$fixed"; free="unknown"; fi
  n="$cap"; [ "$by_mem" -lt "$n" ] && n="$by_mem"; [ "$by_cpu" -lt "$n" ] && n="$by_cpu"; [ "$n" -lt 1 ] && n=1
  HEAVY__SLOTS="$n"
  HEAVY__SLOTS_WHY="off-market: the smallest of HEAVY_RUN_SLOTS_MAX $cap, memory $by_mem ($used in use + $free MB free / $per MB each) and CPUs $by_cpu ($cpus / 4), at least 1"
}

heavy_run_slots() {   # [-v] -> the number of slots now (-v: the one plain line instead)
  heavy__slots_calc
  if [ "${1:-}" = -v ]; then echo "heavy-run slots: $HEAVY__SLOTS ($HEAVY__SLOTS_WHY)"; else echo "$HEAVY__SLOTS"; fi
}

heavy__busy() {   # the labels of the slots in use, for the waiting line
  local o out=""
  for o in "$HEAVY_DIR"/slot.*.owner; do
    [ -f "$o" ] && out="$out${out:+; }$(cut -d' ' -f3- "$o" 2>/dev/null) (pid $(cut -d' ' -f1 "$o" 2>/dev/null))"
  done
  echo "${out:-unknown}"
}

heavy__alive() {   # pid -> 0 while it runs (an exited caller its parent has not reaped yet is a zombie: gone)
  local st
  st="$(cat "/proc/$1/stat" 2>/dev/null)" || return 1
  st="${st##*) }"
  [ "${st:0:1}" != Z ]
}

heavy__try() {   # slot index -> 0 when this run now holds it
  local f="$HEAVY_DIR/slot.$1" ready="$HEAVY_DIR/.ready.$$.$1" owner=$$ hp _
  rm -f "$ready"
  (
    exec 9>>"$f"
    flock -n 9 || exit 1
    printf '%s %s %s\n' "$owner" "$(date +%s)" "$HEAVY__LABEL" >"$f.owner"
    : >"$ready"
    while heavy__alive "$owner"; do sleep 2; done
    rm -f "$f.owner"
  ) </dev/null >/dev/null 2>&1 &
  hp=$!
  for _ in $(seq 1 100); do
    if [ -f "$ready" ]; then rm -f "$ready"; HEAVY__HOLDERS="${HEAVY__HOLDERS:-} $hp"; return 0; fi
    kill -0 "$hp" 2>/dev/null || return 1
    sleep 0.05
  done
  kill "$hp" 2>/dev/null; rm -f "$ready"; return 1
}

heavy__say() {   # print a waiting line at most once a minute
  local now; now=$(date +%s)
  if [ $((now - ${HEAVY__SAID:-0})) -ge 60 ]; then echo "[heavy-run] $HEAVY__LABEL waits: $1" >&2; HEAVY__SAID=$now; fi
}

heavy_work_why() {   # -> 0 + one reason while a test run must not start (see the header), else 1
  local f at now max why floor free bt_floor win
  f="${MM_HEAVY_WORK_FILE:-$(heavy__conf HEAVY_WORK_FILE "")}"
  # T-3202 (owner 7 Nov 2026: "keep 6 GB free"): the watchdog's Windows free memory (fresh within HOLD_MAX_MIN)
  if [ -n "$f" ] && [ -f "$f" ]; then
    at="$(sed -n 's/.*"at_epoch": *\([0-9][0-9]*\).*/\1/p' "$f" | head -1)"; now="$(date +%s)"
    win="$(sed -n 's/.*"windows_free_mb": *\([0-9][0-9]*\).*/\1/p' "$f" | head -1)"
    floor="$(heavy__conf WINDOWS_FREE_FLOOR_MB 0)"
    if [ -n "$at" ] && [ -n "$win" ] && [ $(( now - at )) -le $(( 60 * $(heavy__conf HOLD_MAX_MIN 15) )) ] \
       && [ "${floor:-0}" -gt 0 ] 2>/dev/null && [ "$win" -lt "$floor" ]; then
      echo "Windows has ${win} MB free, below WINDOWS_FREE_FLOOR_MB ${floor} MB (deploy/ops.conf)"; return 0
    fi
  fi
  if [ -n "$f" ] && [ -f "$f" ] && grep -q '"backtest": *true' "$f" 2>/dev/null; then
    at="$(sed -n 's/.*"at_epoch": *\([0-9][0-9]*\).*/\1/p' "$f" | head -1)"; now="$(date +%s)"
    max=$(( 60 * $(heavy__conf HOLD_MAX_MIN 15) ))
    if [ -n "$at" ] && [ $(( now - at )) -le "$max" ]; then
      # owner 12 Nov: a backtest alone no longer holds test runs; it holds them only while the VM is also short of
      # memory (below VM_FREE_HOLD_WITH_BACKTEST_MB): the jobs container is capped (4608m, 2 workers) so both fit
      bt_floor="$(heavy__conf VM_FREE_HOLD_WITH_BACKTEST_MB 0)"; free="$(heavy__avail_mb)"
      if [ "${bt_floor:-0}" -gt 0 ] 2>/dev/null && [ -n "$free" ] && [ "$free" -lt "$bt_floor" ]; then
        why="$(sed -n 's/.*"why": *"\([^"]*\)".*/\1/p' "$f" | head -1)"
        echo "a backtest is running (${why:-backtest}) and the WSL VM has ${free} MB free, below VM_FREE_HOLD_WITH_BACKTEST_MB ${bt_floor} MB; test runs wait"; return 0
      fi
    fi
  fi
  floor="$(heavy__conf VM_FREE_HOLD_MB 0)"; free="$(heavy__avail_mb)"
  if [ "${floor:-0}" -gt 0 ] 2>/dev/null && [ -n "$free" ] && [ "$free" -lt "$floor" ]; then
    echo "the WSL VM has ${free} MB free, below VM_FREE_HOLD_MB ${floor} MB (deploy/ops.conf)"; return 0
  fi
  return 1
}

heavy_run_acquire() {
  local want="${1:-1}" max i why limit t0
  HEAVY__LABEL="${2:-heavy run}"; HEAVY__SAID=0
  heavy_run_enabled || return 0
  [ -n "${MM_HEAVY_SLOT_HELD:-}" ] && return 0
  # owner, 11 Nov 2026: the shared heavy-work lock: no test run beside a backtest or on a VM short of memory; it waits up
  # to HEAVY_WORK_WAIT_MINUTES (MM_HEAVY_NO_WAIT=1: not at all), then refuses with one line (75), so nothing waits all night
  limit=$(( 60 * $(heavy__conf HEAVY_WORK_WAIT_MINUTES 30) )); [ "${MM_HEAVY_NO_WAIT:-0}" = 1 ] && limit=0
  t0="$(date +%s)"
  while why="$(heavy_work_why)"; do
    if [ $(( $(date +%s) - t0 )) -ge "$limit" ]; then
      echo "[heavy-run] REFUSED $HEAVY__LABEL: $why (waited $(( ($(date +%s) - t0) / 60 )) min, HEAVY_WORK_WAIT_MINUTES)" >&2
      return 75
    fi
    heavy__say "$why"
    sleep "$HEAVY_POLL_S"
  done
  mkdir -p "$HEAVY_DIR" 2>/dev/null || { echo "[heavy-run] no lock folder $HEAVY_DIR: running without the limit" >&2; return 0; }
  # owner, 16 Nov 2026: the slot count follows what the machine takes now (heavy_run_slots), asked again while waiting
  unset HEAVY__SESSION; heavy__slots_calc; max="$HEAVY__SLOTS"
  echo "[heavy-run] $HEAVY__LABEL: $max slot(s) now, $HEAVY__SLOTS_WHY" >&2
  [ "$want" -gt "$max" ] && want="$max"
  while heavy__hold_active; do
    heavy__say "memory is low ($(head -c 200 "$HEAVY_DIR/hold" 2>/dev/null)); new heavy runs wait until it recovers"
    sleep "$HEAVY_POLL_S"
  done
  # slots in index order for a multi-slot run (two such runs can never each hold half), any free slot for one
  i=0
  while [ "$i" -lt "$want" ]; do
    if [ "$want" -gt 1 ]; then
      heavy__try "$i" && { i=$((i + 1)); continue; }
    else
      local s
      for s in $(seq 0 $((max - 1))); do heavy__try "$s" && { i=1; break; }; done
      [ "$i" = 1 ] && break
    fi
    heavy__say "all $max heavy-run slots are busy ($(heavy__busy)); waiting for one to finish"
    sleep "$HEAVY_POLL_S"
    heavy__slots_calc; max="$HEAVY__SLOTS"
  done
  export MM_HEAVY_SLOT_HELD=1
  [ "${HEAVY__SAID:-0}" = 0 ] || echo "[heavy-run] $HEAVY__LABEL starts ($want slot(s))" >&2
  return 0
}

heavy_pw_workers() {
  local def="${1:-${PW_WORKERS:-4}}" kb n
  heavy_run_enabled || { echo "$def"; return 0; }
  kb="$(awk '/^MemAvailable:/{print $2}' "${MM_MEMINFO:-/proc/meminfo}" 2>/dev/null)"
  [ -n "$kb" ] || { echo "$def"; return 0; }
  n="$(awk -v kb="$kb" -v per="$(heavy__conf PW_GB_PER_WORKER 1.5)" 'BEGIN{printf "%d", kb / 1048576 / per}')"
  [ "$n" -lt 1 ] && n=1
  [ "$n" -gt "$def" ] && n="$def"
  echo "$n"
}

heavy__avail_mb() { awk '/^MemAvailable:/{print int($2 / 1024)}' "${MM_MEMINFO:-/proc/meminfo}" 2>/dev/null; }

heavy_gate_jobs() {   # cpu_cap -> release gate slots: (MemAvailable - GATE_MEM_RESERVE_MB) / GATE_MB_PER_SLOT,
  # at least 3, at most cpu_cap and GATE_MAX_JOBS
  # Owner 24 Oct 2026: a gate sized 16 slots from CPUs (450 MB per slot, no reserve) took the VM to 76 % memory. Applies
  # whatever DEV_MEMORY_GUARD says: the gate always fitted its slots to memory (T-1406), this only makes the fit honest.
  local cap="${1:-4}" mb n max
  max="$(heavy__conf GATE_MAX_JOBS 10)"; [ "$cap" -gt "$max" ] && cap="$max"
  mb="$(heavy__avail_mb)"
  [ -n "$mb" ] || { echo "$cap"; return 0; }
  n=$(( (mb - $(heavy__conf GATE_MEM_RESERVE_MB 2048)) / $(heavy__conf GATE_MB_PER_SLOT 750) ))
  [ "$n" -lt 3 ] && n=3
  [ "$n" -gt "$cap" ] && n="$cap"
  echo "$n"
}

heavy_freeze_jobs() {   # -> processes of a gate inside the session hold (the change freeze window): a quarter of the CPUs this
  # VM really has, at least 2. T-2384 (owner 30 Oct: WSL 12 CPUs, was 16): the old rule "4 on 16+ CPUs, else 2" read a
  # fixed 16, so a 12-CPU VM fell to 2; now 12 -> 3, 16 -> 4, 8 -> 2.
  local n=$(( ${MM_NPROC:-$(nproc 2>/dev/null || echo 2)} / 4 ))
  [ "$n" -lt 2 ] && n=2
  echo "$n"
}

heavy_cpu_cap() {   # jobs -> min(jobs, available CPUs / 2), at least 1. Owner 29 Oct 2026 ("its time for system
  # performance": the machine ran at 98 % memory and 85 C while a gate and a live backtest rebuild shared it)
  local n="${1:-1}" half
  half=$(( ${MM_NPROC:-$(nproc 2>/dev/null || echo 2)} / 2 )); [ "$half" -lt 1 ] && half=1
  case "$n" in ''|*[!0-9]*) n="$half" ;; esac
  [ "$n" -gt "$half" ] && n="$half"; [ "$n" -lt 1 ] && n=1
  echo "$n"
}

heavy__mb() {   # systemd size (1234, 512M, 5G, 1T) -> MB, or nothing and exit 1
  case "$1" in
    *[0-9]T) echo $(( ${1%T} * 1024 * 1024 )) ;; *[0-9]G) echo $(( ${1%G} * 1024 )) ;; *[0-9]M) echo "${1%M}" ;;
    *[0-9]K) echo $(( ${1%K} / 1024 )) ;; *) case "$1" in ''|*[!0-9]*) return 1 ;; *) echo $(( $1 / 1048576 )) ;; esac ;;
  esac
}

# owner 29 Oct 2026: the gate's scope keeps deploy/ops.conf GATE_MEMORY_HIGH / GATE_MEMORY_MAX (5 / 6 GB, fine on the
# 12 GB WSL), but a WSL below 10 GB caps it at 3.5 / 4.5 GB so the live stack keeps its memory
HEAVY_SMALL_WSL_MB=10240 HEAVY_SMALL_HIGH_MB=3584 HEAVY_SMALL_MAX_MB=4608
heavy_gate_memory() {   # -> "<high MB> <max MB>" (exit 1 when ops.conf holds no valid size)
  local hi max total
  hi="$(heavy__mb "$(heavy__conf GATE_MEMORY_HIGH 5G)")" && max="$(heavy__mb "$(heavy__conf GATE_MEMORY_MAX 6G)")" || return 1
  total="$(awk '/^MemTotal:/{print int($2 / 1024)}' "${MM_MEMINFO:-/proc/meminfo}" 2>/dev/null)"
  if [ -n "$total" ] && [ "$total" -lt "$HEAVY_SMALL_WSL_MB" ]; then
    [ "$max" -gt "$HEAVY_SMALL_MAX_MB" ] && max="$HEAVY_SMALL_MAX_MB"
    [ "$hi" -gt "$HEAVY_SMALL_HIGH_MB" ] && hi="$HEAVY_SMALL_HIGH_MB"
  fi
  [ "$hi" -gt "$max" ] && hi="$max"
  echo "$hi $max"
}

heavy_mem_low() {   # 0 when free WSL memory is below GATE_MIN_FREE_MB (0 = never): the gate then starts no new job
  local floor mb
  floor="$(heavy__conf GATE_MIN_FREE_MB 1024)"
  [ "${floor:-0}" -gt 0 ] || return 1
  mb="$(heavy__avail_mb)"
  [ -n "$mb" ] && [ "$mb" -lt "$floor" ]
}

# T-2628 (1 Nov 2026, T-2614: a guard test timed out with no reason while /dev/shm, the RAM every agent's archive copy,
# build and test temp folder shares, was full): the test runners (guards.sh, impact-gate.sh) check the
# free space of their temp dir before they start and stop at once with one plain line naming the dir and its free MB.
# HEAVY_TMP_MIN_FREE_MB: measured 1 Nov on the 5982 MB /dev/shm, one `mm guards` run peaks at 142 MB (99 MB archive + test
# temp); the floor leaves room for that run and one gate beside it. MM_TMP_MIN_FREE_MB overrides it for one run.
HEAVY_TMP_MIN_FREE_MB="${MM_TMP_MIN_FREE_MB:-1024}"
heavy_tmp_free_mb() {   # dir -> free MB of the filesystem holding dir (`df -Pm`; MM_DF_OUTPUT=<file>: that text, tests)
  { if [ -n "${MM_DF_OUTPUT:-}" ]; then cat "$MM_DF_OUTPUT"; else df -Pm "$1"; fi; } 2>/dev/null \
    | awk 'NR == 2 && $4 ~ /^[0-9]+$/ {print $4}'
}
heavy_tmp_space() {   # dir who -> 0 when dir has HEAVY_TMP_MIN_FREE_MB free; else one plain line on stdout and 1 (an
  # unreadable free space fails too: a run that cannot tell must not start into a full RAM disk)
  local free
  free="$(heavy_tmp_free_mb "$1")"
  if [ -z "$free" ]; then
    echo "$2: cannot read the free space of the temp dir $1 (df): not started"; return 1
  fi
  if [ "$free" -lt "$HEAVY_TMP_MIN_FREE_MB" ]; then
    echo "$2: only $free MB free in the temp dir $1, below the $HEAVY_TMP_MIN_FREE_MB MB a test run needs" \
         "(HEAVY_TMP_MIN_FREE_MB, scripts/heavy-run.sh): not started. What is there: bash scripts/heavy-run.sh tmp-report $1"
    return 1
  fi
}
heavy_tmp_report() {   # dir -> its top-level entries, largest first: MB, age in minutes, path. Read-only (lists, never
  # removes: the lead decides what goes)
  local d="${1:-/dev/shm}" now e kb
  now=$(date +%s)
  echo "$d: $(heavy_tmp_free_mb "$d") MB free"
  for e in "$d"/* "$d"/.[!.]*; do
    [ -e "$e" ] || continue
    # whole MB rounded down from KB: du -sm rounds UP to the next MB, so a 3 MB folder read 4 on ext4 (/var/tmp, the
    # nightly's temp) and 3 on tmpfs (T-2651: the nightly's ops suite failed on that)
    kb="$(du -sk "$e" 2>/dev/null | cut -f1)"
    printf '%8s MB %8s min  %s\n' "$(( ${kb:-0} / 1024 ))" "$(( (now - $(stat -c %Y "$e")) / 60 ))" "$e"
  done | sort -rn
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -u
  case "${1:-status}" in
    hold) mkdir -p "$HEAVY_DIR" && printf '%s\n' "${2:-memory low}" >"$HEAVY_DIR/hold" && echo "heavy-run hold set";;
    release) rm -f "$HEAVY_DIR/hold"; echo "heavy-run hold released";;
    status)
      if heavy__hold_active; then echo "hold: $(cat "$HEAVY_DIR/hold")"; else echo "hold: none"; fi
      echo "slots in use: $(ls "$HEAVY_DIR"/slot.*.owner 2>/dev/null | wc -l) of $(heavy_run_slots)"
      heavy_run_slots -v
      if [ -n "$(ls "$HEAVY_DIR"/slot.*.owner 2>/dev/null)" ]; then echo "held by: $(heavy__busy)"; fi;;
    tmp-report) heavy_tmp_report "${2:-/dev/shm}";;
    *) echo "usage: heavy-run.sh hold <reason> | release | status | tmp-report [dir]" >&2; exit 2;;
  esac
fi
