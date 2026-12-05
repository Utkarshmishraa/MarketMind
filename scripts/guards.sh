#!/usr/bin/env bash
# T-1704: run the guard manifest (tests/guards.txt: every repo-wide check) on one tree, in about a minute or less.
#
#   bash scripts/guards.sh <repo dir> [label]
#
# <repo dir> is a Linux copy of a commit (git -c core.eol=lf archive ... | tar -x), never a Windows worktree in place
# (docs/COMMANDS.md Known problem 19). `scripts\mm.ps1 guards [worktree|sha]` makes that copy and calls this. The dev
# gate's architecture lane and the release gate's step 0 call it on their own exports.
#
# The tree's OWN manifest and helpers run (its tests/guards.txt, its scripts/gate_shards.py), so a commit is checked by
# the rules it carries. The manifest is collected ONCE; scripts/gate_shards.py deals the collected files into
# GUARDS_JOBS (6) pytest processes balanced by earlier runs' per-file seconds, and the sum of the processes' tests must
# equal the collection's count (a dropped test fails). Ends "GUARDS PASSED <label>" (exit 0) or "GUARDS FAILED <label>"
# (exit 1); a missing manifest or a manifest entry that matches nothing is exit 2 / a failure, never a silent pass.
# env: CORE_PY, GUARDS_JOBS, GATE_CACHE (per-file seconds, balancing only), MM_ARCH_DIFF (a branch record to check, T-3267)
# T-2630: GUARDS_JOBS_FILE=<file> (the change-impact gate sets it): after the collection, the process count is read from
# that file, which the gate writes once its selection is known (all its processes for a small selection); waited for at
# most GUARDS_JOBS_WAIT seconds (default 60), then GUARDS_JOBS stays. Only a whole number from 1 to 64 counts.
# T-2312: GUARDS_TREE_KEY=<git tree id>-<branch record digest> (the gates set it): the tree's guards run once. A pass
# leaves a stamp $GATE_CACHE/guards-passed/<key>; the same key again answers from that stamp ("passed before on this
# tree") without a run. Only a pass writes one, so a failed or never-run tree is always checked.
# Owner, 12 Nov 2026 (deploy/ops.conf RELEASE_FAST_UNTIL, through 2 Dec): the gates key a stamp by the tree alone (the
# manifest's tests read only the tree), and the branch record (MM_ARCH_DIFF), the one input outside the tree, is checked
# on every run BEFORE the stamp is read, so a merge commit or the develop -> main merge of a gated tree reuses the pass
# but never an architecture-docs verdict. `--tar <archive> <label> <tree id>` (mm guards) stamps that tree too, so an
# agent's hand-back pass counts for the gate of the same tree.
set -uo pipefail
# owner 29 Oct 2026 (heat: 98 % memory, 85 C): every gate process runs at nice 10 or lower priority (children inherit)
if [ "$(nice 2>/dev/null || echo 10)" -lt 10 ] && [ -z "${MM_GATE_NICED:-}" ]; then
  export MM_GATE_NICED=1; exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"
fi

# --tar <archive.tar> [label]: `mm guards` hands an LF git archive made on Windows; it is unpacked, checked, and removed
# again. Owner, 11 Nov 2026 (the Docker engine failed with ~1 GB free in the WSL VM; /dev/shm is RAM): the copy (~110 MB)
# goes to disk, GUARDS_SHM (default /var/tmp); only the tests' small temp files stay in RAM, GUARDS_TMP (default
# /dev/shm; GUARDS_SHM when only that is set). Measured 11 Nov, 922 tests: copy on disk +17 % cold, temp on disk +20 %.
# T-2628: a temp dir below scripts/heavy-run.sh's HEAVY_TMP_MIN_FREE_MB stops the run at once with one plain line (a
# full /dev/shm made a guard test time out with no reason, T-2614); each run removes only the folders it made, also
# when it is stopped (EXIT / INT / TERM / HUP).
HEAVY_RUN="$(dirname "${BASH_SOURCE[0]}")/heavy-run.sh"
if [ "${1:-}" = --tar ]; then
  archive="${2:-}"; label="${3:-}"; tree_key="${4:-}"
  # owner, 12 Nov 2026: `mm guards` hands the commit's tree id; while RELEASE_FAST_UNTIL holds its pass is stamped
  if [ -n "$tree_key" ] && fast="$(source "$HEAVY_RUN" && heavy_release_fast)"; then echo "$fast"; export GUARDS_TREE_KEY="$tree_key"; fi
  [ -f "$archive" ] || { echo "usage: guards.sh --tar <archive.tar> [label]   (no file '$archive')"; exit 2; }
  # Owner, 16 Nov 2026 (four `mm guards` of the same commit queued at once, each ~70 s): one run per tree and manifest.
  # Key = the tree id + a digest of the archive's tests/guards.txt. A recorded PASS answers at once; a caller that finds
  # the same key running waits for that run's result instead of starting another; a FAILED result is never recorded
  # (the next caller runs again). A branch record (MM_ARCH_DIFF) is outside the tree: such a run is never answered here.
  cache="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"; stamps="$cache/guards-passed"
  done_key=""
  case "$tree_key" in ''|*[!0-9a-f]*) ;; *)
    [ -z "${MM_ARCH_DIFF:-}" ] && done_key="$tree_key-m$(tar -xOf "$archive" tests/guards.txt 2>/dev/null | sha256sum | cut -c1-16)";;
  esac
  recorded() {   # -> 0 + the pass line when this tree and manifest passed before
    [ -n "$done_key" ] && [ -f "$stamps/$done_key" ] || return 1
    # while RELEASE_FAST_UNTIL holds the gate of the same tree reads the tree-alone stamp: keep it there too
    [ -n "${GUARDS_TREE_KEY:-}" ] && [ ! -f "$stamps/$GUARDS_TREE_KEY" ] && cp "$stamps/$done_key" "$stamps/$GUARDS_TREE_KEY" 2>/dev/null
    echo "[PASS] guards — this tree and manifest passed before (${done_key:0:12}, $(cut -d' ' -f1 "$stamps/$done_key" | head -1))"
    echo "GUARDS PASSED $label (recorded $(cut -d' ' -f2 "$stamps/$done_key" | head -1))"
  }
  if [ -n "$done_key" ]; then
    recorded && exit 0
    running="$cache/guards-running"; mkdir -p "$running" "$stamps"
    exec 8>>"$running/$done_key.lock"
    if ! flock -n 8; then
      echo "[guards] the guards of this tree are already running ($(head -1 "$running/$done_key.who" 2>/dev/null));" \
           "waiting for that run's result instead of starting another"
      t0="$(date +%s)"
      flock -w "${GUARDS_SAME_TREE_WAIT_S:-5400}" 8 || echo "[guards] the other run did not end in time; checking here"
      recorded && exit 0
      if [ -f "$running/$done_key.failed" ] && [ "$(stat -c %Y "$running/$done_key.failed")" -ge "$t0" ]; then
        cat "$running/$done_key.failed"
        echo "GUARDS FAILED $label: the run of the same tree that was running failed (not recorded: the next call runs again)"
        exit 1
      fi
      echo "[guards] that run ended without a result; checking here"
    fi
    echo "$label pid $$ since $(date -u +%H:%M:%SZ)" >"$running/$done_key.who"
    rm -f "$running/$done_key.failed"
  fi
  # owner, 11 Nov 2026: an agent's `mm guards` takes one heavy-run slot and the shared heavy-work lock (no run beside a
  # backtest in the jobs container or on a VM short of memory); inside a gate the gate's slot covers it
  source "$HEAVY_RUN" && heavy_run_acquire 1 "guards ${label:-$archive}"
  [ "$?" = 75 ] && { echo "GUARDS REFUSED $label: the shared heavy-work lock (a backtest runs or the VM is short of memory); run again later"; exit 75; }
  copy_base="${GUARDS_SHM:-/var/tmp}"; tmp_base="${GUARDS_TMP:-${GUARDS_SHM:-/dev/shm}}"
  for base in "$copy_base" "$tmp_base"; do
    space="$(source "$HEAVY_RUN" && heavy_tmp_space "$base" guards)" \
      || { echo "${space:-guards: no $HEAVY_RUN}"; echo "GUARDS FAILED $label: temp space"; exit 1; }
  done
  shm="$(mktemp -d "$copy_base/mm-guards.XXXXXX")" || { echo "GUARDS FAILED $label: no work dir"; exit 1; }
  gtmp="$(mktemp -d "$tmp_base/mm-guards-tmp.XXXXXX")" || { rm -rf "$shm"; echo "GUARDS FAILED $label: no temp dir"; exit 1; }
  trap 'rm -rf "$shm" "$gtmp"' EXIT
  trap 'exit 130' INT; trap 'exit 143' TERM HUP
  if ! tar -x -C "$shm" -f "$archive"; then echo "GUARDS FAILED $label: cannot unpack $archive"; exit 1; fi
  if [ -z "$done_key" ]; then TMPDIR="$gtmp" bash "${BASH_SOURCE[0]}" "$shm" "${label:-$archive}"; exit $?; fi
  TMPDIR="$gtmp" bash "${BASH_SOURCE[0]}" "$shm" "${label:-$archive}" 8>&- | tee "$gtmp/out.log"
  rc="${PIPESTATUS[0]}"
  if [ "$rc" = 0 ]; then echo "$label $(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$stamps/$done_key"
  else tail -60 "$gtmp/out.log" >"$running/$done_key.failed"; fi
  exit "$rc"
fi

DIR="${1:-}"
if [ -z "$DIR" ] || [ ! -f "$DIR/tests/guards.txt" ]; then
  echo "usage: guards.sh <repo dir> [label]   (no tests/guards.txt under '${DIR}')"; exit 2
fi
DIR="$(cd "$DIR" && pwd)"
LABEL="${2:-$DIR}"
CORE_PY="${CORE_PY:-/opt/marketmind/mia/.venv/bin/python}"
JOBS="${GUARDS_JOBS:-6}"
CACHE="${GATE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/marketmind-gate}"
SHARDS_PY="$DIR/scripts/gate_shards.py"
space="$(source "$HEAVY_RUN" && heavy_tmp_space "${TMPDIR:-/tmp}" guards)" \
  || { echo "${space:-guards: no $HEAVY_RUN}"; echo "GUARDS FAILED $LABEL: temp space"; exit 1; }
W="$(mktemp -d "${TMPDIR:-/tmp}/guards.XXXXXX")" || { echo "GUARDS FAILED $LABEL: no temp dir"; exit 1; }
trap 'rm -rf "$W"' EXIT
kill_tree() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do kill_tree "$p"; kill -TERM "$p" 2>/dev/null; done; }
trap 'kill_tree $$; exit 130' INT; trap 'kill_tree $$; exit 143' TERM HUP   # the shards stop before W goes
started=$(date +%s)
# T-3267: the branch record (MM_ARCH_DIFF: the dev gate and the change-impact gate write it from the real repository;
# this tree is an archive copy with no history) is checked here, once, by scripts/arch_docs_check.py; the pytest test
# that read it was skipped on every run without one. No record handed in = nothing to check (release gate, mm guards).
# Owner, 12 Nov 2026: before the stamp below, so a reused pass of the tree never answers for this record.
if [ -n "${MM_ARCH_DIFF:-}" ]; then
  if ! "$CORE_PY" "$DIR/scripts/arch_docs_check.py" check --record "$MM_ARCH_DIFF" >"$W/arch-docs.log" 2>&1; then
    cat "$W/arch-docs.log"; echo "GUARDS FAILED $LABEL: architecture docs (scripts/arch_docs_check.py)"; exit 1
  fi
fi

KEY="${GUARDS_TREE_KEY:-}"
case "$KEY" in *[!0-9a-z-]*) KEY="" ;; esac   # a key is a tree id and a digest, nothing a path could escape with
STAMPS="$CACHE/guards-passed"
if [ -n "$KEY" ] && [ -f "$STAMPS/$KEY" ]; then
  echo "[PASS] guards — passed before on this tree (${KEY:0:12}: $(head -1 "$STAMPS/$KEY"))"
  echo "GUARDS PASSED $LABEL (0 s, same tree)"
  exit 0
fi

# the one manifest reader (tests/ops/architecture/source_scan.py manifest_entries): files, directories, glob patterns
mapfile -t entries < <("$CORE_PY" "$DIR/tests/ops/architecture/source_scan.py" guards "$DIR" 2>"$W/manifest.err")
if [ -s "$W/manifest.err" ] || [ "${#entries[@]}" = 0 ]; then
  cat "$W/manifest.err"; echo "[FAIL] tests/guards.txt: a bad entry or no guard listed"; echo "GUARDS FAILED $LABEL: tests/guards.txt"; exit 1
fi

pyt() { (cd "$DIR" && PYTHONDONTWRITEBYTECODE=1 "$CORE_PY" -m pytest -q -p no:cacheprovider "$@"); }
pyt "${entries[@]}" --collect-only >"$W/collect.log" 2>&1
collected=$?
if [ -n "${GUARDS_JOBS_FILE:-}" ]; then
  deadline=$(( $(date +%s) + ${GUARDS_JOBS_WAIT:-60} ))
  while [ ! -s "$GUARDS_JOBS_FILE" ] && [ "$(date +%s)" -lt "$deadline" ]; do sleep 0.2; done
  asked="$(head -1 "$GUARDS_JOBS_FILE" 2>/dev/null | tr -d '[:space:]')"
  case "$asked" in ''|*[!0-9]*) echo "[INFO] guards: no process count from the gate in time; $JOBS processes" ;;
    *) [ "$asked" -ge 1 ] && [ "$asked" -le 64 ] && JOBS="$asked" ;; esac
  unset GUARDS_JOBS_FILE   # the gate's own answer: never for a guard test that runs guards.sh inside
fi
if [ "$collected" != 0 ] || ! "$CORE_PY" "$SHARDS_PY" plan --collect-log "$W/collect.log" --shards "$JOBS" --out-prefix "$W/shard" \
     --weights "$CACHE/durations-guards.json" >>"$W/collect.log" 2>&1; then
  echo "[FAIL] guards — collection failed"; tail -30 "$W/collect.log"; echo "GUARDS FAILED $LABEL: collection"; exit 1
fi
pids=(); n=0
for k in $(seq 1 "$JOBS"); do
  mapfile -t files <"$W/shard.$k"
  [ "${#files[@]}" -gt 0 ] || { echo 5 >"$W/s$k.code"; : >"$W/s$k.log"; continue; }
  mkdir -p "$W/tmp$k"
  ( TMPDIR="$W/tmp$k" pyt "${files[@]}" --junitxml="$W/s$k.xml" >"$W/s$k.log" 2>&1; echo $? >"$W/s$k.code" ) &
  pids+=("$!"); n=$((n + 1))
done
wait "${pids[@]}" 2>/dev/null
codes=""; logs=()
for k in $(seq 1 "$JOBS"); do codes="$codes${codes:+,}$(cat "$W/s$k.code" 2>/dev/null || echo 3)"; logs+=("$W/s$k.log"); done
"$CORE_PY" "$SHARDS_PY" summarize --expected "$W/shard.expected" --codes "$codes" --out "$W/summary.log" "${logs[@]}"
rc=$?
mkdir -p "$CACHE" 2>/dev/null && "$CORE_PY" "$SHARDS_PY" durations --cache "$CACHE/durations-guards.json" \
  --files-prefix "$W/shard" --shards "$JOBS" "$W"/s*.xml >/dev/null 2>&1   # balancing data for the next run only
secs=$(( $(date +%s) - started ))
summary="$(tail -1 "$W/summary.log")"
if [ "$rc" = 0 ]; then
  if [ -n "$KEY" ] && mkdir -p "$STAMPS" 2>/dev/null; then
    echo "$LABEL $(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$STAMPS/$KEY"
    ls -t "$STAMPS" 2>/dev/null | tail -n +201 | while read -r old; do rm -f "$STAMPS/$old"; done   # the last 200 trees
  fi
  echo "[PASS] guards — ${#entries[@]} manifest entries: $summary"
  echo "GUARDS PASSED $LABEL (${secs} s)"
  exit 0
fi
echo "[FAIL] guards — $summary"
grep -hE '^(FAILED|ERROR) ' "${logs[@]}" | head -40
# T-2292: the exception lines and any crashed process first: the section dump below is cut at 120 lines, and on 29 Oct
# it ended mid-traceback, so the BrokenProcessPool line (a SIGSEGV in a pool worker) was never shown
# T-2579: up to 80 assertion lines (a test that runs pytest inside, like test_t1628, carries the inner failure there)
grep -hE '^E  |^Fatal Python error|BrokenProcessPool' "${logs[@]}" | head -80
grep -hE -B2 -A25 '^_{5,} .* _{5,}$' "${logs[@]}" | head -120
echo "GUARDS FAILED $LABEL (${secs} s)"
exit 1
