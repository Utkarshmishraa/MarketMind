#!/usr/bin/env bash
# Quick gate for pushes to `develop` during development (user, 8 Oct 2026: "we are still in the development phase,
# loosen up"). Runs only the suites of the areas the pushed commits touch, on a `git archive` export of the exact
# commit (uncommitted files never count). The FULL gate (scripts/release-gate.sh) still runs for `main`, which is what
# the live machine deploys, so nothing reaches the live machine without the full gate.
#
#   bash scripts/dev-gate.sh <commit> [<base commit>]     (base = what the remote develop had; default origin/develop)
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMIT="${1:-HEAD}"
BASE="${2:-}"
MIA_PY="${MIA_PY:-/opt/marketmind/mia/.venv/bin/python}"
AIAD_PY="${AIAD_PY:-$( [ -x /var/tmp/aiad-test/bin/python ] && echo /var/tmp/aiad-test/bin/python || echo /opt/marketmind/aiad/.venv/bin/python)}"
CLIENT_NM="${CLIENT_NM:-/opt/marketmind/mia/web/node_modules}"
G=(git -c safe.directory='*' -C "$REPO")

sha="$("${G[@]}" rev-parse "$COMMIT")" || { echo "Unknown commit $COMMIT"; exit 2; }
case "$BASE" in ""|0000000000000000000000000000000000000000) BASE="$("${G[@]}" rev-parse -q --verify origin/develop || true)";; esac
if [ -n "$BASE" ] && "${G[@]}" merge-base --is-ancestor "$BASE" "$sha" 2>/dev/null; then
  changed="$("${G[@]}" diff --name-only "$BASE" "$sha")"
else
  changed="$("${G[@]}" show --name-only --format= "$sha")"   # unknown base: the commit's own files
fi

WORK="$(mktemp -d /tmp/dev-gate.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
"${G[@]}" archive "$sha" | tar -x -C "$WORK" || { echo "git archive failed"; exit 2; }
echo "Dev gate for ${sha:0:7}: $(printf '%s\n' "$changed" | grep -c .) changed file(s)"

has() { printf '%s\n' "$changed" | grep -qE "$1"; }
failed=()
run() {   # name, directory, command...
  local name="$1" dir="$2"; shift 2
  local log="$WORK/${name////-}.log"
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "$@") >"$log" 2>&1
  local code=$?
  if [ "$code" = 0 ]; then echo "[PASS] $name — $(grep -E '[0-9]+ passed|Tests +[0-9]|^# pass' "$log" | tail -1 | sed 's/\[[0-9;]*m//g')"
  elif [ "$code" = 5 ]; then echo "[SKIP] $name — no tests collected"
  else echo "[FAIL] $name"; tail -25 "$log"; failed+=("$name"); fi
}
run_sharded() {   # name, directory, tests dir, shards: whole test files split over N pytest processes (20 Oct: a
  # hotfix's orchestrator check took 488 s in one process); the timing-marked files (T-1709) run one at a time after.
  local name="$1" dir="$2" tdir="$3" n="$4" i code=0 f
  local -a timing all shard
  mapfile -t timing < <("$MIA_PY" "$WORK/tests/ops/architecture/source_scan.py" timing "$WORK" | grep -E "^mia/$tdir/" | sed "s#^mia/##")
  mapfile -t all < <(cd "$dir" && ls "$tdir"/test_*.py | sort)
  local -a rest=(); for f in "${all[@]}"; do [[ " ${timing[*]} " == *" $f "* ]] || rest+=("$f"); done
  for ((i = 0; i < n; i++)); do
    shard=(); for ((f = i; f < ${#rest[@]}; f += n)); do shard+=("${rest[$f]}"); done
    [ ${#shard[@]} -gt 0 ] && (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 nice -n 10 "$MIA_PY" -m pytest "${shard[@]}" -q -p no:cacheprovider) >"$WORK/$name.s$i.log" 2>&1 &
  done
  wait
  for f in "${timing[@]}"; do [ -f "$dir/$f" ] && { (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "$MIA_PY" -m pytest "$f" -q -p no:cacheprovider) >>"$WORK/$name.t.log" 2>&1 || code=1; }; done
  local passed; passed="$(cat "$WORK/$name".*.log 2>/dev/null | grep -hoE '[0-9]+ passed' | awk '{s+=$1} END {print s+0}')"
  if grep -lqE '[0-9]+ (failed|error)' "$WORK/$name".s*.log "$WORK/$name".t.log 2>/dev/null; then code=1; fi
  if [ "$code" = 0 ]; then echo "[PASS] $name — $passed passed ($n shards + timing files serial)"
  else echo "[FAIL] $name"; grep -hE 'FAILED|ERROR' "$WORK/$name".*.log | head -25; failed+=("$name"); fi
}
link_modules() { mkdir -p "$2"; for entry in "$1"/* "$1"/.bin; do ln -s "$entry" "$2/$(basename "$entry")"; done; }
ran=0

# User, 8 Oct 2026 ~23:55: "all checks should run when we deploy to main". By default develop only gets instant syntax
# checks of the changed files; DEV_GATE_TESTS=1 runs the changed-area suites below as before.
ps_parse() {   # T-1136 (20 Oct: a broken scripts/mm.ps1 was committed): a .ps1 that does not parse fails the push
  command -v powershell.exe >/dev/null 2>&1 || return 0   # no Windows PowerShell here (Linux CI): skipped
  local w; w="$(cygpath -w "$1" 2>/dev/null || wslpath -w "$1" 2>/dev/null || echo "$1")"
  powershell.exe -NoProfile -NonInteractive -Command "\$e = \$null; [void][System.Management.Automation.Language.Parser]::ParseFile('$w', [ref]\$null, [ref]\$e); exit [int](\$e.Count -gt 0)" >/dev/null 2>&1
}
# Always-run architecture lane (T-1241, owner 22 Oct 2026: "how we can enforce the rules going forward so no future
# changes can revert it"): T-1704: the whole guard manifest tests/guards.txt (the ownership / import / UI-maths /
# citation guards, the settings-registry tests, the one-set-per-concept and test-limit key guards and every other
# repo-walking test) runs on EVERY develop push through scripts/guards.sh, whatever changed and whatever DEV_GATE_TESTS
# says. Budget ARCH_LANE_BUDGET_S (60 s; the manifest took ~20 s on 24 Oct): over it the lane fails, so it can never quietly grow into a slow gate
# that people skip.
ARCH_LANE_BUDGET_S="${ARCH_LANE_BUDGET_S:-60}"
arch_started="$(date +%s)"
guards_log="$WORK/guards.log"
# T-2104: the archive has no history, so the branch record (diff since the merge base with main) is read here
arch_rec="$(mktemp /tmp/arch-docs.XXXXXX)"
"$MIA_PY" "$WORK/scripts/arch_docs_check.py" record --repo "$REPO" --commit "$sha" --out "$arch_rec" \
  || { echo "[FAIL] architecture docs record"; failed+=("architecture docs record"); }
if MM_ARCH_DIFF="$arch_rec" MIA_PY="$MIA_PY" bash "$WORK/scripts/guards.sh" "$WORK" "${sha:0:8}" >"$guards_log" 2>&1; then
  echo "[PASS] architecture lane — $(grep -E '^\[PASS\] guards' "$guards_log" | sed 's/^\[PASS\] guards — //')"
else echo "[FAIL] architecture lane"; tail -60 "$guards_log"; failed+=("architecture lane"); fi
rm -f "$arch_rec"
arch_seconds=$(( $(date +%s) - arch_started ))
if [ "$arch_seconds" -gt "$ARCH_LANE_BUDGET_S" ]; then
  echo "[FAIL] architecture lane took ${arch_seconds} s (budget ${ARCH_LANE_BUDGET_S} s)"; failed+=("architecture lane budget")
else echo "[PASS] architecture lane budget — ${arch_seconds} s of ${ARCH_LANE_BUDGET_S} s"; fi
if [ ${#failed[@]} -gt 0 ]; then echo "DEV GATE FAILED for ${sha:0:7}: ${failed[*]} — do not push."; exit 1; fi

if [ "${DEV_GATE_TESTS:-0}" != 1 ]; then
  bad=0
  while IFS= read -r f; do
    [ -f "$WORK/$f" ] || continue
    case "$f" in
      *.py) "$MIA_PY" -m py_compile "$WORK/$f" 2>/dev/null || { echo "[FAIL] python syntax: $f"; bad=1; } ;;
      *.js|*.cjs|*.mjs) node --check "$WORK/$f" >/dev/null 2>&1 || { echo "[FAIL] js syntax: $f"; bad=1; } ;;
      *.sh) bash -n "$WORK/$f" 2>/dev/null || { echo "[FAIL] shell syntax: $f"; bad=1; } ;;
      *.ps1) ps_parse "$WORK/$f" || { echo "[FAIL] powershell syntax: $f"; bad=1; } ;;
      *.yaml|*.yml) "$MIA_PY" -c "import sys,yaml; yaml.safe_load(open(sys.argv[1]))" "$WORK/$f" 2>/dev/null || { echo "[FAIL] yaml: $f"; bad=1; } ;;
      *.json) "$MIA_PY" -c "import sys,json; json.load(open(sys.argv[1]))" "$WORK/$f" 2>/dev/null || { echo "[FAIL] json: $f"; bad=1; } ;;
    esac
  done <<< "$changed"
  if [ "$bad" = 0 ]; then echo "DEV GATE PASSED for ${sha:0:7} (syntax only) — the full release gate runs when main is promoted."; exit 0; fi
  echo "DEV GATE FAILED for ${sha:0:7}: syntax errors — do not push."; exit 1
fi

# Orchestrator: its own code, shared MIA modules, configs (the settings registry reads them) and the replay lab.
if has '^mia/(orchestrator/|config/|replay_lab/|kite_limiter\.py|market_observability/|[a-z_]+\.py$)'; then
  run_sharded "orchestrator" "$WORK/mia" orchestrator/tests "${DEV_GATE_SHARDS:-4}"; ran=1; fi
if has '^mia/(trade_tracker/|kite_limiter\.py|config/)'; then
  run "trade_tracker" "$WORK/mia" "$MIA_PY" -m pytest trade_tracker/tests -q -p no:cacheprovider; ran=1; fi
if has '^mia/(market_observability/|config/logging\.yaml)'; then
  run "market_observability" "$WORK/mia" "$MIA_PY" -m pytest market_observability/tests -q -p no:cacheprovider; ran=1; fi
if has '^mia/signal_engine/'; then
  run "signal_engine" "$WORK/mia" "$MIA_PY" -m pytest signal_engine/tests -q -p no:cacheprovider; ran=1; fi
if has '^mia/insight_data/'; then
  run "insight_data" "$WORK/mia" "$MIA_PY" -m pytest insight_data/tests -q -p no:cacheprovider; ran=1; fi
if has '^mia/server/'; then
  run "server" "$WORK/mia/server" "$MIA_PY" -m pytest tests -q -p no:cacheprovider -k "not native_windows"; ran=1; fi
if has '^mia/web/' && [ -x "$CLIENT_NM/.bin/vitest" ]; then
  link_modules "$CLIENT_NM" "$WORK/mia/web/node_modules"
  run "mia-client vitest" "$WORK/mia/web" timeout 600 ./node_modules/.bin/vitest run; ran=1; fi
if has '^mia/(web/lib/desk-logic/|tests/)'; then
  bad=0; shopt -s nullglob
  for f in "$WORK"/mia/web/lib/desk-logic/*.js; do node --check "$f" >/dev/null 2>&1 || { echo "[FAIL] node --check $(basename "$f")"; bad=1; }; done
  [ "$bad" = 0 ] || failed+=("dashboard-js")
  run "dashboard node tests" "$WORK/mia" node --test tests/; ran=1; fi
if has '^aiad/'; then
  PYTHONPATH="$WORK/aiad/src" run "aiad" "$WORK/aiad" "$AIAD_PY" -m pytest tests -q -p no:cacheprovider; ran=1
fi
if has '^(scripts/|tests/ops/|deploy/|\.githooks/|mia/deploy/|mia/scripts/)'; then
  run "ops" "$WORK" "$MIA_PY" -m pytest tests/ops -q -p no:cacheprovider; ran=1; fi

[ "$ran" = 0 ] && echo "[PASS] nothing to test (docs or other files only)"
if [ ${#failed[@]} -eq 0 ]; then echo "DEV GATE PASSED for ${sha:0:7} — develop only; main still needs the full release gate."; exit 0; fi
echo "DEV GATE FAILED for ${sha:0:7}: ${failed[*]} — do not push."; exit 1
