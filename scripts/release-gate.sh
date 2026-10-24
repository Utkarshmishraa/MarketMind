#!/usr/bin/env bash
# T-642: the release gate on bounded parallel workers. Each suite prints "[PASS] name — summary" / "[FAIL] name" /
# "[SKIP] name — reason", then the final "RELEASE GATE PASSED/FAILED for <sha>" line; exit 0 pass, 1 a suite failed,
# 2 unknown commit, archive failure or a bad argument.
#
#   bash scripts/run-gate.sh [commit]          the full gate: the one way to run it (docs/COMMANDS.md)
#   bash scripts/release-gate.sh --area client|python|ops [commit]
#        T-1531: only the jobs of one area of the job table below (area_of; scripts/precheck.sh is this call). A subset
#        run ends "GATE AREA <area> PASSED/FAILED", never "RELEASE GATE PASSED", and is never a release gate. No --area,
#        or --area all, is the full gate. The area comes from the command line only, never from the environment, so the
#        pre-push hook's `release-gate.sh <sha>` is always the full gate.
#
# env: GATE_JOBS (worker capacity, default 3/4 of the CPUs, half inside the change freeze, capped by free memory
#      at GATE_SLOT_MB per slot; a next build, the client e2e and the mutation floor take 2-4 each),
#      GATE_KEEP=1 (keep the temp tree and per-suite logs), MIA_PY, AIAD_PY,
#      CLIENT_NM, PLAYWRIGHT_MODULE, PLAYWRIGHT_BROWSERS_PATH, MUTATION_FLOOR_SKIP, GATE_ALLOW_NO_BROWSER,
#      GATE_ALLOW_NO_DOCKER=1 (T-979: an unreachable Docker is a SKIP, not a failure), GATE_DOCKER_PARALLEL (images
#      built at once), GATE_DOCKER_KEEP_IMAGES=1 (keep the throwaway gate-tagged images).
#
# How the parallel run keeps the verdicts of one serial run:
#  * Two exports of the commit: src/ for the Python, node, ops, smoke and desk suites, web/ for vitest, the next build
#    and the client e2e, so tree-walking tests (test_t360, test_t400, ADR-8 imports) never walk a .next that a build is
#    rewriting.
#  * Logs, screenshots and per-job TMPDIRs live outside both exports, so no test sees another suite's files.
#  * Wall-clock-sensitive test files (TIMING below: they assert "took < 1 s" and failed under parallel load, e.g.
#    test_t530_loop_stall) are left out of their suite's parallel run with --ignore and run afterwards, one pytest
#    process per file (they leak state into each other without the rest of the suite), in a
#    serial low-contention phase; the suite's one verdict line covers both runs, so the set of tests is unchanged.
#  * Order inside a dependency chain is kept: the next build -> client e2e (T-1225: the AIAD web app is retired).
#  * Results print as suites finish; the failed-suite list in the final line follows FAIL_ORDER.
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# T-1531: --area picks the jobs of one area (area_of below); no --area and `--area all` are the full gate
GATE_AREA=all
if [ "${1:-}" = --area ]; then GATE_AREA="${2:-}"; shift; [ "$#" -gt 0 ] && shift; fi
case "$GATE_AREA" in
  all|client|python|ops) ;;
  *) echo "release-gate.sh: --area must be client, python, ops or all (got '$GATE_AREA')"; exit 2 ;;
esac
COMMIT="${1:-HEAD}"
# T-1521: the change freeze is refused HERE, at the top, so every way into the full gate passes the one guard: run-gate.sh,
# the pre-push hook, the collaboration release (collaboration.py / collaboration-wsl-check.sh) and a direct call. The
# python and ops areas stay allowed in the session (precheck.sh, T-1494); GATE_IN_SESSION=1 + a reason overrides, logged.
if [ "$GATE_AREA" = all ] || [ "$GATE_AREA" = client ]; then
  python3 "$REPO/scripts/market_hours_guard.py" "release gate$([ "$GATE_AREA" = all ] || echo " --area $GATE_AREA")" || exit 2
fi
MIA_PY="${MIA_PY:-/opt/marketmind/mia/.venv/bin/python}"
# T-867: the signal-engine tests fail (not skip) when MIA_PY lacks pyarrow/polars/duckdb/numba
# (mia/signal_engine/tests/conftest.py); provision with mia/scripts/install-signal-engine-optional.sh.
export SIGNAL_ENGINE_REQUIRE_STACK=1
# The deployed AIAD venv has no pytest; the dev venv does (pip install -e "aiad[dev]").
AIAD_PY="${AIAD_PY:-$( [ -x /var/tmp/aiad-test/bin/python ] && echo /var/tmp/aiad-test/bin/python || echo /opt/marketmind/aiad/.venv/bin/python)}"
# T-929: worker slots scale with the VM's CPUs (owner 17 Oct: WSL raised to 16): 3/4 of them outside market hours
# (6 on 8 CPUs, 12 on 16), half inside the change freeze so the live Docker stack keeps CPU headroom (the
# hotfix lane is the only gate that runs inside the freeze).
_cpus="$(nproc 2>/dev/null || echo 8)"
# T-979: one market-hours test for every job that sizes itself (GATE_JOBS, the Docker builds). T-1521: it is the one
# freeze rule (scripts/market_hours_guard.py: the deploy/ops.conf window, holiday-aware), not a copy of the window here.
GATE_MARKET_HOURS=0
python3 "$REPO/scripts/market_hours_guard.py" --held && GATE_MARKET_HOURS=1
if [ -z "${GATE_JOBS:-}" ]; then
  if [ "$GATE_MARKET_HOURS" = 1 ]; then GATE_JOBS=$(( _cpus / 2 ))
  else GATE_JOBS=$(( _cpus * 3 / 4 )); fi
  [ "$GATE_JOBS" -lt 4 ] && GATE_JOBS=4
  # T-1406 (owner 22 Oct: WSL capped at 6 CPUs / 6 GB, then 12 / 8 GB, shared with the live Docker stack): the slots
  # must also fit the VM's free memory, or the gate swaps and gets slower, not faster. One slot is about GATE_SLOT_MB
  # (default 450 MB: a pytest shard ~350 MB, a desk Chromium ~500 MB; 22 Oct on 12 CPUs / 8 GB, 8 slots swapped ~1.5 GB
  # out over two gates but stalled on memory for only ~2 s in all (/proc/pressure/memory)); never fewer than 3 slots.
  _mem_mb="$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null)"
  _mem_jobs=$(( ${_mem_mb:-0} / ${GATE_SLOT_MB:-450} ))
  if [ "${_mem_mb:-0}" -gt 0 ] && [ "$_mem_jobs" -lt "$GATE_JOBS" ]; then GATE_JOBS=$(( _mem_jobs < 3 ? 3 : _mem_jobs )); fi
fi
# T-929: the orchestrator suite (about 3,250 tests, 5.5 min in one process) runs as GATE_ORCH_SHARDS pytest processes,
# whole files per process (scripts/gate_shards.py; GATE_ORCH_SHARDS=1 runs it as one process as before).
# T-1406: two shards per three slots, 4..8 (4 slots: 4, 9 slots: 6, 12 slots: 8); the scheduler fills the rest.
_shards=$(( GATE_JOBS * 2 / 3 )); [ "$_shards" -lt 4 ] && _shards=4; [ "$_shards" -gt 8 ] && _shards=8
GATE_ORCH_SHARDS="${GATE_ORCH_SHARDS:-$_shards}"
GATE_SHARDS_PY="$REPO/scripts/gate_shards.py"; GATE_SHARD_SEED="$REPO/scripts/gate-shard-weights.json"
GATE_CACHE="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"
# T-1561 (23 Oct, gate d37fdbf2 said PASSED in 2m40s with three [FAIL] suites): its work dir /tmp/release-gate.* was
# deleted at ~93 s (a `rm -rf /tmp/release-gate.*` cleanup, or another run-gate.sh removing "the newest" such dir), so
# every later result file was missing and the verdict skipped them. The work dir now lives in its own folder that
# no /tmp glob matches, holds this gate's pid (scripts/run-gate.sh --cleanup never removes a dir whose gate is alive),
# and its path is written to GATE_ROOT_FILE when set, so run-gate.sh copies and frees this run's dir, not a neighbour's.
GATE_RUNS="${GATE_RUNS:-/var/tmp/marketmind-gate-runs}"
mkdir -p "$GATE_RUNS" || { echo "cannot create $GATE_RUNS"; exit 2; }
ROOT="$(mktemp -d "$GATE_RUNS/run.XXXXXX")" || { echo "cannot create a work dir in $GATE_RUNS"; exit 2; }
echo "$$" >"$ROOT/gate.pid"
[ -n "${GATE_ROOT_FILE:-}" ] && echo "$ROOT" >"$GATE_ROOT_FILE"
unset GATE_ROOT_FILE   # the suites never see it: a test that runs a gate script cannot overwrite this run's path
WORK="$ROOT/src"; WEB="$ROOT/web"; LOGS="$ROOT/logs"; RES="$ROOT/res"; TMPS="$ROOT/tmp"
mkdir -p "$WORK" "$WEB" "$LOGS" "$RES" "$TMPS"

kill_tree() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do kill_tree "$p"; kill -TERM "$p" 2>/dev/null; done; }
cleanup() { kill_tree $$; if [ "${GATE_KEEP:-0}" = 1 ]; then echo "GATE_KEEP=1: logs kept in $LOGS"; else rm -rf "$ROOT"; fi; }
trap cleanup EXIT
trap 'echo "Release gate interrupted"; exit 130' INT TERM

sha="$(git -c safe.directory='*' -C "$REPO" rev-parse --short "$COMMIT")" || { echo "Unknown commit $COMMIT"; exit 2; }
# T-1628 (25 Oct: test git runs rewrote the SHARED .git/config): read-only snapshot of its core.worktree and [user];
# the verdict fails when a core.worktree is there or the user changed during the run (scripts/git_env.py).
SHARED_GITCFG_SNAPSHOT="$(python3 "$REPO/scripts/git_env.py" snapshot "$REPO")" || { echo "cannot read the shared git config"; exit 2; }
# T-1253: one git archive (5 s on /mnt/d), extracted into both trees at once (was two archives, ~10 s)
git -c safe.directory='*' -C "$REPO" archive "$COMMIT" >"$ROOT/commit.tar" || { echo "git archive failed"; exit 2; }
tar -x -C "$WORK" -f "$ROOT/commit.tar" & _x1=$!
tar -x -C "$WEB" -f "$ROOT/commit.tar" || { echo "git archive failed"; exit 2; }
wait "$_x1" || { echo "git archive failed"; exit 2; }
rm -f "$ROOT/commit.tar"
echo "Release gate for $sha in $ROOT (parallel, GATE_JOBS=$GATE_JOBS$([ "$GATE_AREA" = all ] || echo ", area $GATE_AREA only"))"
echo "Sizing: $_cpus CPUs, ${_mem_mb:-$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null)} MB free memory, load $(cut -d' ' -f1-3 /proc/loadavg 2>/dev/null); orchestrator shards $GATE_ORCH_SHARDS"
T_START=$(date +%s)
shopt -s nullglob

# Test files that assert on wall-clock time (repo-relative). Kept out of the parallel phase, run serially at the end.
TIMING=(
  mia/orchestrator/tests/test_shutdown.py
  mia/orchestrator/tests/test_t262_monitor_load.py
  mia/orchestrator/tests/test_t374_reliability.py
  mia/orchestrator/tests/test_t412_t262_followup.py
  mia/orchestrator/tests/test_t530_loop_stall.py
  mia/orchestrator/tests/test_t566_inbox_diet.py
  mia/orchestrator/tests/test_ws_a_http.py
  mia/trade_tracker/tests/test_live_ticks.py
  mia/trade_tracker/tests/test_t261_health_ready.py
  mia/signal_engine/tests/test_scanner.py
  mia/insight_data/tests/test_option_quote.py
  mia/server/tests/test_v14_session_today_cache.py
)

# ---------------------------------------------------------------- suite helpers (run inside a job's subshell)
# FAILED_FILE is set per job; a failed suite name is appended there.
fail() { echo "$1" >>"$FAILED_FILE"; }
summary() { grep -E '[0-9]+ passed|Tests +[0-9]' "$1" | tail -1 | sed 's/\[[0-9;]*m//g'; }
logname() { echo "$LOGS/${1////-}.log"; }
verdict() {   # name, exit code, log
  if [ "$2" = 0 ]; then echo "[PASS] $1 — $(summary "$3")"
  elif [ "$2" = 5 ]; then echo "[SKIP] $1 — no tests collected"
  else echo "[FAIL] $1"; tail -25 "$3"; fail "$1"; fi
}
run() {   # name, directory, command...
  local name="$1" dir="$2"; shift 2
  local log; log="$(logname "$name")"
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "$@") >"$log" 2>&1
  verdict "$name" "$?" "$log"
}
run_part() {  # name, part (p1|p2), directory, command...   (exit code to $RES, verdict later)
  local name="$1" part="$2" dir="$3"; shift 3
  local log; log="$(logname "$name").$part"
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "$@") >"$log" 2>&1
  echo $? >"$log.code"
}
run_timing() {   # name, directory, nprefix, prefix..., nfiles, files..., args...: one pytest process per timing file
  # (9 Oct: test_shutdown and test_t374 leak state into test_t566 when they share a process without the rest of the suite)
  local name="$1" dir="$2" np="$3"; shift 3
  local prefix=("${@:1:$np}"); shift "$np"
  local nf="$1"; shift; local files=("${@:1:$nf}"); shift "$nf"
  local log; log="$(logname "$name").p2"; local f c code=5 tot_p
  : >"$log"
  # T-1132 (owner 20 Oct: faster gate): up to GATE_TIMING_JOBS files (default 3; T-1253: 4) at once, still one process per file,
  # with nothing else running (the phase starts after the parallel one); serial was 87 s of the 5m32s gate. Each file's
  # exit code is written to its own file, and logs are appended in file order.
  local par="${GATE_TIMING_JOBS:-4}" i=0 n k
  [ "$GATE_MARKET_HOURS" = 1 ] && par=1   # inside market hours keep the old serial order beside the live stack
  # T-1253: longest file first (seconds of the last run in $GATE_CACHE; unknown files first), so the phase is as long as
  # its longest file, not a queue behind it. Only the start order changes: logs and verdicts stay in file order.
  local secs="$GATE_CACHE/timing-secs-${name//[^A-Za-z0-9]/_}.txt" order=()
  mapfile -t order < <(for k in "${!files[@]}"; do
    printf '%s %s
' "$(awk -v f="${files[$k]}" '$2 == f {print $1; exit}' "$secs" 2>/dev/null | grep . || echo 9999)" "$k"
  done | sort -k1,1nr -k2,2n | awk '{print $2}')
  for k in "${order[@]}"; do
    f="${files[$k]}"
    while [ "$(jobs -rp | wc -l)" -ge "$par" ]; do wait -n 2>/dev/null || true; done
    ( (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "${prefix[@]}" -m pytest "$f" "$@") >"$log.one.$k" 2>&1; echo $? >"$log.rc.$k" ) &
  done
  i="${#files[@]}"
  wait
  mkdir -p "$GATE_CACHE" 2>/dev/null && for k in "${!files[@]}"; do   # balancing data for the next run only
    printf '%s %s
' "$(grep -oE ' in [0-9.]+s' "$log.one.$k" 2>/dev/null | tail -1 | tr -dc '0-9.' | cut -d. -f1 | grep . || echo 0)" "${files[$k]}"
  done >"$secs.tmp" 2>/dev/null && mv -f "$secs.tmp" "$secs" 2>/dev/null
  for ((n = 0; n < i; n++)); do
    c="$(cat "$log.rc.$n" 2>/dev/null || echo 1)"
    cat "$log.one.$n" >>"$log"
    if [ "$c" != 0 ] && [ "$c" != 5 ]; then code="$c"; cat "$log.one.$n" >>"$log.failed"
    elif [ "$c" = 0 ] && [ "$code" = 5 ]; then code=0; fi
    cp "$log.one.$n" "$log.one"; rm -f "$log.one.$n" "$log.rc.$n"
  done
  # one summary line for the phase, in pytest's words, so the verdict line reads like a single run
  tot_p="$(grep -hoE '[0-9]+ passed' "$log" | awk '{s+=$1} END {print s+0}')"
  echo "${#files[@]} files, $tot_p passed (one process per file)" >>"$log"
  [ -f "$log.failed" ] && cat "$log.failed" >>"$log"
  echo "$code" >"$log.code"
}
timing_files() {   # dir, target -> the TIMING files under dir/target that exist in this commit (relative to dir)
  local base="" f
  [ "$1" = "$WORK" ] || base="${1#$WORK/}/"
  for f in "${TIMING[@]}"; do case "$f" in "$base$2/"*) [ -f "$WORK/$f" ] && echo "${f#"$base"}";; esac; done
}
split_verdict() {   # name: combine p1 (parallel, timing files ignored) and p2 (serial timing files) into one line
  local name="$1" log; log="$(logname "$1")"
  local c1 c2=5 s
  c1="$(cat "$log.p1.code")"; [ -f "$log.p2.code" ] && c2="$(cat "$log.p2.code")"
  cat "$log.p1" "$log.p2" >"$log" 2>/dev/null
  if [ "$c1" != 0 ] && [ "$c1" != 5 ]; then echo "[FAIL] $name"; tail -25 "$log.p1"; fail "$name"
  elif [ "$c2" != 0 ] && [ "$c2" != 5 ]; then echo "[FAIL] $name"; tail -25 "$log.p2"; fail "$name"
  elif [ "$c1" = 5 ] && [ "$c2" = 5 ]; then echo "[SKIP] $name — no tests collected"
  else
    s="$( [ "$c1" = 0 ] && summary "$log.p1")"
    [ "$c2" = 0 ] && s="${s:+$s + }timing-sensitive phase: $(summary "$log.p2")"
    echo "[PASS] $name — $s"
  fi
}
# T-929 shards: the suite is collected ONCE with its exact command (target, args, --ignore of its TIMING files) plus
# --collect-only; gate_shards.py deals the collected files into n lists (whole files, collection order kept, balanced
# by earlier runs' per-file seconds in $GATE_CACHE). The aggregate FAILS when the shards' tests do not add up to the
# collection's count, so a shard can never drop a test silently.
shard_plan() {   # id name dir n nprefix prefix... pytest-args...
  local id="$1" name="$2" dir="$3" n="$4" np="$5"; shift 5
  local prefix=("${@:1:$np}"); shift "$np"
  local log c; log="$(logname "$name").collect"
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "${prefix[@]}" -m pytest "$@" --collect-only) >"$log" 2>&1; c=$?
  if [ "$c" = 0 ]; then
    "$MIA_PY" "$GATE_SHARDS_PY" plan --collect-log "$log" --shards "$n" --out-prefix "$RES/$id.shard" \
      --weights "$GATE_SHARD_SEED" --weights "$GATE_CACHE/durations-$id.json" >>"$log" 2>&1 || c=3
  fi
  echo "$c" >"$RES/$id.collect.code"
}
shard_run() {    # id name k dir nprefix prefix... suite-args...
  local id="$1" name="$2" k="$3" dir="$4" np="$5"; shift 5
  local prefix=("${@:1:$np}"); shift "$np"
  local log files=() f; log="$(logname "$name").s$k"
  : >"$log"
  if [ "$(cat "$RES/$id.collect.code" 2>/dev/null)" != 0 ]; then echo 5 >"$log.code"; return 0; fi
  while IFS= read -r f; do [ -n "$f" ] && files+=("$f"); done <"$RES/$id.shard.$k"
  if [ "${#files[@]}" = 0 ]; then echo 5 >"$log.code"; return 0; fi
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "${prefix[@]}" -m pytest "${files[@]}" "$@" --junitxml="$RES/$id.s$k.xml") >"$log" 2>&1
  echo $? >"$log.code"
}
shard_agg() {    # id name n split(0|1): the suite's one result, as run (split=0) or run_part p1 (split=1) leaves it
  local id="$1" name="$2" n="$3" split="$4" log out c k codes="" logs=()
  log="$(logname "$name")"; out="$log"; [ "$split" = 1 ] && out="$log.p1"
  c="$(cat "$RES/$id.collect.code" 2>/dev/null || echo 3)"
  if [ "$c" != 0 ]; then cp "$log.collect" "$out"
  else
    for k in $(seq 1 "$n"); do codes="$codes${codes:+,}$(cat "$log.s$k.code" 2>/dev/null || echo 3)"; logs+=("$log.s$k"); done
    "$MIA_PY" "$GATE_SHARDS_PY" summarize --expected "$RES/$id.shard.expected" --codes "$codes" --out "$out" "${logs[@]}"; c=$?
    # balancing data for the next run only (never changes which tests run)
    "$MIA_PY" "$GATE_SHARDS_PY" durations --cache "$GATE_CACHE/durations-$id.json" --files-prefix "$RES/$id.shard" \
      --shards "$n" "$RES/$id".s*.xml >>"$log.collect" 2>&1
  fi
  if [ "$split" = 1 ]; then echo "$c" >"$out.code"; else verdict "$name" "$c" "$out"; fi
}

# ---------------------------------------------------------------- job table
# job id weight "deps" label command...   Jobs start in table order (no overtaking) when their deps are done and the
# weight fits in GATE_JOBS. A job's stdout (its verdict lines) is printed when it finishes.
ORDER=(); declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() SPLIT=() SPLITCMD=() SHARDED=() JNICE=()
declare -A PYSHARDS=([orch]="$GATE_ORCH_SHARDS")
# T-1531: the area of every job: the one table `--area` (scripts/precheck.sh client|python|ops) selects from, so a
# precheck runs exactly the gate's suites of that area. client = the browser and JavaScript suites, python = the pytest
# suites of mia/ and aiad/, ops = tests/ops, the shell tests and the deploy images. A job with no area here stops the
# gate (exit 2): it can never drop silently out of a precheck.
area_of() {
  case "$1" in
    clientbuild|cliente2e|vitest|djs|nodetest|smoke|e2enode|uiagg|ui-*) echo client ;;
    orch|orch-plan|orch-s[0-9]*|server|mia[0-9]*|insight|restart|replay|aiad|adr8|mutation) echo python ;;
    ops|dockerimg|winps|test-signal-engine-installer) echo ops ;;
    *) echo none ;;
  esac
}
area_on() {   # id -> 0 when the job belongs to the selected area
  local a; a="$(area_of "$1")"
  if [ "$a" = none ]; then echo "release-gate.sh: job '$1' has no area in area_of: add it there"; exit 2; fi
  [ "$GATE_AREA" = all ] || [ "$GATE_AREA" = "$a" ]
}
job() {
  local id="$1"; area_on "$id" || return 0
  ORDER+=("$id"); JW[$id]="$2"; JD[$id]="$3"; JL[$id]="$4"; shift 4
  JC[$id]="$(printf '%q ' "$@")"; JS[$id]=pending
}
pysuite() {   # id label dir target nprefix prefix... args...   (a pytest suite, split when it holds TIMING files)
  local id="$1" label="$2" dir="$3" target="$4" np="$5"; shift 5
  area_on "$id" || return 0
  local prefix=("${@:1:$np}"); shift "$np"
  local args=("$@") tf=() ign=() f
  while IFS= read -r f; do [ -n "$f" ] && tf+=("$f") && ign+=("--ignore=$f"); done < <(timing_files "$dir" "$target")
  local ns="${PYSHARDS[$id]:-1}" k deps=""
  if [ "$ns" -gt 1 ]; then
    # T-929: collect once with the suite's own command, run the files in ns processes, one aggregate result.
    JNICE[$id-plan]=10
    job "$id-plan" 1 "" "$label: collect + plan $ns shards" shard_plan "$id" "$label" "$dir" "$ns" "$np" "${prefix[@]}" "$target" "${args[@]}" "${ign[@]}"
    for k in $(seq 1 "$ns"); do
      JNICE[$id-s$k]=10
      job "$id-s$k" 1 "$id-plan" "$label: shard $k/$ns" shard_run "$id" "$label" "$k" "$dir" "$np" "${prefix[@]}" "${args[@]}"
      deps="$deps $id-s$k"
    done
    job "$id" 0 "$deps" "$label" shard_agg "$id" "$label" "$ns" "$( [ "${#tf[@]}" = 0 ] && echo 0 || echo 1)"
    SHARDED[$id]="$ns"
    [ "${#tf[@]}" = 0 ] && return 0
    SPLIT[$id]=1; SPLITCMD[$id]="$(printf '%q ' run_timing "$label" "$dir" "$np" "${prefix[@]}" "${#tf[@]}" "${tf[@]}" "${args[@]}")"
    return 0
  fi
  JNICE[$id]=10
  if [ "${#tf[@]}" = 0 ]; then
    job "$id" 1 "" "$label" run "$label" "$dir" "${prefix[@]}" -m pytest "$target" "${args[@]}"
  else
    job "$id" 1 "" "$label" run_part "$label" p1 "$dir" "${prefix[@]}" -m pytest "$target" "${args[@]}" "${ign[@]}"
    SPLIT[$id]=1; SPLITCMD[$id]="$(printf '%q ' run_timing "$label" "$dir" "$np" "${prefix[@]}" "${#tf[@]}" "${tf[@]}" "${args[@]}")"
  fi
}

# --- web clients (T-209, T-618), in web/: vitest, the production build, client e2e + visual (T-1225: no AIAD web app)
CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"
link_modules() {   # per-entry links: tools write caches (node_modules/.vite) into the work copy, not the deploy
  # 9 Oct 2026: `ln -s` onto an existing directory link writes INSIDE the deploy's node_modules (it left
  # @types/@types self-links that broke `next build`); -n never follows an existing link, and existing entries are skipped.
  mkdir -p "$2"; for entry in "$1"/* "$1"/.bin; do [ -e "$2/$(basename "$entry")" ] || [ -L "$2/$(basename "$entry")" ] || ln -sn "$entry" "$2/$(basename "$entry")"; done
}
client_e2e() {   # scripts/client-e2e.sh (client e2e + visual regression) and its verdict lines
  if [ -f "$WEB/scripts/client-e2e.sh" ]; then
    local ce_out="$LOGS/client-e2e.out" ce_rc
    CLIENT_E2E_LOGDIR="$LOGS/client-e2e-logs" bash "$WEB/scripts/client-e2e.sh" "$WEB/mia/web" >"$ce_out" 2>&1
    ce_rc=$?
    cat "$ce_out"
    [ "$ce_rc" = 0 ] || fail "client-e2e-runner"
    grep -q '^\[FAIL\] client e2e' "$ce_out" && fail "client-e2e"
    grep -q '^\[FAIL\] visual regression' "$ce_out" && fail "visual-regression"
    if [ "$ce_rc" = 1 ] && ! grep -q '^\[FAIL\]' "$ce_out"; then echo "[FAIL] client e2e — runner exited 1 without a result"; fail "client-e2e"; fi
  else echo "[FAIL] client e2e — scripts/client-e2e.sh missing from this commit"; fail "client-e2e"; fi
}
WEB_C="$WEB/mia/web"
# T-659: a commit whose package-lock differs from the deployed one gets its own cached `npm ci` (scripts/nm-cache.sh).
if [ -f "$WEB/scripts/nm-cache.sh" ]; then
  . "$WEB/scripts/nm-cache.sh"
  CLIENT_NM="$(nm_for "$WEB_C" "$CLIENT_NM")"; CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"
fi
web_deps=""
if [ -x "$CLIENT_NM/.bin/vitest" ]; then
  link_modules "$CLIENT_NM" "$WEB_C/node_modules"
  if [ -x "$CLIENT_NM/.bin/next" ]; then
    job clientbuild 2 "" "mia-client production build" run "mia-client production build" "$WEB_C" env NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 timeout 900 ./node_modules/.bin/next build
    web_deps="clientbuild"
  fi
fi
WEB_ON=0; [ -x "$CLIENT_NM/.bin/vitest" ] && WEB_ON=1

# --- Python suites, in src/ (long ones first)
pysuite orch "orchestrator+replay" "$WORK/mia" orchestrator/tests 1 "$MIA_PY" -q -p no:cacheprovider
# T-1132 (owner 20 Oct: faster gate): the client e2e + visual chain (~210 s at 4 workers) is the gate's critical path;
# outside market hours it runs 6 Playwright workers on 3 slots (every spec is mocked with a fixed clock).
# T-1406: outside market hours one client-e2e slot per three gate slots (2..4) and two Playwright workers per slot: 6 workers
# plus the next server on a 4-slot (6-CPU) gate was oversubscribed; 8-9 slots keep the old 3 slots / 6 workers.
if [ "$GATE_MARKET_HOURS" = 1 ]; then E2E_W=2; export PW_WORKERS=4
else E2E_W=$(( (GATE_JOBS + 1) / 3 )); [ "$E2E_W" -lt 2 ] && E2E_W=2; [ "$E2E_W" -gt 4 ] && E2E_W=4; export PW_WORKERS=$(( E2E_W * 2 )); fi
# T-1665: never more Playwright workers than free memory carries (one per PW_GB_PER_WORKER GB, deploy/ops.conf)
PW_WORKERS="$(source "$REPO/scripts/heavy-run.sh" && heavy_pw_workers "$PW_WORKERS")"; export PW_WORKERS
[ "$WEB_ON" = 1 ] && job cliente2e "$E2E_W" "$web_deps" "client e2e + visual regression" client_e2e
pysuite server "server" "$WORK/mia/server" tests 1 "$MIA_PY" -q -p no:cacheprovider -k "not native_windows"
i=0
# mia/tests contains JavaScript; its node/browser jobs below own that coverage.
# Registering it with pytest produced exit 5 (no tests), never Python coverage.
for d in trade_tracker/tests market_observability/tests signal_engine/tests strategy_lab/tests data_quality/tests data_backup/tests; do
  i=$((i+1)); [ -d "$WORK/mia/$d" ] && pysuite "mia$i" "mia-$d" "$WORK/mia" "$d" 1 "$MIA_PY" -q -p no:cacheprovider
done
[ -d "$WORK/mia/insight_data/tests" ] && pysuite insight "insight_data" "$WORK/mia" insight_data/tests 1 "$MIA_PY" -q -p no:cacheprovider
# T-1492: the fixture day 09:15-13:00 in the run_day sandbox, a restart, 13:00-15:30 with the candidate over the same
# store: every pass completes with no store / inbox ValueError and no history conflict (the 23 Oct 13:27 failure)
pysuite restart "restart mid-session over a recorded store" "$WORK/mia" replay_lab/tests/test_restart_midday.py 1 "$MIA_PY" -q -p no:cacheprovider
# T-1531: the rest of replay_lab/tests (backtest, sandbox, archive and study tests) was run by no gate suite
pysuite replay "replay_lab" "$WORK/mia" replay_lab/tests 1 "$MIA_PY" -q -p no:cacheprovider --ignore=replay_lab/tests/test_restart_midday.py
# PYTHONPATH makes the exported source win over an editable install that points at the working tree.
pysuite aiad "aiad" "$WORK/aiad" tests 3 env PYTHONPATH="$WORK/aiad/src" "$AIAD_PY" -q -p no:cacheprovider
pysuite adr8 "import boundaries (ADR-8)" "$WORK/mia" orchestrator/tests/test_t290_t289_hardening.py 1 "$MIA_PY" -q -p no:cacheprovider -k "imports"
# T-375 (N-009): informational only, never adds to the failed list (MUTATION_FLOOR_SKIP=1 skips it).
MUT_WORKERS=$(( GATE_JOBS / 2 )); [ "$MUT_WORKERS" -lt 2 ] && MUT_WORKERS=2; [ "$MUT_WORKERS" -gt 4 ] && MUT_WORKERS=4   # T-1406: its 2 slots
# T-1406: the floor's result depends only on the commit's mia/ Python side (mia/web/ excluded: the mutants run Python
# tests only), the mutant catalogue, the script and the interpreter. When those git objects are identical to a run that
# already produced a score, that score is printed again, marked cached (it was ~220 CPU-s on 2 slots, 81 s, in every
# gate; a web-only commit changes none of them). GATE_MUTATION_RERUN=1 always runs. No cache dir: always runs.
mutation_key() {
  { git -c safe.directory='*' -C "$REPO" ls-tree -r "$COMMIT" -- mia scripts/mutation_floor.py docs/audit/2026-10/tools/N/mutants.py \
      | awk -F '\t' '$2 !~ /^mia\/web\//'; echo "$MIA_PY semantic 0.5"; } | sha256sum | cut -c1-24
}
mutation_floor() {
  local key="" stamp="" line
  if [ -n "${GATE_CACHE:-}" ] && [ "${GATE_MUTATION_RERUN:-0}" != 1 ] && key="$(mutation_key)" && [ -n "$key" ]; then
    stamp="$GATE_CACHE/mutation-ok/$key"
    if [ -s "$stamp" ]; then echo "[INFO] $(cat "$stamp") (cached: same mia Python tree, catalogue and script, key $key; GATE_MUTATION_RERUN=1 reruns)"; return 0; fi
  fi
  line="$(cd "$WORK" && timeout 900 "$MIA_PY" scripts/mutation_floor.py --mia "$WORK/mia" --python "$MIA_PY" --set semantic --floor 0.5 --workers "$MUT_WORKERS" 2>&1 | tail -1)"
  echo "[INFO] $line"
  case "$line" in "mutation floor: "*) [ -n "$stamp" ] && mkdir -p "${stamp%/*}" && printf '%s\n' "$line" >"$stamp" ;; esac
  return 0
}
[ "${MUTATION_FLOOR_SKIP:-0}" = 1 ] || [ ! -f "$WORK/scripts/mutation_floor.py" ] || job mutation 2 "" "mutation floor (INFO)" mutation_floor

# --- O-08: desk browser panels (tests/e2e/*-ui.cjs): one job per script (each serves on its own listen(0) port),
# UI_TIMEOUT_S (420 s) timeout and ONE automatic retry per script, aggregated into one "browser panels (e2e)" line.
# 16 Oct: desk-v2-ui runs ~300 s alone, so the old 300 s cap could kill a passing run under the gate's load, and the
# retry overwrote the first attempt's log; the first attempt's log and exit code (124 = timeout) are now kept and named.
PW_MOD="${PLAYWRIGHT_MODULE:-/opt/marketmind/mia/web/node_modules/@playwright/test}"
UI_TIMEOUT_S="${UI_TIMEOUT_S:-420}"
ui_one() {   # script name, path
  local n="$1" f="$2" ulog="$LOGS/e2e-$1.log" ok=0 retried=0 attempt rc first_rc=""
  for attempt in 1 2; do
    (cd "$WORK" && SHOTS="$LOGS/e2e-shots/$n" PLAYWRIGHT_MODULE="$PW_MOD" timeout "$UI_TIMEOUT_S" node "$f") >"$ulog" 2>&1 && { ok=1; break; }
    rc=$?
    if [ "$attempt" = 1 ]; then first_rc=$rc; cp "$ulog" "$LOGS/e2e-$n.attempt1.log"; fi
    retried=1
  done
  if [ "$ok" = 1 ]; then
    [ "$retried" = 1 ] && echo "[RETRY-PASS] e2e $n passed only on the automatic retry (attempt 1 exit $first_rc$([ "$first_rc" = 124 ] && echo ': timeout'); log logs/e2e-$n.attempt1.log: $(grep -m1 -E 'Error|rror:' "$LOGS/e2e-$n.attempt1.log" | cut -c1-160))"
    echo ok >"$RES/ui-$n.status"
  else echo "[FAIL] e2e $n (after retry)"; tail -15 "$ulog"; echo bad >"$RES/ui-$n.status"; fi
}
ui_aggregate() {   # script count
  # T-1561: every registered script must have left an "ok" status; a missing one (none at all included) is a failure
  local ok=0 s
  for s in "$RES"/ui-*.status; do [ "$(cat "$s" 2>/dev/null)" = ok ] && ok=$((ok + 1)); done
  if [ "$1" -gt 0 ] && [ "$ok" = "$1" ]; then echo "[PASS] browser panels (e2e) — $1 scripts"
  else echo "[FAIL] browser panels (e2e) — $ok of $1 scripts passed"; fail "browser-panels-e2e"; fi
}
ui_deps=""
if [ -d "$PW_MOD" ] && ls "${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"/chromium* >/dev/null 2>&1; then
  ui_n=0
  # the desk v2 parts are the longest scripts: register them first. T-883: the one desk-v2-ui.cjs (~210 s alone, ~310 s
  # under load: the gate's critical path) is now desk-v2-a/b/c-ui.cjs (~70 s each alone), every pre-split case in exactly
  # one part (tests/ops/test_t883_desk_v2_split_guard.py)
  for f in "$WORK"/tests/e2e/desk-v2-*-ui.cjs "$WORK"/tests/e2e/*-ui.cjs; do
    n="$(basename "$f" .cjs)"; [ -f "$f" ] || continue; [ -n "${JS[ui-$n]:-}" ] && continue
    ui_n=$((ui_n+1)); job "ui-$n" 1 "" "e2e $n" ui_one "$n" "$f"; ui_deps="$ui_deps ui-$n"
  done
  UI_ON=1
else UI_ON=0; fi

# --- T-979 docker images: begin
# Every image in deploy/docker/compose.yaml is built from the commit's own Docker build context, the one a deploy
# builds from (17 Oct: gate 23ec67ad passed, then the web (client) image failed to build: desk-format.js was not COPYed; the
# gate's next builds ran on the full tree). The context comes from the commit's deploy/docker/run-docker.sh `context`
# (one source of truth with the deploy), the images get a throwaway tag gate-<sha> under the compose project
# marketmind-gate and are untagged afterwards: no container is created, started or stopped, the deploy tags (dev,
# <sha12>) are never written, and BuildKit's layer cache (shared with deploys) keeps a warm build short.
# Docker: the distro's own (DOCKER_HOST / default socket), else Docker Desktop's proxy socket that every WSL distro
# sees under /mnt/wsl, else the Windows docker.exe through WSL interop. None reachable: SKIPPED, counted as a failure
# unless GATE_ALLOW_NO_DOCKER=1. In market hours one image at a time (half the CPUs, like GATE_JOBS), else all at once.
GATE_DOCKER_SOCKETS="${GATE_DOCKER_SOCKETS-/mnt/wsl/docker-desktop/shared-sockets/guest-services/docker.proxy.sock}"
GATE_DOCKER_EXE="${GATE_DOCKER_EXE-$(command -v docker.exe 2>/dev/null || echo /mnt/c/Program\ Files/Docker/Docker/resources/bin/docker.exe)}"
GATE_DOCKER_PARALLEL="${GATE_DOCKER_PARALLEL:-$( [ "$GATE_MARKET_HOURS" = 1 ] && echo 1 || echo 4)}"
DK=(); DK_WIN=0
docker_find() {   # sets DK (the docker command) and DK_WIN (1 = Windows docker.exe: paths in Windows form); 1 = none
  local s
  if command -v docker >/dev/null 2>&1 && timeout 20 docker version >/dev/null 2>&1; then DK=(docker); return 0; fi
  for s in $GATE_DOCKER_SOCKETS; do
    [ -S "$s" ] && command -v docker >/dev/null 2>&1 && timeout 20 docker -H "unix://$s" version >/dev/null 2>&1 \
      && { DK=(env DOCKER_HOST="unix://$s" docker); return 0; }
  done
  if [ -n "$GATE_DOCKER_EXE" ] && [ -x "$GATE_DOCKER_EXE" ] && timeout 20 "$GATE_DOCKER_EXE" version >/dev/null 2>&1; then
    DK=("$GATE_DOCKER_EXE"); DK_WIN=1; return 0
  fi
  return 1
}
docker_images() {
  local log="$LOGS/docker-images.log" full ctx file data rc img n
  if ! docker_find; then
    if [ "${GATE_ALLOW_NO_DOCKER:-0}" = 1 ]; then echo "[SKIP] docker images — Docker unreachable (GATE_ALLOW_NO_DOCKER=1)"
    else echo "[FAIL] docker images — SKIPPED: Docker unreachable (no docker in this distro, no Docker Desktop socket, no docker.exe); counted as a failure, GATE_ALLOW_NO_DOCKER=1 allows it"; fail "docker-images"; fi
    return 0
  fi
  full="$(git -c safe.directory='*' -C "$REPO" rev-parse --verify "$COMMIT^{commit}")" || { echo "[FAIL] docker images — unknown commit"; fail "docker-images"; return 0; }
  if [ ! -f "$WORK/deploy/docker/run-docker.sh" ] || [ ! -f "$WORK/deploy/docker/compose.yaml" ]; then
    echo "[FAIL] docker images — deploy/docker/run-docker.sh or compose.yaml missing from this commit"; fail "docker-images"; return 0
  fi
  # the commit's own runner builds the context, from the real repository (git safe.directory: the gate runs as root)
  ctx="$(MARKETMIND_REPO_ROOT="$REPO" MARKETMIND_CONTEXT_BASE="$ROOT/docker-context" GIT_CONFIG_COUNT=1 \
         GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' bash "$WORK/deploy/docker/run-docker.sh" context --ref "$full" 2>"$log")" \
    || { echo "[FAIL] docker images — build context"; tail -5 "$log"; fail "docker-images"; return 0; }
  data="$ROOT/docker-data"; file="$WORK/deploy/docker/compose.yaml"; mkdir -p "$data"   # bind sources only, never mounted
  # T-1253: a build context and compose file identical (byte for byte) to ones whose images already built in an earlier
  # gate give the same build: the result is reused, named, and keyed by content. Left out of the key: .source-sha and
  # mia/web/lib/build-info.json, the two files that only carry the commit id (export-subst; trial 22 Oct: every other
  # file of two commits' contexts was identical).
  # GATE_DOCKER_REBUILD=1 always builds. No cache dir (GATE_CACHE unset): always builds.
  local key="" stamp=""
  if [ -n "${GATE_CACHE:-}" ] && [ "${GATE_DOCKER_REBUILD:-0}" != 1 ]; then
    key="$( { (cd "$ctx" && find . \( -path ./.source-sha -o -path ./mia/web/lib/build-info.json \) -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum);
              sha256sum <"$file"; } 2>/dev/null | sha256sum | cut -c1-24)"
    stamp="$GATE_CACHE/docker-ok/$key"
    if [ -n "$key" ] && [ -s "$stamp" ]; then
      echo "[PASS] docker images — identical deploy context and compose file already built at $(cat "$stamp") (content key $key; GATE_DOCKER_REBUILD=1 rebuilds)"
      echo "docker: skipped, content key $key built at $(cat "$stamp")" >>"$log"
      return 0
    fi
  fi
  export MARKETMIND_DOCKER_CONTEXT="$ctx" MARKETMIND_DATA_ROOT="$data" MARKETMIND_BUILD_SHA="${full:0:8}" \
         MARKETMIND_IMAGE_TAG="gate-${full:0:12}" COMPOSE_PARALLEL_LIMIT="$GATE_DOCKER_PARALLEL" MARKETMIND_ROLE="" \
         MARKETMIND_KITE_REDIRECT_URL="" DOCKER_BUILDKIT=1
  if [ "$DK_WIN" = 1 ]; then   # docker.exe reads Windows paths and only the variables WSLENV forwards
    file="$(wslpath -w "$file")"
    export WSLENV="${WSLENV:+$WSLENV:}MARKETMIND_DOCKER_CONTEXT/p:MARKETMIND_DATA_ROOT/p:MARKETMIND_BUILD_SHA:MARKETMIND_IMAGE_TAG:COMPOSE_PARALLEL_LIMIT:MARKETMIND_ROLE:MARKETMIND_KITE_REDIRECT_URL:DOCKER_BUILDKIT"
  fi
  # Docker Desktop's WSL config names a Windows credential helper (credsStore) that the gate's trimmed PATH cannot see;
  # the gate pulls only public base images, so it then builds with its own empty config (anonymous pulls, no logins read)
  if [ "$DK_WIN" = 0 ]; then
    local store; store="$(sed -n 's/.*"credsStore"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "${DOCKER_CONFIG:-$HOME/.docker}/config.json" 2>/dev/null | head -1)"
    if [ -n "$store" ] && ! command -v "docker-credential-$store" >/dev/null 2>&1; then
      mkdir -p "$ROOT/docker-config" && echo '{}' >"$ROOT/docker-config/config.json" && export DOCKER_CONFIG="$ROOT/docker-config"
      echo "docker: credential helper docker-credential-$store not on PATH; gate config without logins ($DOCKER_CONFIG)" >>"$log"
    fi
  fi
  local dc=("${DK[@]}" compose --project-name marketmind-gate --file "$file")
  echo "docker: ${DK[*]}; context $ctx; tag $MARKETMIND_IMAGE_TAG; parallel $GATE_DOCKER_PARALLEL" >>"$log"
  timeout 2400 "${dc[@]}" --progress plain build >>"$log" 2>&1; rc=$?
  n="$("${dc[@]}" config --images 2>/dev/null | sort -u | grep -c ":gate-${full:0:12}$")"
  if [ "$rc" = 0 ]; then echo "[PASS] docker images — $n images built from the deploy context (tag gate-${full:0:12})"
    [ -n "$stamp" ] && mkdir -p "${stamp%/*}" && echo "${full:0:12}" >"$stamp"
  else echo "[FAIL] docker images — docker compose build exited $rc"; grep -E 'ERROR|failed to|not found' "$log" | tail -8; tail -15 "$log"; fail "docker-images"; fi
  if [ "${GATE_DOCKER_KEEP_IMAGES:-0}" != 1 ]; then   # untag only this run's throwaway tag (never dev / <sha12>)
    for img in $("${dc[@]}" config --images 2>/dev/null | sort -u); do
      case "$img" in *":gate-${full:0:12}") "${DK[@]}" image rm "$img" >/dev/null 2>&1 ;; esac
    done
  fi
  return 0
}
job dockerimg 2 "" "docker images (compose build from the deploy context)" docker_images
# --- T-979 docker images: end

# --- T-255: dashboard JS syntax, dashboard behaviour (node --test), ops policy + go/no-go
dashboard_js() {
  local js_bad=0 f
  for f in "$WORK"/mia/orchestrator/dashboard/*.js; do node --check "$f" >/dev/null 2>&1 || { echo "[FAIL] node --check $(basename "$f")"; js_bad=1; }; done
  [ "$js_bad" = 0 ] && echo "[PASS] dashboard JS syntax" || fail "dashboard-js"
}
job djs 1 "" "dashboard JS syntax" dashboard_js
if [ -f "$WORK/mia/tests/test_orchestrator_chart_ui.js" ]; then
  # T-811: every mia/tests/*.js file (a hand-kept list let date drift and stale fixtures go unseen, T-802 / T-811)
  job nodetest 1 "" "orchestrator dashboard (node --test)" run "orchestrator dashboard (node --test)" "$WORK/mia" node --test $(cd "$WORK/mia" && ls tests/*.js)
fi
if [ -d "$WORK/tests/ops" ]; then
  pysuite ops "ops policy + go/no-go" "$WORK" tests/ops 1 "$MIA_PY" -q -p no:cacheprovider
fi
# T-255: browser smoke: Orchestrator + Tracker on spare ports, temp databases, SIMULATED fixtures (no Kite).
smoke_missing() { echo "[FAIL] browser smoke — tests/e2e/run-smoke.sh missing from this commit"; fail "browser-smoke"; }
if [ -f "$WORK/tests/e2e/run-smoke.sh" ]; then
  job smoke 1 "" "browser smoke (Orchestrator dashboard)" run "browser smoke (Orchestrator dashboard)" "$WORK" env MIA_PY="$MIA_PY" bash tests/e2e/run-smoke.sh "$WORK/mia"
else job smoke 0 "" "browser smoke" smoke_missing; fi
# T-1531: the node tests beside the browser scripts (tests/e2e/*.test.cjs: the post-deploy smoke's 5xx and speed-budget
# checks with a fake app on a local port, the browser-smoke policy); Playwright from the client's node_modules
e2e_node=("$WORK"/tests/e2e/*.test.cjs)
[ "${#e2e_node[@]}" -gt 0 ] && job e2enode 1 "" "e2e node tests (tests/e2e/*.test.cjs)" run "e2e node tests (tests/e2e/*.test.cjs)" "$WORK" env NODE_PATH="$CLIENT_NM" timeout 600 node --test "${e2e_node[@]}"
if [ "$UI_ON" = 1 ]; then job uiagg 0 "$ui_deps" "browser panels (e2e)" ui_aggregate "$ui_n"
else job uiagg 0 "" "browser panels (e2e)" echo "[SKIP] browser panels (e2e) — Playwright/Chromium not found ($PW_MOD)"; fi
# O-07: shell tests on temp trees (no root, no network, no machine changes).
for t in test-signal-engine-installer; do
  [ -f "$WORK/scripts/$t.sh" ] && job "$t" 1 "" "$t" run "$t" "$WORK" bash "scripts/$t.sh"
done
# T-1531: the Windows deploy scripts' behaviour tests (stubbed docker, temp folders; tests/ops checks only their wiring)
# ran in no gate. They run on Windows PowerShell through WSL interop, one after another, on this commit's deploy/,
# scripts/ and mia/config/ extracted to a Windows temp folder: run from \\wsl.localhost their $PSScriptRoot is
# provider-qualified and the scripts they start with -File refuse it ("The given path's format is not supported").
win_script_tests() {
  local ps="${GATE_POWERSHELL:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}" log="$LOGS/windows-script-tests.log"
  local f n=0 bad=0 want wtmp wdir=""
  if [ ! -x "$ps" ] || ! command -v wslpath >/dev/null 2>&1; then
    echo "[FAIL] Windows script tests — powershell.exe or wslpath not reachable ($ps): the gate needs WSL interop"; fail "windows-script-tests"; return 0
  fi
  wtmp="$("$ps" -NoProfile -NonInteractive -Command '[IO.Path]::GetTempPath()' </dev/null 2>/dev/null | tr -d '\r')"
  [ -n "$wtmp" ] && wdir="$(mktemp -d "$(wslpath -u "$wtmp")/mm-gate-ps.XXXXXX" 2>/dev/null)"
  # a one-commit git repo: Run-Docker.ps1 (Test-DeployImages) reads the commit id of the folder it runs from
  if [ -z "$wdir" ] || ! tar -C "$WORK" -cf - deploy scripts mia/config | tar -x -C "$wdir" \
     || ! { git -C "$wdir" init -q && git -C "$wdir" add -A \
            && git -C "$wdir" -c user.name=gate -c user.email=gate@localhost commit -qm "gate copy of $sha"; } >/dev/null 2>&1; then
    echo "[FAIL] Windows script tests — could not extract the commit to a Windows temp folder (${wtmp:-no TEMP})"; fail "windows-script-tests"
    [ -n "$wdir" ] && rm -rf "$wdir"; return 0
  fi
  : >"$log"
  # each script takes seconds; 300 s is a hang (24 Oct: a test waited on the machine-wide Run-Docker lock held by the
  # nightly snapshot), named in the log instead of a cut-off output with no verdict line
  local rc
  for f in "$wdir"/deploy/docker/tests/Test-*.ps1; do
    n=$((n + 1)); echo "== $(basename "$f")" >>"$log"
    timeout 300 "$ps" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$(wslpath -w "$f")" </dev/null >>"$log" 2>&1
    rc=$?
    if [ "$rc" != 0 ]; then
      bad=$((bad + 1))
      if [ "$rc" = 124 ]; then echo "TIMEOUT: $(basename "$f") still running after 300 s, stopped" >>"$log"; echo "  $(basename "$f") timed out (300 s)"
      else echo "  $(basename "$f") failed"; fi
    fi
  done
  rm -rf "$wdir"
  want=$(ls "$WORK"/deploy/docker/tests/Test-*.ps1 2>/dev/null | wc -l)
  if [ "$n" = 0 ] || [ "$n" != "$want" ]; then
    echo "[FAIL] Windows script tests — ran $n of the commit's $want deploy/docker/tests/Test-*.ps1"; fail "windows-script-tests"
  elif [ "$bad" = 0 ]; then echo "[PASS] Windows script tests — $n scripts passed"
  else echo "[FAIL] Windows script tests — $bad of $n scripts failed"; tail -25 "$log"; fail "windows-script-tests"; fi
}
job winps 1 "" "Windows script tests (deploy/docker/tests)" win_script_tests
# vitest is shorter than the build: they fill the slots after the long suites.
if [ "$WEB_ON" = 1 ]; then
  job vitest 1 "" "mia-client vitest" run "mia-client vitest" "$WEB_C" timeout 600 ./node_modules/.bin/vitest run
else job vitest 0 "" "mia-client vitest" printf '%s\n' "[SKIP] mia-client vitest — no node_modules at $CLIENT_NM" "[SKIP] client e2e — no node_modules at $CLIENT_NM"; fi

# The order of the failed-suite list in the final line (jobs not listed here follow in start order).
FAIL_ORDER=(orch adr8 insight mia1 mia2 mia3 mia4 server aiad vitest clientbuild cliente2e djs nodetest ops
            smoke uiagg test-signal-engine-installer)

# T-929: longest chains first (measured 17 Oct under gate load: orchestrator ~460 s of tests in 4 shards, desk-v2-ui ~210 s
# (T-883: now three parts of ~75-110 s),
# the next build then the client e2e ~200 s, mutation floor ~95 s x 2 slots, aiad ~90 s, desk-reramp ~45-70 s);
# everything else keeps its table order behind them. Same jobs, only the start order changes.
FIRST=(orch-plan ui-desk-v2-a-ui ui-desk-v2-b-ui ui-desk-v2-c-ui dockerimg clientbuild cliente2e
       $(seq -f 'orch-s%g' 1 "$GATE_ORCH_SHARDS") ops restart orch mutation aiad ui-desk-reramp-ui)
# T-1132 (owner 20 Oct: faster gate): 'ops' (~50 s) was last in the queue and waited ~205 s for a slot, so it sat on the
# critical path in front of the serial timing-sensitive phase (gate f4404c3e: 5m41s). It now starts right behind the
# orchestrator shards.
# The desk parts A and B hold the 1366 / 1920 cases, whose 4 ms render budget is a CPU-speed budget (T-883: the VM's
# clocks, wall and thread CPU alike, stretch a 2.6 ms render to 5-7 ms under the gate's load; it failed both attempts of
# a 17 Oct trial at load average 13). Two slots each keep a core free for them; the assertions are unchanged. Part C's
# layout-shift (CLS) checks no longer depend on load (T-883: the desk is shown only once its stylesheets have applied),
# so it takes one slot like the other browser scripts.
for _p in a b; do [ -n "${JS[ui-desk-v2-$_p-ui]:-}" ] && JW[ui-desk-v2-$_p-ui]=2; done
# CPU priority (T-929): the browser suites assert render time, layout shift (CLS) and timeouts on a real Chromium and
# failed under the extra parallel load (17 Oct trials: desk-v2-ui "render median 5 ms > 4", "CLS 0.18 across polls").
# The throughput-only jobs (the parallel-phase pytest runs and the informational mutation floor) therefore run at nice 10:
# they use every idle core but yield to the browser suites and to the live Docker stack. Commands and verdicts are
# unchanged; the TIMING files still run afterwards at normal priority with nothing else running.
JNICE[mutation]=10
declare -A _seen=(); _order=()
for id in "${FIRST[@]}" "${ORDER[@]}"; do
  [ -n "${JS[$id]:-}" ] && [ -z "${_seen[$id]:-}" ] && { _order+=("$id"); _seen[$id]=1; }
done
ORDER=("${_order[@]}")
# T-1406 (22 Oct, 6-CPU WSL: 10m20s, of which the orchestrator shards waited 155-341 s behind a client e2e that needed 3
# free slots while slots sat idle): the start order follows each job's longest remaining chain (its own seconds plus
# its longest chain of dependants), measured in the last gate ($GATE_CACHE/job-secs.txt; a job not measured counts
# GATE_EST_DEFAULT_S, 30 s, and ties keep the table order above). Only the start order changes: the same jobs run.
declare -A JE=() _bl=()
_jobsecs="${GATE_CACHE:+$GATE_CACHE/job-secs.txt}"
if [ -n "$_jobsecs" ] && [ -s "$_jobsecs" ]; then
  declare -A _shtot=()
  while read -r _s _id; do
    [[ "$_s" =~ ^[0-9]+$ ]] || continue
    if [[ "$_id" =~ ^(.+)-s[0-9]+$ ]] && [ -n "${SHARDED[${BASH_REMATCH[1]}]:-}" ]; then   # a shard: count its suite's total
      _shtot[${BASH_REMATCH[1]}]=$(( ${_shtot[${BASH_REMATCH[1]}]:-0} + _s ))
    elif [ -n "${JS[$_id]:-}" ]; then JE[$_id]="$_s"; fi
  done <"$_jobsecs"
  # a sharded suite's last total is shared by this run's shards (the shard count can change with the VM: 22 Oct, 4 -> 6
  # left shards 5 and 6 unmeasured, last in the order, and they started at 199 and 239 s)
  for _p in "${!_shtot[@]}"; do for _k in $(seq 1 "${SHARDED[$_p]}"); do JE[$_p-s$_k]=$(( _shtot[$_p] / SHARDED[$_p] )); done; done
fi
est_of() { if [ "${JW[$1]}" = 0 ]; then echo 0; else echo "${JE[$1]:-${GATE_EST_DEFAULT_S:-30}}"; fi; }
chain_of() {   # id -> its own estimate plus the longest chain of the jobs that wait for it (memoised in _bl)
  local id="$1" c best=0 v
  [ -n "${_bl[$id]:-}" ] && { echo "${_bl[$id]}"; return; }
  for c in "${ORDER[@]}"; do
    case " ${JD[$c]} " in *" $id "*) v="$(chain_of "$c")"; [ "$v" -gt "$best" ] && best="$v";; esac
  done
  _bl[$id]=$(( $(est_of "$id") + best )); echo "${_bl[$id]}"
}
mapfile -t ORDER < <(_k=0; for id in "${ORDER[@]}"; do _k=$((_k + 1)); printf '%s %s %s\n' "$(chain_of "$id")" "$_k" "$id"; done \
  | sort -k1,1nr -k2,2n | awk '{print $3}')

# ---------------------------------------------------------------- scheduler
used=0; running=0
# T-1561: a job's result is read into memory the moment it finishes (RDONE: it ran to its end and left its marker;
# RFAIL: the suite names it failed; RVERD: it printed a [PASS]/[FAIL]/[SKIP] line; RFAILLINE: it printed a [FAIL] line).
# The verdict uses only these, so a result file that vanishes, or never appears, is a failure, never a silent pass.
declare -A RDONE=() RFAIL=() RVERD=() RFAILLINE=()
start_job() {
  local id="$1"
  mkdir -p "$TMPS/$id"; : >"$RES/$id.failed"
  ( export TMPDIR="$TMPS/$id"; FAILED_FILE="$RES/$id.failed"; trap - EXIT INT TERM
    [ -n "${JNICE[$id]:-}" ] && renice -n "${JNICE[$id]}" -p "$BASHPID" >/dev/null 2>&1
    eval "${JC[$id]}"
    times >"$RES/$id.times"   # T-1406: the job's CPU seconds (its children's user + sys)
    echo ok >"$RES/$id.done" ) >"$RES/$id.out" 2>&1 &
  PIDJ[$!]="$id"; JS[$id]=running; JT0[$id]=$(date +%s); used=$((used + ${JW[$id]})); running=$((running + 1))
}
deps_done() { local d; for d in ${JD[$1]}; do [ "${JS[$d]:-done}" = done ] || return 1; done; return 0; }
read_result() {   # id suffix ("" for the job, 2 for its timing-sensitive phase): its marker, output and failed names
  local id="$1" x="$2" out n
  if [ "$(cat "$RES/$id.done$x" 2>/dev/null)" = ok ] && out="$(cat "$RES/$id.out$x" 2>/dev/null)" && [ -r "$RES/$id.failed$x" ]; then
    RDONE[$id${x:+#$x}]=1
    [ -n "$out" ] && printf '%s\n' "$out"
    grep -qE '^\[(PASS|FAIL|SKIP)\]' <<<"$out" && RVERD[$id]=1
    grep -q '^\[FAIL\]' <<<"$out" && RFAILLINE[$id]=1
    while IFS= read -r n; do [ -n "$n" ] && RFAIL[$id]="${RFAIL[$id]:-}$n"$'\n'; done <"$RES/$id.failed$x"
  else
    echo "[FAIL] ${JL[$id]:-$id} — no result (marker, output or failed list missing or unreadable in $RES)"
    RFAIL[$id]="${RFAIL[$id]:-}${id}-no-result"$'\n'
  fi
}
finish_job() {
  local id="$1"
  JS[$id]=done; JT1[$id]=$(date +%s); used=$((used - ${JW[$id]})); running=$((running - 1))
  read_result "$id" ""
}
cpu_of() {   # id -> CPU seconds of the job's processes (from `times`), or -
  awk 'NR == 2 { n = 0; for (i = 1; i <= 2; i++) { split($i, a, /[ms]/); n += a[1] * 60 + a[2] } printf "%d", n; f = 1 }
       END { if (!f) printf "-" }' "$RES/$1.times" 2>/dev/null || printf -- -
}
shadow_for() {   # need -> SHADOW (when the running jobs will have freed `need` slots) and EXTRA (slots left over then)
  local need="$1" free=$((GATE_JOBS - used)) e w pid id now; now=$(date +%s)
  SHADOW="$now"; EXTRA=0
  while read -r e w; do
    free=$((free + w)); SHADOW="$e"
    [ "$free" -ge "$need" ] && { EXTRA=$((free - need)); return 0; }
  done < <(for pid in "${!PIDJ[@]}"; do
             id="${PIDJ[$pid]}"
             # a job past (or without) its estimate is taken to end now: the reservation then protects the waiting job
             e=$(( ${JT0[$id]} + ${JE[$id]:-0} )); [ "$e" -le "$now" ] && e=$((now + 1))
             echo "$e ${JW[$id]}"
           done | sort -n)
  EXTRA=0
}
# T-1406: backfill. A job that does not fit no longer stops the queue (the old `break`, which left slots idle). Every
# job that must wait reserves its slots, in start order: one waiting for free slots from the time the running jobs (by
# their estimates) free enough of them, one waiting only for running dependencies (the orchestrator shards behind their
# 8 s collection, the client e2e behind the next build) from the time those end. A later job may then start only in
# slots no reservation needs (SPARE), or if its estimate plus a fifth ends before the first reservation (SHADOW). A job
# without an estimate only takes spare slots. A job waiting on a job that has not started reserves nothing yet.
deps_started() { local d s=0; for d in ${JD[$1]}; do [ "${JS[$d]:-done}" = pending ] && return 1; [ "${JS[$d]:-done}" = running ] && s=1; done; [ "$s" = 1 ]; }
deps_end() {     # id -> the latest expected end of its running dependencies (a job past its estimate: now + 1)
  local d e best=0 now; now=$(date +%s)
  for d in ${JD[$1]}; do
    [ "${JS[$d]:-done}" = running ] || continue
    e=$(( ${JT0[$d]} + ${JE[$d]:-0} )); [ "$e" -le "$now" ] && e=$((now + 1)); [ "$e" -gt "$best" ] && best="$e"
  done
  echo "$best"
}
while :; do
  _rsv=""; _now=$(date +%s)
  for id in "${ORDER[@]}"; do
    [ "${JS[$id]}" = pending ] || continue
    _w="${JW[$id]}"
    if ! deps_done "$id"; then
      [ "$_w" != 0 ] && deps_started "$id" || continue   # an aggregate (0 slots) reserves nothing
      _t="$(deps_end "$id")"
      if [ -z "$_rsv" ]; then _rsv="$id"; SHADOW="$_t"; SPARE=$((GATE_JOBS - used - _w))
      else [ "$_t" -lt "$SHADOW" ] && SHADOW="$_t"; SPARE=$((SPARE - _w)); fi
      continue
    fi
    if [ -z "$_rsv" ]; then
      if [ $((used + _w)) -le "$GATE_JOBS" ] || [ "$used" = 0 ]; then start_job "$id"; continue; fi
      _rsv="$id"; shadow_for "$_w"; SPARE="$EXTRA"; continue
    fi
    if [ $((used + _w)) -gt "$GATE_JOBS" ]; then SPARE=$((SPARE - _w)); continue; fi   # waits for slots: reserves them too
    if [ "$_w" -le "$SPARE" ]; then SPARE=$((SPARE - _w)); start_job "$id"
    elif [ -n "${JE[$id]:-}" ] && [ $(( _now + JE[$id] + JE[$id] / 5 )) -le "$SHADOW" ]; then start_job "$id"; fi
  done
  [ "$running" = 0 ] && break
  wait -n 2>/dev/null
  for pid in "${!PIDJ[@]}"; do
    kill -0 "$pid" 2>/dev/null && continue
    wait "$pid" 2>/dev/null; id="${PIDJ[$pid]}"; unset "PIDJ[$pid]"; finish_job "$id"
  done
done
T_PAR=$(date +%s)

# ---------------------------------------------------------------- serial timing-sensitive phase
declare -A TT=()
timing_lane() {   # ids...: each suite's timing files, one suite after the other, seconds to $RES/<id>.tt
  local id t0
  for id in "$@"; do
    t0=$(date +%s)
    : >"$RES/$id.failed2"
    ( export TMPDIR="$TMPS/$id"; FAILED_FILE="$RES/$id.failed2"; trap - EXIT INT TERM; eval "${SPLITCMD[$id]}"; split_verdict "${JL[$id]}"
      echo ok >"$RES/$id.done2" ) >"$RES/$id.out2" 2>&1
    echo $(( $(date +%s) - t0 )) >"$RES/$id.tt"
  done
}
# T-1253: outside market hours the orchestrator's timing files (8 files, ~65 s of tests) and the other suites' (5 files,
# ~6 s) run as two lanes at once: at most GATE_TIMING_JOBS + 1 pytest processes on an otherwise idle VM, still one
# process per file. In market hours one lane, as before. Verdicts print in the old order.
_tids=(); for id in "${ORDER[@]}"; do [ -n "${SPLIT[$id]:-}" ] && _tids+=("$id"); done
if [ "$GATE_MARKET_HOURS" = 1 ] || [ "${GATE_TIMING_LANES:-2}" = 1 ]; then timing_lane "${_tids[@]}"
else
  _big=(); _rest=(); for id in "${_tids[@]}"; do if [ -n "${SHARDED[$id]:-}" ]; then _big+=("$id"); else _rest+=("$id"); fi; done
  timing_lane "${_big[@]}" & _lane=$!
  timing_lane "${_rest[@]}"
  wait "$_lane"
fi
for id in "${_tids[@]}"; do TT[$id]="$(cat "$RES/$id.tt" 2>/dev/null || echo 0)"; read_result "$id" 2; done
T_END=$(date +%s)

# ---------------------------------------------------------------- wall times, verdict
# T-929: duration, start and end (seconds from the gate's start) of every job, longest first, then the critical path.
# T-1406: plus each job's CPU seconds (cpu well above secs x slots = the job needs more slots than it is given).
echo "Wall time per suite (s):   secs  start    end    cpu slots  suite"
for id in "${ORDER[@]}"; do
  if [ -n "${SHARDED[$id]:-}" ]; then   # a sharded suite: its span from collection to the last shard
    printf '%6d %6d %6d %6s %5s  %s%s\n' $(( ${JT1[$id]} - ${JT0[$id-plan]} + ${TT[$id]:-0} )) $(( ${JT0[$id-plan]} - T_START )) $(( ${JT1[$id]} - T_START )) \
      - - "${JL[$id]} (all ${SHARDED[$id]} shards)" "${TT[$id]:+ (incl. ${TT[$id]} s timing-sensitive phase)}"
    continue
  fi
  [ "${JW[$id]}" = 0 ] && continue
  printf '%6d %6d %6d %6s %5s  %s%s\n' $(( ${JT1[$id]} - ${JT0[$id]} + ${TT[$id]:-0} )) $(( ${JT0[$id]} - T_START )) $(( ${JT1[$id]} - T_START )) \
    "$(cpu_of "$id")" "${JW[$id]}" "${JL[$id]}" "${TT[$id]:+ (incl. ${TT[$id]} s timing-sensitive phase)}"
done | sort -rn
# T-1406: this run's seconds per job, for the next gate's start order only (never changes which tests run)
if [ -n "$_jobsecs" ] && mkdir -p "${_jobsecs%/*}" 2>/dev/null; then
  for id in "${ORDER[@]}"; do
    [ "${JW[$id]}" != 0 ] && [ -n "${JT0[$id]:-}" ] && [ -n "${JT1[$id]:-}" ] && echo "$(( ${JT1[$id]} - ${JT0[$id]} )) $id"
  done >"$_jobsecs.tmp" 2>/dev/null; [ -s "$_jobsecs.tmp" ] && mv -f "$_jobsecs.tmp" "$_jobsecs" 2>/dev/null
fi
crit=""; last=""; lt=-1
for id in "${ORDER[@]}"; do [ "${JT1[$id]:-0}" -ge "$lt" ] && { lt="${JT1[$id]:-0}"; last="$id"; }; done
id="$last"
while [ -n "$id" ]; do   # walk back through the dependency that finished last
  crit="${JL[$id]} $(( ${JT0[$id]} - T_START ))-$(( ${JT1[$id]} - T_START )) s${crit:+ -> $crit}"
  best=""; bt=-1
  for d in ${JD[$id]}; do [ "${JT1[$d]:-0}" -gt "$bt" ] && { bt="${JT1[$d]}"; best="$d"; }; done
  [ -z "$best" ] && bt="$T_START"
  [ $(( ${JT0[$id]} - bt )) -gt 2 ] && crit="[waited $(( ${JT0[$id]} - bt )) s for a free slot] $crit"
  id="$best"
done
echo "Critical path: $crit -> timing-sensitive phase $((T_PAR - T_START))-$((T_END - T_START)) s"
echo "Total wall time: $(( (T_END - T_START) / 60 ))m $(( (T_END - T_START) % 60 ))s (parallel phase $((T_PAR - T_START)) s, timing-sensitive phase $((T_END - T_PAR)) s, GATE_JOBS=$GATE_JOBS, orchestrator shards $GATE_ORCH_SHARDS)"

# ---------------------------------------------------------------- verdict
# T-1561: the gate fails CLOSED. Every registered job must have reported (its marker, output and failed list read when it
# finished; a split suite's timing-sensitive phase too); every suite (not its shards, plan, single desk scripts or the
# informational mutation floor) must have printed a [PASS]/[FAIL]/[SKIP] line; any [FAIL] line fails the gate even
# when no suite name was recorded for it; and the work dir must still exist.
failed=(); declare -A _fseen=(); _reported=0; _suites=0
for id in "${ORDER[@]}"; do
  [ -n "${RDONE[$id]:-}" ] && _reported=$((_reported + 1))
  [ -z "${RDONE[$id]:-}" ] && [ -z "${RFAIL[$id]:-}" ] && RFAIL[$id]="$id-no-result"$'\n'   # never finished (cannot happen; fail closed)
  if [ -n "${SPLIT[$id]:-}" ] && [ -z "${RDONE[$id#2]:-}" ]; then
    case "${RFAIL[$id]:-}" in *"$id-no-result"*) ;; *) RFAIL[$id]="${RFAIL[$id]:-}$id-timing-phase-no-result"$'\n' ;; esac
  fi
  if [ -n "${RFAILLINE[$id]:-}" ] && [ -z "${RFAIL[$id]:-}" ]; then RFAIL[$id]="$id-fail-line"$'\n'; fi
  case "$id" in *-plan|ui-*|mutation) continue ;; esac
  [[ "$id" =~ ^(.+)-s[0-9]+$ ]] && [ -n "${SHARDED[${BASH_REMATCH[1]}]:-}" ] && continue
  _suites=$((_suites + 1))
  if [ -z "${RVERD[$id]:-}" ]; then
    echo "[FAIL] ${JL[$id]} — printed no [PASS]/[FAIL]/[SKIP] line"; RFAIL[$id]="${RFAIL[$id]:-}$id-no-verdict"$'\n'
  fi
done
for id in "${FAIL_ORDER[@]}" "${ORDER[@]}"; do
  [ -n "${_fseen[$id]:-}" ] && continue; _fseen[$id]=1
  while IFS= read -r n; do [ -n "$n" ] && failed+=("$n"); done <<<"${RFAIL[$id]:-}"
done
if [ ! -d "$RES" ]; then echo "[FAIL] gate work dir $ROOT vanished during the run"; failed+=("work-dir-vanished"); fi
# (the snapshot is mandatory above: no snapshot = exit 2; only the tests' tail harness runs this verdict without one)
if [ -n "${SHARED_GITCFG_SNAPSHOT:-}" ] && ! _gitcfg="$(python3 "$REPO/scripts/git_env.py" verify "$REPO" "$SHARED_GITCFG_SNAPSHOT")"; then
  echo "[FAIL] shared git config — $_gitcfg"; failed+=("shared-git-config")
fi
echo "Jobs reported: $_reported of ${#ORDER[@]} registered ($_suites suites)"
# T-1531: a run that registered no suite at all is a failure too (an area whose jobs all went missing)
if [ "$_suites" = 0 ]; then echo "[FAIL] no suite was registered"; failed+=("no-suites"); fi
if [ "${GATE_AREA:-all}" != all ]; then   # a subset is never a release gate: its own final line, same fail-closed rules
  if [ "${#failed[@]}" -eq 0 ] && [ "$_reported" = "${#ORDER[@]}" ]; then
    echo "GATE AREA $GATE_AREA PASSED for $sha ($_suites suites of the $GATE_AREA area only; not a release gate)"
    exit 0
  fi
  echo "GATE AREA $GATE_AREA FAILED for $sha: ${failed[*]}"
  exit 1
fi
if [ "${#failed[@]}" -eq 0 ] && [ "$_reported" = "${#ORDER[@]}" ]; then
  echo "RELEASE GATE PASSED for $sha — safe to push develop and main."
  exit 0
fi
echo "RELEASE GATE FAILED for $sha: ${failed[*]} — do not push."
exit 1
