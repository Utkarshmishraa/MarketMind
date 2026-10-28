#!/usr/bin/env bash
# T-2123 (owner 28-29 Oct 2026: "only mandatory tests ... gates and release under minutes; industry standard"): the ONE
# release gate. It tests what a deploy of <commit> changes against what runs live, on a git archive of the exact commit:
#   1. the guard manifest (tests/guards.txt through scripts/guards.sh: the architecture lane, settings registry, the
#      repo-walking guards) - always, first; a failure stops here
#   2. the syntax of every changed file (scripts/syntax-check.sh)
#   3. the change-impact selection (scripts/hotfix_plan.py impact): the Python tests that reach a changed file through
#      the import graph (or name it), the vitest files a web change reaches, the Desk's node tests, the PowerShell stubbed
#      tests, plus tests/impact-always.txt (safety always; integrity on a schema change; collector continuity when
#      capture code changed). A changed file no test reaches runs its whole area suite.
# Not here (the nightly full suite runs them off-market as a report, `scripts/mm.ps1 nightly`): Playwright e2e and the
# next build (the deploy builds every image before it replaces anything).
#
#   bash scripts/impact-gate.sh <commit> [--base <commit>] [--changed <file>]
#        base: what runs live (local-data/deploy-smoke/last-good.txt), else origin/main, else <commit>~1.
#        --changed <file>: the changed paths from that file instead of the diff (a dry run of the selection; tests and
#        the wall-time measurement use it).
# Ends "RELEASE GATE PASSED for <sha8> (change-impact ...)" (exit 0) or "RELEASE GATE FAILED for <sha8>: ..." (exit 1);
# exit 2 = setup. scripts/run-gate.sh runs it (lock, evidence in local-data/gate-logs/<sha8>, the deploy reads it).
# In the change freeze it runs at low CPU and I/O priority with few processes (the live stack keeps its cores).
set -uo pipefail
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
MIA_PY="${MIA_PY:-/opt/marketmind/mia/.venv/bin/python}"
AIAD_PY="${AIAD_PY:-$( [ -x /var/tmp/aiad-test/bin/python ] && echo /var/tmp/aiad-test/bin/python || echo /opt/marketmind/aiad/.venv/bin/python)}"
CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"
export SIGNAL_ENGINE_REQUIRE_STACK=1   # T-867: the signal-engine tests fail (not skip) without their stack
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
W="$(mktemp -d "${TMPDIR:-/dev/shm}/impact-gate.XXXXXX")" || { echo "impact-gate.sh: no work dir"; exit 2; }
kill_tree() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do kill_tree "$p"; kill -TERM "$p" 2>/dev/null; done; }
trap 'kill_tree $$; rm -rf "$W"' EXIT
S="$W/src"; mkdir -p "$S" "$W/res" "$W/tmp"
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
  [ -n "$JOBS" ] || JOBS=$( [ "$(nproc 2>/dev/null || echo 2)" -ge 16 ] && echo 4 || echo 2)
else
  LOW=(nice -n 5)
  [ -n "$JOBS" ] || JOBS="$(source "$S/scripts/heavy-run.sh" && heavy_gate_jobs $(( $(nproc 2>/dev/null || echo 8) * 3 / 4 )))"
fi
echo "Change-impact gate for $sha8 against ${BASE:0:8} (what runs live): $(grep -c . "$W/changed.txt") changed file(s), $JOBS processes$([ "$IN_SESSION" = 1 ] && echo ', in the change freeze: low priority')"
failed=()

# 1. the guard manifest, alone and first (T-2104: with the branch record, read here because the archive has no history)
"$MIA_PY" "$S/scripts/arch_docs_check.py" record --repo "$REPO" --commit "$SHA" --out "$W/arch-docs.json" >/dev/null 2>&1 \
  || echo "[INFO] no architecture docs record (the docs-follow-changes guard skips)"
if TMPDIR="$W/tmp" MIA_PY="$MIA_PY" MM_ARCH_DIFF="$([ -s "$W/arch-docs.json" ] && echo "$W/arch-docs.json")" \
   bash "$S/scripts/guards.sh" "$S" "$sha8" >"$W/guards.log" 2>&1; then
  grep -E '^\[PASS\] guards' "$W/guards.log"
else
  grep -vE '^GUARDS (PASSED|FAILED)' "$W/guards.log" | tail -60
  echo "[FAIL] guards — tests/guards.txt"
  echo "RELEASE GATE FAILED for $sha8: guards — do not deploy."; exit 1
fi
# 2. syntax of the changed files
MIA_PY="$MIA_PY" bash "$S/scripts/syntax-check.sh" "$S" "$W/changed.txt" || failed+=(syntax)
# 3. the selection
if ! "$MIA_PY" "$S/scripts/hotfix_plan.py" impact --root "$S" --changed "$W/changed.txt" --diff "$W/diff.txt" >"$W/plan.txt" 2>&1; then
  cat "$W/plan.txt"; echo "RELEASE GATE FAILED for $sha8: the change-impact plan failed — do not deploy."; exit 1
fi
cp "$W/plan.txt" "${IMPACT_PLAN_OUT:-/dev/null}" 2>/dev/null || true
get() { awk -F'\t' -v k="$1" '$1 == k {print $2}' "$W/plan.txt"; }
echo "Areas: $(get AREAS); always-run: $(get ALWAYS)"
while IFS= read -r why; do [ -n "$why" ] && echo "  whole suite: $why"; done < <(get FULL)

# ---- the job queue: at most $JOBS processes; each job leaves <id>.rc and <id>.log
declare -A LABEL=()
n_jobs=0
queue() {   # id label dir command...
  local id="$1" label="$2" dir="$3"; shift 3
  LABEL[$id]="$label"; n_jobs=$((n_jobs + 1))
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n 2>/dev/null || true; done
  ( cd "$dir" && TMPDIR="$W/tmp" PYTHONDONTWRITEBYTECODE=1 "${LOW[@]}" "$@" ) >"$W/res/$id.log" 2>&1 </dev/null \
    && echo 0 >"$W/res/$id.rc" || echo $? >"$W/res/$id.rc" &
}
pycmd() {   # run dir -> CMD: the pytest command of that suite, as the full gate runs it
  case "$1" in
    aiad) CMD=(env "PYTHONPATH=$S/aiad/src" "$AIAD_PY" -m pytest -q -p no:cacheprovider) ;;
    mia/server) CMD=("$MIA_PY" -m pytest -q -p no:cacheprovider -k "not native_windows") ;;
    *) CMD=("$MIA_PY" -m pytest -q -p no:cacheprovider) ;;
  esac
}
GATE_CACHE="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"
k=0
while IFS=$'\t' read -r key run_dir files; do
  [ "$key" = PYTEST ] && [ -n "$files" ] || continue
  read -r -a F <<<"$files"
  shards=$(( (${#F[@]} + 9) / 10 )); [ "$shards" -gt "$JOBS" ] && shards="$JOBS"; [ "$shards" -lt 1 ] && shards=1
  k=$((k + 1)); printf '%s\n' "${F[@]}" >"$W/py$k.txt"
  "$MIA_PY" "$S/scripts/gate_shards.py" plan --files "$W/py$k.txt" --shards "$shards" --out-prefix "$W/py$k.part" \
    --weights "$S/scripts/gate-shard-weights.json" --weights "$GATE_CACHE/durations-orch.json" >/dev/null 2>&1 \
    || for ((p = 0; p < shards; p++)); do awk -v p="$p" -v n="$shards" '(NR - 1) % n == p' "$W/py$k.txt" >"$W/py$k.part.$((p + 1))"; done
  pycmd "$run_dir"
  for ((p = 1; p <= shards; p++)); do
    mapfile -t part <"$W/py$k.part.$p"; [ "${#part[@]}" -gt 0 ] || continue
    queue "py$k-$p" "pytest $run_dir (part $p/$shards, ${#part[@]} files)" "$S/$run_dir" "${CMD[@]}" "${part[@]}"
  done
done <"$W/plan.txt"
vit="$(get VITEST)"; node_t="$(get NODE)"; ps_t="$(get PS)"
if [ -n "$vit" ]; then
  [ -f "$S/scripts/nm-cache.sh" ] && { . "$S/scripts/nm-cache.sh"; CLIENT_NM="$(nm_for "$S/mia/web" "$CLIENT_NM")"; CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"; }
  mkdir -p "$S/mia/web/node_modules"
  for e in "$CLIENT_NM"/* "$CLIENT_NM"/.bin; do [ -e "$S/mia/web/node_modules/$(basename "$e")" ] || ln -sn "$e" "$S/mia/web/node_modules/$(basename "$e")"; done
  if [ "$vit" = ALL ]; then queue vitest "mia-client vitest (all files)" "$S/mia/web" timeout 600 ./node_modules/.bin/vitest run
  else read -r -a V <<<"$vit"; queue vitest "mia-client vitest (${#V[@]} files)" "$S/mia/web" timeout 300 ./node_modules/.bin/vitest run "${V[@]#mia/web/}"; fi
fi
if [ -n "$node_t" ]; then read -r -a N <<<"$node_t"; queue node "desk node tests (${#N[@]} files)" "$S/mia" node --test "${N[@]#mia/}"; fi
if [ -n "$ps_t" ]; then read -r -a P <<<"$ps_t"; queue winps "Windows script tests (${#P[@]})" "$S" bash "$S/scripts/win-script-tests.sh" "$S" "$W/res/winps.detail.log" "${P[@]}"; fi
wait
# the timing-marked files (T-1709), one process each, after the parallel phase (4 at a time off-market, 1 in session)
TJOBS=4; [ "$IN_SESSION" = 1 ] && TJOBS=1
JOBS="$TJOBS"
while IFS=$'\t' read -r key run_dir files; do
  [ "$key" = TIMING ] && [ -n "$files" ] || continue
  pycmd "$run_dir"
  for f in $files; do k=$((k + 1)); queue "t$k" "pytest $run_dir $(basename "$f") (timing)" "$S/$run_dir" "${CMD[@]}" "$f"; done
done <"$W/plan.txt"
wait

# ---- verdict: fail closed (a job without its result file failed)
for id in "${!LABEL[@]}"; do
  rc="$(cat "$W/res/$id.rc" 2>/dev/null || echo missing)"
  summary="$(grep -hE '[0-9]+ passed|Tests +[0-9]|^# pass|\[PASS\]' "$W/res/$id.log" 2>/dev/null | tail -1 | sed 's/\x1b\[[0-9;]*m//g')"
  if [ "$rc" = 0 ]; then echo "[PASS] ${LABEL[$id]} — $summary"
  elif [ "$rc" = 5 ]; then echo "[SKIP] ${LABEL[$id]} — no tests collected"
  else echo "[FAIL] ${LABEL[$id]} (exit $rc)"; grep -hE '^(FAILED|ERROR)|^\[FAIL\]|✖|not ok' "$W/res/$id.log" | head -20; tail -15 "$W/res/$id.log"; failed+=("${LABEL[$id]}"); fi
done | sort
for id in "${!LABEL[@]}"; do
  rc="$(cat "$W/res/$id.rc" 2>/dev/null || echo missing)"; [ "$rc" = 0 ] || [ "$rc" = 5 ] || failed+=("${LABEL[$id]}")
done
secs=$(( $(date +%s) - T0 ))
echo "Total wall time: $((secs / 60))m $((secs % 60))s ($n_jobs jobs)"
skipped="$(get SKIPPED | head -1)"
if [ "${#failed[@]}" = 0 ]; then
  echo "RELEASE GATE PASSED for $sha8 (change-impact since ${BASE:0:8}: $(get AREAS); not run: ${skipped:-nothing})"; exit 0
fi
echo "RELEASE GATE FAILED for $sha8: $(printf '%s; ' "${failed[@]}" | sort -u | tr -d '\n') — do not deploy."
exit 1
