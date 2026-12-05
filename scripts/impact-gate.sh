#!/usr/bin/env bash
# T-2123 (owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes; industry standard"): the ONE
# release gate. It tests what a deploy of <commit> changes against what runs live, on a git archive of the exact commit:
#   1. the guard manifest (tests/guards.txt through scripts/guards.sh: the architecture lane, settings registry, the
#      repo-walking guards) - always; T-2312: the first job of the queue, beside the steps below; a failure fails the
#      gate; a tree whose guards passed before (same branch record) is not checked twice
#   2. the syntax of every changed file (scripts/syntax-check.sh)
#   3. the change-impact selection (scripts/hotfix_plan.py impact): the Python tests that reach a changed file through
#      the import graph (or name it), the vitest files a web change reaches, the Desk's node tests, the PowerShell stubbed
#      tests, plus tests/impact-always.txt (safety always; integrity on a schema change; collector continuity when
#      capture code changed). A changed file no test reaches runs its whole area suite.
#   4. T-2307 (owner 29 Oct 2026): on a change to what the browser draws (the plan's PLAYWRIGHT line), the Playwright
#      browser set (BROWSER_SET of core/web/playwright.config.ts, every backend mocked) on a next build of its own copy
#      of the client (scripts/client-e2e.sh); one job beside the others. Owner, 11 Nov 2026: off through deploy/ops.conf
#      PLAYWRIGHT_OFF_UNTIL (one line says so); from the next day it runs again by itself.
#   5. T-3643 (15 Nov 2026: a TypeScript error passed while the browser set was off and broke the deploy's next build):
#      on any client change (the plan's TYPECHECK line) the type check of next build on its own (scripts/web-typecheck.cjs),
#      one job beside the others, whatever PLAYWRIGHT_OFF_UNTIL says.
#   6. T-3796 (17 Nov 2026: a CSS module selector with no local class broke the deploy's next build the same way): on the
#      same TYPECHECK line, every stylesheet through next build's own CSS pipeline (scripts/web-csscheck.cjs, ~1 s).
# Not here (the nightly full suite runs it off-market as a report, `scripts/mm.ps1 nightly`): everything else of the
# full gate; the deploy builds every image before it replaces anything.
#
#   bash scripts/impact-gate.sh <commit> [--base <commit>] [--changed <file>]
#        base: what runs live (local-data/deploy-smoke/last-good.txt), else origin/main, else <commit>~1.
#        --changed <file>: the changed paths from that file instead of the diff (a dry run of the selection; tests and
#        the wall-time measurement use it).
# Ends "RELEASE GATE PASSED for <sha8> (change-impact ...)" (exit 0) or "RELEASE GATE FAILED for <sha8>: ..." (exit 1);
# exit 2 = setup. scripts/run-gate.sh runs it (lock, evidence in local-data/gate-logs/<sha8>, the deploy reads it).
# In the change freeze it runs at low CPU and I/O priority with few processes (the live stack keeps its cores).
set -uo pipefail
# owner 29 Oct 2026 (heat: 98 % memory, 85 C): every gate process runs at nice 10 or lower priority (children inherit)
if [ "$(nice 2>/dev/null || echo 10)" -lt 10 ] && [ -z "${MM_GATE_NICED:-}" ]; then
  export MM_GATE_NICED=1; exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"
fi
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMIT="${1:-HEAD}"; [ "$#" -gt 0 ] && shift
BASE_IN=""; CHANGED_IN=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --base) BASE_IN="${2:-}"; shift 2 ;;
    --changed) CHANGED_IN="${2:-}"; shift 2 ;;
    *) echo "impact-gate.sh: unknown argument '$1'"; exit 2 ;;
  esac
done
export PATH="/opt/node/bin:$PATH"
CORE_PY="${CORE_PY:-/opt/marketmind/mia/.venv/bin/python}"
AI_PY="${AI_PY:-$( [ -x /var/tmp/aiad-test/bin/python ] && echo /var/tmp/aiad-test/bin/python || echo /opt/marketmind/aiad/.venv/bin/python)}"
CLIENT_NM="${CLIENT_NM:-}"   # T-2290: an override only; nm_for resolves the lock's install
export SIGNAL_ENGINE_REQUIRE_STACK=1   # T-867: the signal-engine tests fail (not skip) without their stack
# T-4049: IMPACT_GIT_REPO = the checkout whose git and last-good.txt to use (scripts/impact-precheck.sh runs this script
# from a worktree's copy; the worktree's commits and the live record are the main checkout's); default this checkout
RUNNER="$REPO"   # this script's own checkout: its per-test time limit plugin (below) also runs an older commit's tests
REPO="${IMPACT_GIT_REPO:-$REPO}"
G=(git -c safe.directory='*' -C "$REPO")
T0=$(date +%s)
SHA="$("${G[@]}" rev-parse --verify --quiet "$COMMIT^{commit}")" || { echo "impact-gate.sh: unknown commit $COMMIT"; exit 2; }
sha8="${SHA:0:8}"
if [ -n "$BASE_IN" ]; then BASE="$("${G[@]}" rev-parse --verify --quiet "$BASE_IN^{commit}")" || { echo "impact-gate.sh: unknown base $BASE_IN"; exit 2; }
else
  live="$(tr -d '\r\n' <"$REPO/local-data/deploy-smoke/last-good.txt" 2>/dev/null)"
  BASE="$("${G[@]}" rev-parse --verify --quiet "${live:-none}^{commit}" 2>/dev/null \
          || "${G[@]}" rev-parse --verify --quiet origin/main 2>/dev/null || "${G[@]}" rev-parse "$SHA~1")"
fi
# T-2628: a temp dir below scripts/heavy-run.sh's HEAVY_TMP_MIN_FREE_MB stops the gate at once with one plain line (a
# full /dev/shm made a guard test time out with no reason, T-2614); every temp file of the run (syntax check, plan,
# jobs) goes under its own work dirs, which go on exit, also when the gate is stopped.
# Owner, 11 Nov 2026 (the Docker engine failed with ~1 GB free in the WSL VM; /dev/shm is RAM): the commit's copy, the
# plan and the job logs go to disk (IMPACT_WORK_BASE, default /var/tmp); only the tests' small temp files stay in RAM
# (TMPDIR, /dev/shm from run-gate.sh). Measured 11 Nov, 922 tests: copy on disk +17 % cold, temp on disk +20 %.
WB="${IMPACT_WORK_BASE:-/var/tmp}"; mkdir -p "$WB" 2>/dev/null
for base in "${TMPDIR:-/dev/shm}" "$WB"; do
  space="$(source "$REPO/scripts/heavy-run.sh" && heavy_tmp_space "$base" impact-gate.sh)" \
    || { echo "$space"; echo "RELEASE GATE FAILED for $sha8: no temp space — do not deploy."; exit 2; }
done
W="$(mktemp -d "$WB/impact-gate.XXXXXX")" || { echo "impact-gate.sh: no work dir"; exit 2; }
WT="$(mktemp -d "${TMPDIR:-/dev/shm}/impact-gate-tmp.XXXXXX")" || { rm -rf "$W"; echo "impact-gate.sh: no temp dir"; exit 2; }
kill_tree() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do kill_tree "$p"; kill -TERM "$p" 2>/dev/null; done; }
retain_details() {
  [ -n "${MM_IMPACT_DETAIL_DIR:-}" ] && [ -d "$W/res" ] || return 0
  local dest
  mkdir -p "$MM_IMPACT_DETAIL_DIR" || return 1
  dest="$(mktemp -d "$MM_IMPACT_DETAIL_DIR/run.XXXXXX")" || return 1
  # Retain text diagnostics and per-task timings, without copying browser traces or build artifacts.
  (cd "$W/res" && find . -maxdepth 2 -type f \( -name '*.log' -o -name '*.secs' -o -name '*.rc' \) \
    -exec cp --parents -t "$dest" {} +) || return 1
  echo "Task details kept in $dest"
}
trap 'kill_tree $$; retain_details || echo "WARN: could not retain all task details"; rm -rf "$W" "$WT"' EXIT
trap 'exit 130' INT; trap 'exit 143' TERM HUP
S="$W/src"; mkdir -p "$S" "$W/res"
export TMPDIR="$WT"
"${G[@]}" archive "$SHA" | tar -x -C "$S" || { echo "impact-gate.sh: git archive failed"; exit 2; }
if [ -n "$CHANGED_IN" ]; then cp "$CHANGED_IN" "$W/changed.txt" && : >"$W/diff.txt"
else
  "${G[@]}" diff --name-only "$BASE" "$SHA" >"$W/changed.txt"
  "${G[@]}" diff "$BASE" "$SHA" >"$W/diff.txt"
fi
# the change freeze (one rule, scripts/market_hours_guard.py): low priority and few processes beside the live stack
IN_SESSION=0; python3 "$S/scripts/market_hours_guard.py" --held && IN_SESSION=1
LOW=(); JOBS="${IMPACT_JOBS:-}"
if [ "$IN_SESSION" = 1 ]; then
  LOW=(nice -n 15); command -v ionice >/dev/null 2>&1 && LOW+=(ionice -c 3)
  [ -n "$JOBS" ] || JOBS="$(source "$S/scripts/heavy-run.sh" && heavy_freeze_jobs)"   # T-2384: the real CPU count
else
  LOW=()   # already at nice 10 (the top of this script)
  [ -n "$JOBS" ] || JOBS="$(source "$S/scripts/heavy-run.sh" && heavy_gate_jobs $(( $(nproc 2>/dev/null || echo 8) * 3 / 4 )))"
fi
# owner 29 Oct 2026 (heat): never more processes than half the CPUs, whatever the setting
JOBS="$(source "$S/scripts/heavy-run.sh" && heavy_cpu_cap "$JOBS")"
echo "Change-impact gate for $sha8 against ${BASE:0:8} (what runs live): $(grep -c . "$W/changed.txt") changed file(s), $JOBS processes$([ "$IN_SESSION" = 1 ] && echo ', in the change freeze: low priority')"
failed=()

# ---- the job queue: at most $JOBS processes; each job leaves <id>.rc and <id>.log
declare -A LABEL=()
n_jobs=0
queue() {   # id label dir command...
  local id="$1" label="$2" dir="$3"; shift 3
  LABEL[$id]="$label"; n_jobs=$((n_jobs + 1))
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n 2>/dev/null || true; done
  # 17 Nov 2026: each job has its OWN temp root (pytest-of-<user>/pytest-N lives in it). With one shared root, a
  # shard's end-of-session temp clean-up (pytest.ini tmp_path_retention_*) could remove a folder another shard's test
  # was still using (gate 43d8c27b: a backtest test's MIA_BACKTEST_DATA_DIR=tmp_path was gone -> SystemExit 2).
  mkdir -p "$WT/$id"
  ( t0=$(date +%s); cd "$dir" && TMPDIR="$WT/$id" PYTHONDONTWRITEBYTECODE=1 "${LOW[@]}" "$@"; rc=$?
    echo $(( $(date +%s) - t0 )) >"$W/res/$id.secs"; exit "$rc" ) >"$W/res/$id.log" 2>&1 </dev/null \
    && echo 0 >"$W/res/$id.rc" || echo $? >"$W/res/$id.rc" &
}
# ---- end of the job queue
# 1. the guard manifest (T-2104: with the branch record, read here because the archive has no history). T-2312 (T-2308
# review: guards ran alone first, ~95 s of CPU over 6 processes, and again on the develop push): it starts here as the
# first job of the queue and runs beside the syntax check, the plan and the tests (half the processes, at least 2); its
# result counts like every job's, so a guard failure still fails the gate (fail closed: no result file = FAIL). The same
# tree with the same branch record is checked once (scripts/guards.sh GUARDS_TREE_KEY: a stamp of its last pass).
# T-2630 (gate 2e40b442: 50 s, set by the guards' half of the processes while every other job took 1-3 s): the guards'
# process count is decided once the selection is known. They start at once and, after their collection, read
# GUARDS_JOBS_FILE: all $JOBS when the selection's estimated seconds fit in one shard (SHARD_TARGET), the split (half the
# processes, at least 2) otherwise; no file in time = the split (scripts/guards.sh).
GUARDS_SPLIT=$(( JOBS / 2 > 2 ? JOBS / 2 : 2 ))
"$CORE_PY" "$S/scripts/arch_docs_check.py" record --repo "$REPO" --commit "$SHA" --out "$W/arch-docs.json" >/dev/null 2>&1 \
  || echo "[INFO] no architecture docs record (guards.sh has no branch record to check)"
TREE="$("${G[@]}" rev-parse "$SHA^{tree}")"
GKEY="$(source "$S/scripts/heavy-run.sh" && heavy_guards_key "$TREE" "$W/arch-docs.json")"
FAST="$(source "$S/scripts/heavy-run.sh" && heavy_release_fast)" && echo "$FAST"
queue guards "guards — tests/guards.txt" "$S" env CORE_PY="$CORE_PY" GUARDS_JOBS="$GUARDS_SPLIT" \
  GUARDS_JOBS_FILE="$W/guards-jobs" GUARDS_TREE_KEY="$GKEY" MM_ARCH_DIFF="$([ -s "$W/arch-docs.json" ] && echo "$W/arch-docs.json")" \
  bash "$S/scripts/guards.sh" "$S" "$sha8"
# 2. syntax of the changed files
CORE_PY="$CORE_PY" bash "$S/scripts/syntax-check.sh" "$S" "$W/changed.txt" || failed+=(syntax)
# 3. the selection
# Pipeline 17 Nov 2026: each module's imports are kept by content in the gate cache (hotfix_plan.py --cache), so only
# the files that changed are parsed again (the plan took 16-22 s on fc2185c7, 4 s with the cache, the same plan)
GATE_CACHE="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"
mkdir -p "$GATE_CACHE" 2>/dev/null || true
if ! "$CORE_PY" "$S/scripts/hotfix_plan.py" impact --root "$S" --changed "$W/changed.txt" --diff "$W/diff.txt" --cache "$GATE_CACHE/impact-imports.json" >"$W/plan.txt" 2>&1; then
  cat "$W/plan.txt"; echo "RELEASE GATE FAILED for $sha8: the change-impact plan failed — do not deploy."; exit 1
fi
cp "$W/plan.txt" "${IMPACT_PLAN_OUT:-/dev/null}" 2>/dev/null || true
get() { awk -F'\t' -v k="$1" '$1 == k {print $2}' "$W/plan.txt"; }
# owner, 11 Nov 2026 (deploy/ops.conf PLAYWRIGHT_OFF_UNTIL, one reader: scripts/heavy-run.sh heavy_playwright_off): until
# that date the browser set and its next build never run; the gate prints the one line saying so, and when the plan
# selected the set its verdict names it as not run
if PW_OFF="$(source "$S/scripts/heavy-run.sh" && heavy_playwright_off)"; then
  echo "$PW_OFF"
  if [ -n "$(get PLAYWRIGHT)" ]; then
    { printf 'SKIPPED\tthe Playwright browser set and its next build (off until %s inclusive; %s)\n' \
        "$(source "$S/scripts/heavy-run.sh" && heavy__conf PLAYWRIGHT_OFF_UNTIL "")" \
        "$(source "$S/scripts/heavy-run.sh" && heavy__conf PLAYWRIGHT_OFF_WHY "the owner's decision")"
      awk -F'\t' -v OFS='\t' '$1 == "PLAYWRIGHT" { $2 = "" } { print }' "$W/plan.txt"; } >"$W/plan.pw" && mv "$W/plan.pw" "$W/plan.txt"
  fi
fi
echo "Areas: $(get AREAS); always-run: $(get ALWAYS)"
while IFS= read -r why; do [ -n "$why" ] && echo "  whole suite: $why"; done < <(get FULL)

# T-4049 (17 Nov 2026: a broker chart test hung 16 minutes): every test has one time limit (scripts/pytest_plugins/
# mm_test_timeout.py, heavy_test_timeout); a hung test fails by name ("TIMEOUT: <test> ran over <n> s")
TEST_TIMEOUT_S="$(source "$RUNNER/scripts/heavy-run.sh" && heavy_test_timeout)"
echo "Per-test time limit: ${TEST_TIMEOUT_S} s for pytest (scripts/pytest_plugins/mm_test_timeout.py); Vitest: testTimeout of core/web/vitest.config.js"
pycmd() {   # run dir -> CMD: the pytest command of that suite, as the full gate runs it
  local limit="${TEST_TIMEOUT_S:-0}" plug="${RUNNER:-}/scripts/pytest_plugins"
  case "$1" in
    ai) CMD=(env "PYTHONPATH=$S/ai/src" "$AI_PY" -m pytest -q -p no:cacheprovider) ;;
    *) CMD=("$CORE_PY" -m pytest -q -p no:cacheprovider) ;;
  esac
  if [ "$limit" != 0 ] && [ -f "$plug/mm_test_timeout.py" ]; then   # (a planner test that sets no limit: none)
    [ "$1" = ai ] && CMD=(env "PYTHONPATH=$S/ai/src:$plug" "${CMD[@]:2}") || CMD=(env "PYTHONPATH=$plug${PYTHONPATH:+:$PYTHONPATH}" "${CMD[@]}")
    CMD=(env "MM_TEST_TIMEOUT_S=$limit" "${CMD[@]}" -p mm_test_timeout)
  fi
  # T-2631 (as release-gate.sh, T-2379): the root pytest.ini made the repository root pytest's rootdir, so the junit
  # names were 'core.ideas.tests...' and never matched the plan's 'ideas/tests/...': the core suites' seconds were never
  # recorded. --rootdir keeps the names relative to the folder the suite runs in (the ini file is still the root one).
  CMD+=(--rootdir "$S/$1")
}
# T-2310 (T-2308 review: one shard at 115-151 s beside a ~40 s median; the weights knew only 71 orchestrator files):
# every job is first described (estimate, id, label, dir, command), then queued heaviest first. Python suites are planned
# on the committed seed + this machine's per-file AND per-test seconds of every suite (durations-impact-<dir>.json,
# written from each run's junit xml below); a suite gets more shards (up to $JOBS) when its estimate needs them, and a
# file heavier than SPLIT_OVER seconds (and one shard's share) is split by test from its own collection (every
# collected test exactly once). Vitest / node / PowerShell jobs are estimated from their last wall time.
SPLIT_OVER="${IMPACT_SPLIT_OVER:-30}"; SHARD_TARGET="${IMPACT_SHARD_TARGET:-30}"
JOBS_DUR="$GATE_CACHE/durations-impact-jobs.json"
SPEC_EST=(); SPEC_ID=(); SPEC_LABEL=(); SPEC_DIR=()
spec() {   # estimate id label dir command...
  local n=${#SPEC_ID[@]}
  SPEC_EST[n]="$1"; SPEC_ID[n]="$2"; SPEC_LABEL[n]="$3"; SPEC_DIR[n]="$4"; shift 4
  declare -ga "SPEC_CMD_$n=()"; local -n _c="SPEC_CMD_$n"; _c=("$@")
}
queue_spec() { local -n _c="SPEC_CMD_$1"; queue "${SPEC_ID[$1]}" "${SPEC_LABEL[$1]}" "${SPEC_DIR[$1]}" "${_c[@]}"; }
queue_heaviest_first() {
  local i
  for i in $(for i in "${!SPEC_ID[@]}"; do echo "${SPEC_EST[$i]:-0} $i"; done | sort -k1,1gr -k2,2n | awk '{print $2}'); do
    queue_spec "$i"
  done
  SPEC_EST=(); SPEC_ID=(); SPEC_LABEL=(); SPEC_DIR=()
}
job_est() {   # key default -> the last recorded wall seconds of that job kind
  "$CORE_PY" -c 'import json,sys
try: print(float(json.load(open(sys.argv[1]))["files"][sys.argv[2]]))
except Exception: print(sys.argv[3])' "$JOBS_DUR" "$1" "$2" 2>/dev/null || echo "$2"
}
selection_estimate() {   # -> the estimated seconds of every job the plan selected (not the guards), from the planner's
  # own estimates: the per-file seconds of each Python suite (seed + this machine's), the last wall time of the others
  local key run_dir files total=0 vit
  while IFS=$'\t' read -r key run_dir files; do
    case "$key" in PYTEST|TIMING) [ -n "$files" ] || continue ;; *) continue ;; esac
    printf '%s\n' $files >"$W/est.files"
    "$CORE_PY" "$S/scripts/gate_shards.py" plan --files "$W/est.files" --shards 1 --out-prefix "$W/est.part" \
      --loads "$W/est.loads" --weights "$S/scripts/gate-shard-weights.json" --weights "$GATE_CACHE/durations-orch.json" \
      --weights "$GATE_CACHE/durations-impact-${run_dir//\//_}.json" >/dev/null 2>&1 || { echo unknown; return; }
    total="$(awk -v a="$total" -v b="$(head -1 "$W/est.loads")" 'BEGIN { print a + b }')"
  done <"$W/plan.txt"
  rm -f "$W/est."*
  vit="$(get VITEST)"
  if [ "$vit" = ALL ]; then total="$(awk -v a="$total" -v b="$(job_est vitest-all 120)" 'BEGIN { print a + b }')"
  elif [ -n "$vit" ]; then total="$(awk -v a="$total" -v b="$(job_est vitest 20)" 'BEGIN { print a + b }')"; fi
  [ -z "$(get NODE)" ] || total="$(awk -v a="$total" -v b="$(job_est node 10)" 'BEGIN { print a + b }')"
  [ -z "$(get PS)" ] || total="$(awk -v a="$total" -v b="$(job_est winps 30)" 'BEGIN { print a + b }')"
  [ -z "$(get PLAYWRIGHT)" ] || total="$(awk -v a="$total" -v b="$(job_est browser 180)" 'BEGIN { print a + b }')"
  [ -z "$(get TYPECHECK)" ] || total="$(awk -v a="$total" -v b="$(job_est tsc 15)" 'BEGIN { print a + b }')"
  echo "$total"
}
guards_jobs_for() {   # estimate -> the guards' processes: all $JOBS when the rest fits in one shard, else the split
  awk -v e="$1" -v t="$SHARD_TARGET" 'BEGIN { exit !(e ~ /^[0-9.]+$/ && e + 0 <= t + 0) }' && echo "$JOBS" || echo "$GUARDS_SPLIT"
}
REC=()   # "<prefix>|<shards>|<cache>|<xml glob prefix>" per planned Python suite, for the durations after the run
plan_suite() {   # k run_dir list-file kind(par|tim) ask-shards
  local k="$1" run_dir="$2" list="$3" kind="$4" ask="$5" slug durf p n est
  slug="${run_dir//\//_}"; durf="$GATE_CACHE/durations-impact-$slug.json"
  pycmd "$run_dir"
  local max="$JOBS"; [ "$kind" = tim ] && max=1
  TMPDIR="$WT" "${LOW[@]}" "$CORE_PY" "$S/scripts/gate_shards.py" plan --files "$list" --shards "$ask" --out-prefix "$W/$kind$k.part" \
    --max-shards "$max" --target-seconds "$SHARD_TARGET" --split-over "$([ "$kind" = tim ] && echo 0 || echo "$SPLIT_OVER")" \
    --collect-cwd "$S/$run_dir" --loads "$W/$kind$k.loads" \
    --weights "$S/scripts/gate-shard-weights.json" --weights "$GATE_CACHE/durations-orch.json" --weights "$durf" \
    -- "${CMD[@]}" >/dev/null 2>&1 \
    || { rm -f "$W/$kind$k.part."* "$W/$kind$k.loads"; for ((p = 0; p < ask; p++)); do awk -v p="$p" -v n="$ask" '(NR - 1) % n == p' "$list" >"$W/$kind$k.part.$((p + 1))"; done; }
  n=$(ls "$W/$kind$k.part."[0-9]* 2>/dev/null | wc -l)
  REC+=("$W/$kind$k.part|$n|$durf|$W/res/$kind$k-")
  for ((p = 1; p <= n; p++)); do
    mapfile -t part <"$W/$kind$k.part.$p"; [ "${#part[@]}" -gt 0 ] || continue
    est="$(sed -n "${p}p" "$W/$kind$k.loads" 2>/dev/null)"
    local nf; nf=$(printf '%s\n' "${part[@]}" | cut -d: -f1 | sort -u | wc -l)
    if [ "$kind" = tim ]; then
      spec "${est:-0}" "$kind$k-$p" "pytest $run_dir $(basename "${part[0]%%::*}") (timing)" "$S/$run_dir" "${CMD[@]}" --junitxml "$W/res/$kind$k-$p.xml" "${part[@]}"
    else
      spec "${est:-0}" "$kind$k-$p" "pytest $run_dir (part $p/$n, $nf files$([ "$nf" != "${#part[@]}" ] && echo ", ${#part[@]} items"))" "$S/$run_dir" "${CMD[@]}" --junitxml "$W/res/$kind$k-$p.xml" "${part[@]}"
    fi
  done
}
# ---- end of the planner (the functions above; the run starts here)
sel_est="$(selection_estimate)"; gj="$(guards_jobs_for "$sel_est")"
echo "$gj" >"$W/guards-jobs.tmp" && mv "$W/guards-jobs.tmp" "$W/guards-jobs"
echo "Guards: $gj processes (the selection's estimate: ${sel_est} s; one shard: ${SHARD_TARGET} s)"
k=0
while IFS=$'\t' read -r key run_dir files; do
  [ "$key" = PYTEST ] && [ -n "$files" ] || continue
  read -r -a F <<<"$files"
  shards=$(( (${#F[@]} + 9) / 10 )); [ "$shards" -gt "$JOBS" ] && shards="$JOBS"; [ "$shards" -lt 1 ] && shards=1
  k=$((k + 1)); printf '%s\n' "${F[@]}" >"$W/py$k.txt"
  plan_suite "$k" "$run_dir" "$W/py$k.txt" py "$shards"
done <"$W/plan.txt"
vit="$(get VITEST)"; node_t="$(get NODE)"; ps_t="$(get PS)"; pw="$(get PLAYWRIGHT)"; tc="$(get TYPECHECK)"
if [ -n "$vit" ] || [ -n "$pw" ] || [ -n "$tc" ]; then
  [ -f "$S/scripts/nm-cache.sh" ] && { . "$S/scripts/nm-cache.sh"; CLIENT_NM="$(nm_for "$S/core/web" "$CLIENT_NM")"; }
  mkdir -p "$S/core/web/node_modules"
  [ -n "$CLIENT_NM" ] && for e in "$CLIENT_NM"/* "$CLIENT_NM"/.bin; do [ -e "$S/core/web/node_modules/$(basename "$e")" ] || ln -sn "$e" "$S/core/web/node_modules/$(basename "$e")"; done
fi
if [ -n "$pw" ]; then
  # T-2307: the browser set on its own copy of the client (the next build writes .next, tsconfig.json and next-env.d.ts in
  # place while the Vitest and guard jobs walk $S), laid out as in the repository (the Desk fixture is the root's
  # tests/e2e/desk-fixture.cjs, the UI tokens core/config/ui); its node_modules are the links made above
  P="$W/browser"; mkdir -p "$P/core" "$W/res/browser"
  cp -a "$S/core/web" "$P/core/web" && ln -s "$S/core/config" "$P/core/config" && ln -s "$S/tests" "$P/tests" \
    || { echo "RELEASE GATE FAILED for $sha8: no copy of the client for the browser set — do not deploy."; exit 2; }
  spec "$(job_est browser 180)" browser "client browser set (Playwright: BROWSER_SET of $pw)" "$P/core/web" \
    bash -c 'NEXT_TELEMETRY_DISABLED=1 AI_PORT=9 ORCHESTRATOR_PORT=9 TRACKER_PORT=9 timeout 900 ./node_modules/.bin/next build >"$1/next-build.log" 2>&1 \
      || { echo "[FAIL] next build of the browser set"; tail -30 "$1/next-build.log"; exit 1; }
      CLIENT_E2E_LOGDIR="$1" PW_WORKERS="$2" bash "$3" "$PWD" && exit 0
      grep -hE "^\s+[0-9]+\) |✘|Error:" "$1"/client-e2e*.log 2>/dev/null | head -60; exit 1' \
    _ "$W/res/browser" "$([ "$IN_SESSION" = 1 ] && echo 2 || echo 4)" "$S/scripts/client-e2e.sh"
fi
# T-3643: the type check of next build (no emit, no .tsbuildinfo: it only reads $S/core/web), never behind the browser set
[ -z "$tc" ] || spec "$(job_est tsc 15)" tsc "web type check (TypeScript of next build, $tc)" "$S/core/web"   timeout 300 node "$S/scripts/web-typecheck.cjs" .
# T-3796: the stylesheets through next build's own CSS pipeline (PostCSS + CSS modules in pure mode; ~1 s, reads only)
[ -z "$tc" ] || spec 2 css "web CSS check (stylesheets as next build compiles them)" "$S/core/web"   timeout 120 node "$S/scripts/web-csscheck.cjs" .
if [ -n "$vit" ]; then
  if [ "$vit" = ALL ]; then spec "$(job_est vitest-all 120)" vitest "mia-client vitest (all files)" "$S/core/web" timeout 600 ./node_modules/.bin/vitest run
  else read -r -a V <<<"$vit"; spec "$(job_est vitest 20)" vitest "mia-client vitest (${#V[@]} files)" "$S/core/web" timeout 300 ./node_modules/.bin/vitest run "${V[@]#core/web/}"; fi
fi
if [ -n "$node_t" ]; then read -r -a N <<<"$node_t"; spec "$(job_est node 10)" node "desk node tests (${#N[@]} files)" "$S/core" node --test "${N[@]#core/}"; fi
if [ -n "$ps_t" ]; then read -r -a P <<<"$ps_t"; spec "$(job_est winps 30)" winps "Windows script tests (${#P[@]})" "$S" bash "$S/scripts/win-script-tests.sh" "$S" "$W/res/winps.detail.log" "${P[@]}"; fi
# Pipeline 17 Nov 2026: the phase seconds, so the next change to the gate is measured against its own log
P0=$(date +%s); echo "Set-up before the test jobs: $(( P0 - T0 )) s (copy, plan, shard plan; the guards already run)"
queue_heaviest_first
wait
P1=$(date +%s); echo "Parallel phase: $(( P1 - P0 )) s"
# the timing-marked files (T-1709), one process each, after the parallel phase (4 at a time off-market, 1 in session),
# heaviest first as well
TJOBS=4; [ "$IN_SESSION" = 1 ] && TJOBS=1
[ "$TJOBS" -gt "$JOBS" ] && TJOBS="$JOBS"
JOBS="$TJOBS"
while IFS=$'\t' read -r key run_dir files; do
  [ "$key" = TIMING ] && [ -n "$files" ] || continue
  for f in $files; do k=$((k + 1)); echo "$f" >"$W/tim$k.txt"; plan_suite "$k" "$run_dir" "$W/tim$k.txt" tim 1; done
done <"$W/plan.txt"
queue_heaviest_first
wait
echo "Timing phase (one process per timing file): $(( $(date +%s) - P1 )) s"
# T-2310: this run's seconds for the next plan - per file and per test of every Python suite, wall time of the others
for r in "${REC[@]}"; do
  IFS='|' read -r prefix n durf xmls <<<"$r"
  compgen -G "${xmls}*.xml" >/dev/null || continue
  "$CORE_PY" "$S/scripts/gate_shards.py" durations --cache "$durf" --files-prefix "$prefix" --shards "$n" "${xmls}"*.xml >/dev/null 2>&1 || true
done
for id in vitest node winps browser tsc; do
  [ -s "$W/res/$id.secs" ] && [ "$(cat "$W/res/$id.rc" 2>/dev/null)" = 0 ] || continue
  key="$id"; [ "$id" = vitest ] && [ "$vit" = ALL ] && key=vitest-all
  "$CORE_PY" -c 'import json,os,sys,tempfile
p,k,v=sys.argv[1],sys.argv[2],float(sys.argv[3])
try: d=json.load(open(p))
except Exception: d={}
d.setdefault("files",{})[k]=v
fd,t=tempfile.mkstemp(dir=os.path.dirname(p)); os.write(fd,json.dumps(d,indent=0).encode()); os.close(fd); os.replace(t,p)' \
    "$JOBS_DUR" "$key" "$(cat "$W/res/$id.secs")" 2>/dev/null || true
done

# ---- verdict: fail closed (a job without its result file failed)
for id in "${!LABEL[@]}"; do
  rc="$(cat "$W/res/$id.rc" 2>/dev/null || echo missing)"
  summary="$(grep -hE '[0-9]+ passed|Tests +[0-9]|^# pass|\[PASS\]' "$W/res/$id.log" 2>/dev/null | tail -1 | sed 's/\x1b\[[0-9;]*m//g')"
  # T-2635: each job's own wall seconds (res/<id>.secs), so the log shows which job set the gate's floor
  took="[$(cat "$W/res/$id.secs" 2>/dev/null || echo '?') s]"
  if [ "$rc" = 0 ]; then echo "[PASS] ${LABEL[$id]} — $summary $took"
  elif [ "$rc" = 5 ]; then echo "[SKIP] ${LABEL[$id]} — no tests collected $took"
  else echo "[FAIL] ${LABEL[$id]} (exit $rc) $took"; fi
done | sort
# T-2579: each failed job's reason after the sorted verdict lines (sorting scrambled them, and a guard shard's assertion
# text was cut): its FAILED / ERROR lines and every assertion (E) line, then the end of its log
for id in "${!LABEL[@]}"; do
  rc="$(cat "$W/res/$id.rc" 2>/dev/null || echo missing)"; [ "$rc" = 0 ] || [ "$rc" = 5 ] && continue
  failed+=("${LABEL[$id]}")
  echo "---- why ${LABEL[$id]} failed:"
  "$CORE_PY" "$S/scripts/gate_shards.py" failure-detail "$W/res/$id.log"
done
secs=$(( $(date +%s) - T0 ))
echo "Total wall time: $((secs / 60))m $((secs % 60))s ($n_jobs jobs)"
skipped="$(get SKIPPED | head -1)"
if [ "${#failed[@]}" = 0 ]; then
  echo "RELEASE GATE PASSED for $sha8 (change-impact since ${BASE:0:8}: $(get AREAS); not run: ${skipped:-nothing})"; exit 0
fi
echo "RELEASE GATE FAILED for $sha8: $(printf '%s; ' "${failed[@]}" | sort -u | tr -d '\n') — do not deploy."
exit 1
