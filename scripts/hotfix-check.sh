#!/usr/bin/env bash
# T-1253 (T-1131) market-hours hotfix lane: the reduced gate, run by `scripts/mm.ps1 hotfix <sha> <service>`.
#   bash scripts/hotfix-check.sh <sha> <service> [--owner-approved]        (WSL; exit 0 pass, 1 a check failed, 3 refused, 2 setup)
# The change since the last good deployed SHA (local-data/deploy-smoke/last-good.txt) must fit the lane's rules
# (scripts/hotfix_plan.py: one hotfixable service, no compose / deploy / dependency / migration / shared config or
# shared code, every changed source file reached by a test). Then, on a git archive of the exact commit and at low CPU
# and I/O priority (nice 15, ionice idle, HOTFIX_JOBS processes) so the live stack keeps its cores, only the changed
# area runs: the service's selected pytest files (+ contract tests), desk JS node tests, web: the reached vitest files
# (all when none reaches a changed file) and the web type check (T-3652), and the ops guards, all at once in the parallel phase (T-1253, 29 Oct: the ops
# guards ran last on their own, 24 s on every hotfix); then the TIMING files one per process, one after the other.
# Evidence: local-data/deploy-smoke/hotfix/<UTC stamp>-<sha8>-<service>/ (plan.txt, changed.txt, gate.log) and one row
# in local-data/deploy-smoke/hotfix/log.tsv. The full release gate still runs on the same SHA after the change freeze.
set -u
# owner 29 Oct 2026 (heat: 98 % memory, 85 C): every gate process runs at nice 10 or lower priority (children inherit)
if [ "$(nice 2>/dev/null || echo 10)" -lt 10 ] && [ -z "${MM_GATE_NICED:-}" ]; then
  export MM_GATE_NICED=1; exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"
fi
REPO="$(cd "$(dirname "$0")/.." && pwd)"; SHA_IN="${1:?usage: hotfix-check.sh <sha> <service> [--owner-approved]}"; SERVICE="${2:?service}"
# T-2208: --owner-approved = scripts/mm.ps1 hotfix ... -OwnerReason '<why>' (the reason itself stays on Windows, in
# deploy-log.tsv); it lifts only market-data's capture refusal in the plan, every other rule and check still applies
OWNER=(); [ "${3:-}" = "--owner-approved" ] && OWNER=(--owner-approved)
export PATH=/opt/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR=/dev/shm
MIA_PY="${MIA_PY:-/opt/marketmind/mia/.venv/bin/python}"
CLIENT_NM="${CLIENT_NM:-}"   # T-2290: an override only; nm_for resolves the lock's install
# T-1253: a few low-priority processes (the reduced gate took 140 + 184 s on 2); T-2384: a quarter of the real CPUs, at least 2
JOBS="${HOTFIX_JOBS:-$(source "$REPO/scripts/heavy-run.sh" && heavy_freeze_jobs)}"
G=(git -c safe.directory='*' -C "$REPO")
SHA="$("${G[@]}" rev-parse --verify "$SHA_IN^{commit}" 2>/dev/null)" || { echo "[hotfix-check] unknown commit $SHA_IN"; exit 2; }
BASE="${HOTFIX_BASE:-$(tr -d '\r\n' <"$REPO/local-data/deploy-smoke/last-good.txt" 2>/dev/null)}"   # HOTFIX_BASE: another base
BASE="$("${G[@]}" rev-parse -q --verify "${BASE:-$SHA~1}^{commit}" 2>/dev/null || "${G[@]}" rev-parse "$SHA~1")"
OUT="$REPO/local-data/deploy-smoke/hotfix/$(date -u +%Y%m%dT%H%M%SZ)-${SHA:0:8}-$SERVICE"
mkdir -p "$OUT"; LOG="$OUT/gate.log"
echo "$OUT" >"$REPO/local-data/deploy-smoke/hotfix/latest.txt"
# T-2628: a temp dir below scripts/heavy-run.sh's HEAVY_TMP_MIN_FREE_MB stops the check at once with one plain line (a
# full /dev/shm made a guard test time out with no reason, T-2614); every temp file of the checks goes under the run's
# own WORK dir, which goes on exit, also when the check is stopped
space="$(source "$REPO/scripts/heavy-run.sh" && heavy_tmp_space "$TMPDIR" "[hotfix-check]")" \
  || { echo "$space" | tee -a "$LOG"; exit 2; }
WORK="$(mktemp -d "$TMPDIR/hotfix.XXXXXX")"; trap 'rm -rf "$WORK"' EXIT
trap 'exit 130' INT; trap 'exit 143' TERM HUP
mkdir -p "$WORK/tmp"; export TMPDIR="$WORK/tmp"
T0=$(date +%s)
LOW=(nice -n 15); command -v ionice >/dev/null 2>&1 && LOW+=(ionice -c 3)
say() { echo "$*" | tee -a "$LOG"; }
# G9: today's freeze end from the one hold rule (a special session's end included), never a typed time
freeze_end() { python3 "$REPO/scripts/market_hours_guard.py" --json | python3 -c 'import json,sys; e=json.load(sys.stdin)["end"]; print(f"{e} IST" if e else "the change-freeze end")'; }

"${G[@]}" diff --name-only "$BASE" "$SHA" >"$OUT/changed.txt"
"${G[@]}" diff "$BASE" "$SHA" >"$WORK/diff.txt"
# T-3376: the commits since the last good deploy; in session a hotfix is one commit naming a P0/P1 ticket of the board
"${G[@]}" log --format='%H%x1f%B%x1e' "$BASE..$SHA" >"$OUT/commits.txt"
mkdir -p "$WORK/src" && "${G[@]}" archive "$SHA" | tar -x -C "$WORK/src" || { say "[hotfix-check] git archive failed"; exit 2; }
say "[hotfix-check] $SERVICE ${SHA:0:8}: $(grep -c . "$OUT/changed.txt") changed file(s) since ${BASE:0:8} (last good deploy)"
[ "${#OWNER[@]}" -gt 0 ] && say "[hotfix-check] OWNER-APPROVED emergency path (T-2208): the owner's reason is recorded by mm.ps1 in deploy-log.tsv"
# T-2269: inside the change freeze (the one hold rule; exit 1 = not held, anything else holds: fail closed) a change to
# a backtest fingerprint file is refused; off-market the plan only notes the rebuild
OFF=(); python3 "$REPO/scripts/market_hours_guard.py" --held >/dev/null 2>&1; [ "$?" = 1 ] && OFF=(--off-market)
python3 "$WORK/src/scripts/hotfix_plan.py" plan --root "$WORK/src" --service "$SERVICE" --changed "$OUT/changed.txt" \
  --log "$OUT/commits.txt" --board "$REPO/docs/board.json" \
  --diff "$WORK/diff.txt" "${OFF[@]}" "${OWNER[@]}" >"$OUT/plan.txt" 2>&1
pc=$?
row() { printf '%s\t%s\t%s\t%s\t%s\t%ss\t%s\n' "$(date -u +%FT%TZ)" "${SHA:0:8}" "$SERVICE" "${BASE:0:8}" "$1" "$(( $(date +%s) - T0 ))" "$OUT" \
          >>"$REPO/local-data/deploy-smoke/hotfix/log.tsv"; }
if [ "$pc" = 3 ]; then
  say "[hotfix-check] REFUSED: this change waits for the freeze end ($(freeze_end)) and the full gate:"; sed 's/^REFUSED\t/  - /' "$OUT/plan.txt" | tee -a "$LOG"
  row REFUSED; exit 3
elif [ "$pc" != 0 ]; then say "[hotfix-check] planning failed:"; tee -a "$LOG" <"$OUT/plan.txt"; row ERROR; exit 2; fi
get() { awk -F'\t' -v k="$1" '$1 == k {print $2}' "$OUT/plan.txt"; }
# T-1358 / T-2269: off-market a backtest fingerprint change is a note (the rebuild follows); in the freeze it was refused
while IFS= read -r w; do [ -n "$w" ] && say "[hotfix-check] WARNING: $w"; done < <(get WARN)
read -r -a PYT <<<"$(get PYTEST)"; read -r -a PYTT <<<"$(get PYTEST_TIMING)"; RUN_DIR="$(get RUN_DIR)"
read -r -a NODE <<<"$(get NODE)"; read -r -a JSC <<<"$(get JSCHECK)"; read -r -a VIT <<<"$(get VITEST)"
read -r -a OPS <<<"$(get OPS)"; TC="$(get TYPECHECK)"   # T-3652: the client's tsconfig on a web change
FAILED="$WORK/failed"; : >"$FAILED"   # a file, so checks run in background subshells count too
fail() { echo "$1" >>"$FAILED"; }
check() {   # name, dir, command...   at low priority, output to $WORK/<name>.log
  local name="$1" dir="$2"; shift 2; local l="$WORK/${name// /-}.log" t=$(date +%s)
  (cd "$dir" && PYTHONDONTWRITEBYTECODE=1 "${LOW[@]}" "$@") >"$l" 2>&1
  local c=$?
  if [ "$c" = 0 ]; then say "[PASS] $name — $(grep -E '[0-9]+ passed|Tests +[0-9]|^# pass|passed \(' "$l" | tail -1 | sed 's/\x1b\[[0-9;]*m//g') ($(( $(date +%s) - t )) s)"
  else say "[FAIL] $name (exit $c)"; tail -30 "$l" | tee -a "$LOG"; fail "$name"; fi
  cat "$l" >>"$OUT/checks.log"
}
S="$WORK/src"
# Parallel phase (as scripts/impact-gate.sh): the selected Python files in JOBS processes (whole files, balanced by the
# gate's per-file seconds: the committed seed and this machine's gate cache, longest first; scripts/gate_shards.py), the
# ops guards, the desk node tests and the vitest files. Then the TIMING files (T-1709), one process each and one after
# the other, with nothing else of the lane running. --durations names each run's slowest tests in checks.log.
GATE_CACHE="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"
DUR=(--durations=5 --durations-min=2)
# T-2637 (as impact-gate.sh pycmd, T-2631, and release-gate.sh, T-2379): the root pytest.ini made the repository root
# pytest's rootdir, so the suite's tests were named 'core/ideas/tests/...' and never matched the per-file and per-test
# seconds keyed 'ideas/tests/...'. --rootdir keeps the names relative to the folder the suite runs in.
PYCMD=("$MIA_PY" -m pytest --rootdir "$S/$RUN_DIR")
T_PAR=$(date +%s)
if [ "${#PYT[@]}" -gt 0 ]; then
  printf '%s\n' "${PYT[@]}" >"$WORK/pyt.txt"
  # T-2310: also the change-impact gate's per-file and per-test seconds of this suite; a file over 30 s splits by test
  if ! "$MIA_PY" "$S/scripts/gate_shards.py" plan --files "$WORK/pyt.txt" --shards "$JOBS" --out-prefix "$WORK/pyt.part" \
       --weights "$S/scripts/gate-shard-weights.json" --weights "$GATE_CACHE/durations-orch.json" \
       --weights "$GATE_CACHE/durations-impact-${RUN_DIR//\//_}.json" --split-over 30 --collect-cwd "$S/$RUN_DIR" \
       -- "${PYCMD[@]}" -p no:cacheprovider >/dev/null 2>&1; then
    rm -f "$WORK/pyt.part."*
    for ((k = 0; k < JOBS; k++)); do   # planner unavailable: every k-th file, as before
      for ((i = k; i < ${#PYT[@]}; i += JOBS)); do echo "${PYT[$i]}"; done >"$WORK/pyt.part.$((k+1))"
    done
  fi
  for ((k = 1; k <= JOBS; k++)); do
    part=(); while IFS= read -r f; do [ -n "$f" ] && part+=("$f"); done <"$WORK/pyt.part.$k"
    [ "${#part[@]}" -gt 0 ] && check "pytest $SERVICE part $k" "$S/$RUN_DIR" "${PYCMD[@]}" "${part[@]}" -q -p no:cacheprovider "${DUR[@]}" &
  done
fi
[ "${#OPS[@]}" -gt 0 ] && check "ops guards (${#OPS[@]} files)" "$S" "$MIA_PY" -m pytest "${OPS[@]}" -q -p no:cacheprovider &
for f in "${JSC[@]}"; do (node --check "$S/$f") >/dev/null 2>&1 && say "[PASS] node --check $f" || { say "[FAIL] node --check $f"; fail js-syntax; }; done
[ "${#NODE[@]}" -gt 0 ] && check "desk node tests" "$S/core" node --test "${NODE[@]#core/}" &
link_modules() { mkdir -p "$2"; for e in "$1"/* "$1"/.bin; do [ -e "$2/$(basename "$e")" ] || ln -sn "$e" "$2/$(basename "$e")"; done; }
if [ "${#VIT[@]}" -gt 0 ] || [ -n "$TC" ]; then
  [ -f "$S/scripts/nm-cache.sh" ] && { . "$S/scripts/nm-cache.sh"; CLIENT_NM="$(nm_for "$S/core/web" "$CLIENT_NM")"; }
  [ -n "$CLIENT_NM" ] && link_modules "$CLIENT_NM" "$S/core/web/node_modules"
fi
# T-3652 (follow-up of T-3643): a web hotfix also runs the web type check, TypeScript only (the deploy's image build
# fails on a TypeScript error the Vitest files never see), whatever deploy/ops.conf PLAYWRIGHT_OFF_UNTIL says
[ -z "$TC" ] || check "web type check ($TC)" "$S/core/web" timeout 300 node "$S/scripts/web-typecheck.cjs" . &
# T-3796: and the stylesheets through next build's own CSS pipeline (a CSS module selector with no local class)
[ -z "$TC" ] || check "web CSS check" "$S/core/web" timeout 120 node "$S/scripts/web-csscheck.cjs" . &
# T-2123: no Playwright and no next build in the release path (the deploy builds the image before it replaces anything;
# the nightly full suite runs the specs); VITEST ALL = no unit test reaches a changed file, so every vitest file runs
if [ "${VIT[*]:-}" = ALL ]; then check "mia-client vitest (all files)" "$S/core/web" timeout 600 ./node_modules/.bin/vitest run &
elif [ "${#VIT[@]}" -gt 0 ]; then check "mia-client vitest (${#VIT[@]} files)" "$S/core/web" timeout 300 ./node_modules/.bin/vitest run "${VIT[@]}" & fi
wait
T_TIM=$(date +%s)
for f in "${PYTT[@]}"; do check "pytest $SERVICE $(basename "$f")" "$S/$RUN_DIR" "${PYCMD[@]}" "$f" -q -p no:cacheprovider "${DUR[@]}"; done
say "[hotfix-check] set-up $((T_PAR - T0)) s, parallel phase $((T_TIM - T_PAR)) s, timing files (${#PYTT[@]}, one after the other) $(( $(date +%s) - T_TIM )) s"
secs=$(( $(date +%s) - T0 ))
failed=(); mapfile -t failed <"$FAILED"
if [ "${#failed[@]}" = 0 ]; then
  say "HOTFIX CHECK PASSED for ${SHA:0:8} ($SERVICE) in ${secs} s — deploying only $SERVICE. Evidence: $OUT"
  row PASSED; exit 0
fi
say "HOTFIX CHECK FAILED for ${SHA:0:8} ($SERVICE): ${failed[*]} — nothing deployed. Evidence: $OUT"
row FAILED; exit 1
