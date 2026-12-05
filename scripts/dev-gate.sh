#!/usr/bin/env bash
# Quick gate for pushes to `develop` during development (user, 8 Oct 2026: "we are still in the development phase,
# loosen up"), on a `git archive` export of the exact commit (uncommitted files never count): the always-run
# architecture lane plus the syntax of the changed files. DEV_GATE_TESTS=1 runs THE release gate instead, the
# change-impact gate (T-2123, scripts/impact-gate.sh: the tests the pushed change reaches), against the same base.
#
#   bash scripts/dev-gate.sh <commit> [<base commit>]     (base = what the remote develop had; default origin/develop)
set -uo pipefail
# owner 29 Oct 2026 (heat: 98 % memory, 85 C): every gate process runs at nice 10 or lower priority (children inherit)
if [ "$(nice 2>/dev/null || echo 10)" -lt 10 ] && [ -z "${MM_GATE_NICED:-}" ]; then
  export MM_GATE_NICED=1; exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMIT="${1:-HEAD}"
BASE="${2:-}"
CORE_PY="${CORE_PY:-/opt/marketmind/mia/.venv/bin/python}"
G=(git -c safe.directory='*' -C "$REPO")

sha="$("${G[@]}" rev-parse "$COMMIT")" || { echo "Unknown commit $COMMIT"; exit 2; }
case "$BASE" in ""|0000000000000000000000000000000000000000) BASE="$("${G[@]}" rev-parse -q --verify origin/develop || true)";; esac
WORK="$(mktemp -d /tmp/dev-gate.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
if [ -n "$BASE" ] && "${G[@]}" merge-base --is-ancestor "$BASE" "$sha" 2>/dev/null; then
  "${G[@]}" diff --name-only "$BASE" "$sha" >"$WORK/changed.txt"
else
  BASE=""; "${G[@]}" show --name-only --format= "$sha" >"$WORK/changed.txt"   # unknown base: the commit's own files
fi
mkdir -p "$WORK/src"
"${G[@]}" archive "$sha" | tar -x -C "$WORK/src" || { echo "git archive failed"; exit 2; }
echo "Dev gate for ${sha:0:7}: $(grep -c . "$WORK/changed.txt") changed file(s)"

if [ "${DEV_GATE_TESTS:-0}" = 1 ]; then
  # T-2123: one runner for the tested gate (the old per-area suite list here duplicated the release gate's)
  bash "$WORK/src/scripts/impact-gate.sh" "$sha" ${BASE:+--base "$BASE"}; exit $?
fi
failed=()
# Always-run architecture lane (T-1241, owner 22 Oct 2026: "how we can enforce the rules going forward so no future
# changes can revert it"): T-1704: the whole guard manifest tests/guards.txt (the ownership / import / UI-maths /
# citation guards, the settings-registry tests, the one-set-per-concept and test-limit key guards and every other
# repo-walking test) runs on EVERY develop push through scripts/guards.sh, whatever changed. Budget ARCH_LANE_BUDGET_S
# (60 s; the manifest took ~20 s on 24 Oct): over it the lane fails, so it can never quietly grow into a slow gate
# that people skip.
ARCH_LANE_BUDGET_S="${ARCH_LANE_BUDGET_S:-60}"
# T-4049 (17 Nov 2026: three pushes blocked by this budget while a backtest rebuild loaded the machine): the lane is
# judged on its wall time AT REST (scripts/lane_budget.py): a fixed calibration run beside it says how much slower the
# machine is now; code that got slower still fails (the calibration never contains the lane's code).
lane_cal() { "$CORE_PY" "$WORK/src/scripts/lane_budget.py" calibrate --procs "${GUARDS_JOBS:-6}" 2>/dev/null || echo 0; }
cal_before="$(lane_cal)"
arch_started="$(date +%s)"
guards_log="$WORK/guards.log"
# T-2104: the archive has no history, so the branch record (diff since the merge base with main) is read here
arch_rec="$(mktemp /tmp/arch-docs.XXXXXX)"
"$CORE_PY" "$WORK/src/scripts/arch_docs_check.py" record --repo "$REPO" --commit "$sha" --out "$arch_rec" \
  || { echo "[FAIL] architecture docs record"; failed+=("architecture docs record"); }
# T-2312: the tree's guards run once (the release gate of the same tree and branch record already ran them)
guards_key="$(source "$WORK/src/scripts/heavy-run.sh" && heavy_guards_key "$("${G[@]}" rev-parse "$sha^{tree}")" "$arch_rec")"
if GUARDS_TREE_KEY="$guards_key" MM_ARCH_DIFF="$arch_rec" CORE_PY="$CORE_PY" bash "$WORK/src/scripts/guards.sh" "$WORK/src" "${sha:0:8}" >"$guards_log" 2>&1; then
  echo "[PASS] architecture lane — $(grep -E '^\[PASS\] guards' "$guards_log" | sed 's/^\[PASS\] guards — //')"
else echo "[FAIL] architecture lane"; tail -60 "$guards_log"; failed+=("architecture lane"); fi
rm -f "$arch_rec"
arch_seconds=$(( $(date +%s) - arch_started ))
# every run calibrates before and after the lane (so the machine's at-rest record keeps learning) and prints one verdict;
# a judge that cannot run, or no calibration (0), is the strict wall rule
if ! "$CORE_PY" "$WORK/src/scripts/lane_budget.py" judge --name "architecture lane" --wall "$arch_seconds" \
     --budget "$ARCH_LANE_BUDGET_S" --procs "${GUARDS_JOBS:-6}" --calibration "$cal_before" --calibration "$(lane_cal)"; then
  if [ "$arch_seconds" -gt "$ARCH_LANE_BUDGET_S" ]; then
    echo "[FAIL] architecture lane took ${arch_seconds} s (budget ${ARCH_LANE_BUDGET_S} s)"; failed+=("architecture lane budget")
  fi
fi
if [ ${#failed[@]} -gt 0 ]; then echo "DEV GATE FAILED for ${sha:0:7}: ${failed[*]} — do not push."; exit 1; fi

# T-1136 (20 Oct: a broken scripts/mm.ps1 was committed) and the rest: the one syntax check (scripts/syntax-check.sh)
if CORE_PY="$CORE_PY" bash "$WORK/src/scripts/syntax-check.sh" "$WORK/src" "$WORK/changed.txt"; then
  echo "DEV GATE PASSED for ${sha:0:7} (syntax only) — the change-impact release gate (mm gate) runs before a deploy."; exit 0
fi
echo "DEV GATE FAILED for ${sha:0:7}: syntax errors — do not push."; exit 1
