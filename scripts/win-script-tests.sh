#!/usr/bin/env bash
# T-1531 / T-2123: the Windows deploy scripts' behaviour tests (deploy/docker/tests/Test-*.ps1: stubbed docker, temp
# folders) on one commit's tree, the one runner for the full gate (scripts/release-gate.sh) and the change-impact gate
# (scripts/impact-gate.sh).
#   bash scripts/win-script-tests.sh <tree> <log file> [Test-*.ps1 repo paths ...]      (none given = every one)
# They run on Windows PowerShell through WSL interop, on the tree's deploy/, scripts/, core/config/ extracted to a Windows
# temp folder: run from \\wsl.localhost their $PSScriptRoot is provider-qualified and the scripts they start with -File
# refuse it ("The given path's format is not supported"). Prints ONE [PASS]/[FAIL] line; exit 0/1.
# T-2632: WIN_PS_JOBS (default 3) PowerShell processes at a time: the SERIAL group below runs one after another in one
# lane, every other test in a pool beside it (biggest file first). Each test keeps its own log section and exit code;
# the log lists them in the order given. WIN_PS_JOBS=1 runs everything one after another, as before.
set -u
TREE="${1:?usage: win-script-tests.sh <tree> <log> [tests]}"; LOG="${2:?log file}"; shift 2
ps="${GATE_POWERSHELL:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}"
if [ ! -x "$ps" ] || ! command -v wslpath >/dev/null 2>&1; then
  echo "[FAIL] Windows script tests — powershell.exe or wslpath not reachable ($ps): the gate needs WSL interop"; exit 1
fi
# T-2632: the serial group, one after another and never two at once. A test belongs here when it takes a Run-Docker
# lock (RunDockerLock.ps1, even a test-only name: their fixed waits assume no rival holder), runs the nightly snapshot /
# compaction / retention or the volume copy / migration scripts (whose real defaults are the machine-wide lock and
# local-data), writes a shared path under local-data, sets machine-wide state or reads another test's output.
# Format: "<file>|<reason>"; tests/ops/test_t2632_win_script_tests_parallel.py checks every member and its reason.
SERIAL=(
  "Test-CompactDue.ps1|runs Compact-Disks.ps1, which now holds the Run-Docker lock (test-only name)"
  "Test-RunDockerLock.ps1|takes the Run-Docker lock (test-only name) and asserts on its holder's fixed waits"
  "Test-RunDockerCaptureHold.ps1|runs Run-Docker.ps1 up to the Run-Docker lock (test-only names) with a holder process"
  "Test-SnapshotRetention.ps1|takes the Run-Docker lock (test-only name) through Snapshot-Retention.ps1 on snapshot folders"
  "Test-NightlySnapshotHold.ps1|runs Nightly-Snapshot.ps1 (the nightly snapshot)"
  "Test-NightlySnapshotStderr.ps1|runs Nightly-Snapshot.ps1 (the nightly snapshot)"
  "Test-NightlySnapshotEngineDrop.ps1|runs Nightly-Snapshot.ps1 (the nightly snapshot) with an engine-drop retry"
  "Test-NightlyCompact.ps1|runs Nightly-Snapshot.ps1 and Nightly-Compact.ps1 (machine-wide lock by default)"
  "Test-VolumeMigrationHold.ps1|runs Volume-Copy.ps1 and Migrate-ToVolumes.ps1 (volume copy; local-data incidents file)"
  "Test-CopyBackupToDrive.ps1|copies nightly snapshots and volume-copy backups (Copy-BackupToDrive.ps1)"
)
JOBS="${WIN_PS_JOBS:-3}"; case "$JOBS" in ''|*[!0-9]*|0) JOBS=3 ;; esac
want=("$@")
if [ "${#want[@]}" = 0 ]; then
  for f in "$TREE"/deploy/docker/tests/Test-*.ps1; do [ -f "$f" ] && want+=("deploy/docker/tests/$(basename "$f")"); done
fi
wtmp="$("$ps" -NoProfile -NonInteractive -Command '[IO.Path]::GetTempPath()' </dev/null 2>/dev/null | tr -d '\r')"
wdir=""; [ -n "$wtmp" ] && wdir="$(mktemp -d "$(wslpath -u "$wtmp")/mm-gate-ps.XXXXXX" 2>/dev/null)"
# a one-commit git repo: Run-Docker.ps1 (Test-DeployImages) reads the commit id of the folder it runs from.
# core/shared/session.py: the ops tools' one hold rule (scripts/mm_policy.py, G9) reads it; without it every day is held
# ai/requirements: the deploy record's ai lock digest (T-1791, DeployEvidence.ps1) is read from this copy's commit
# tests/ops/t2508_front_door_public_reads.json: the front door's public reads (T-2629, Test-DeployEvidence.ps1)
extra=(); [ -f "$TREE/tests/ops/t2508_front_door_public_reads.json" ] && extra+=(tests/ops/t2508_front_door_public_reads.json)
if [ -z "$wdir" ] || ! tar -C "$TREE" -cf - deploy scripts core/config core/shared/session.py ai/requirements "${extra[@]}" \
        | tar -x -C "$wdir" \
   || ! { git -C "$wdir" init -q && git -C "$wdir" add -A \
          && git -C "$wdir" -c user.name=gate -c user.email=gate@localhost commit -qm "gate copy"; } >/dev/null 2>&1; then
  echo "[FAIL] Windows script tests — could not extract the commit to a Windows temp folder (${wtmp:-no TEMP})"
  [ -n "$wdir" ] && rm -rf "$wdir"; exit 1
fi
res="$(mktemp -d)"   # one log and one exit code per test (Linux side: never inside the copy the tests run on)
kill_tree() { local p; for p in $(ps -o pid= --ppid "$1" 2>/dev/null); do kill_tree "$p"; kill -TERM "$p" 2>/dev/null; done; }
trap 'kill_tree $$; rm -rf "$wdir" "$res"; exit 1' TERM INT HUP
: >"$LOG"
# each script takes seconds; 300 s is a hang (24 Oct: a test waited on the machine-wide Run-Docker lock held by the
# nightly snapshot), named in the log instead of a cut-off output with no verdict line
run_one() {   # <index> <repo path>: its own log $res/<index>.log and exit code $res/<index>.rc
  local i="$1" rel="$2" f="$wdir/$2" rc
  if [ ! -f "$f" ]; then echo "MISSING: $rel" >"$res/$i.log"; echo missing >"$res/$i.rc"; return; fi
  timeout 300 "$ps" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$(wslpath -w "$f")" </dev/null >"$res/$i.log" 2>&1
  rc=$?
  [ "$rc" = 124 ] && echo "TIMEOUT: $(basename "$rel") still running after 300 s, stopped" >>"$res/$i.log"
  echo "$rc" >"$res/$i.rc"
}
is_serial() { local s; for s in "${SERIAL[@]}"; do [ "${s%%|*}" = "$(basename "$1")" ] && return 0; done; return 1; }
serial=(); pool=()
for i in "${!want[@]}"; do if is_serial "${want[$i]}"; then serial+=("$i"); else pool+=("$i"); fi; done
if [ "$JOBS" -le 1 ]; then
  for i in "${!want[@]}"; do run_one "$i" "${want[$i]}"; done
else
  # the serial lane: one process slot of its own
  if [ "${#serial[@]}" -gt 0 ]; then ( for i in "${serial[@]}"; do run_one "$i" "${want[$i]}"; done ) & fi
  slots=$JOBS; [ "${#serial[@]}" -gt 0 ] && slots=$((JOBS - 1))
  # the pool, biggest test file first (the long ones start early)
  order=(); while read -r _ i; do order+=("$i"); done < <(for i in "${pool[@]}"; do
    printf '%s %s\n' "$(wc -c <"$wdir/${want[$i]}" 2>/dev/null || echo 0)" "$i"; done | sort -rn)
  running=()
  for i in "${order[@]}"; do
    while [ "${#running[@]}" -ge "$slots" ]; do
      wait -n "${running[@]}" 2>/dev/null
      alive=(); for p in "${running[@]}"; do kill -0 "$p" 2>/dev/null && alive+=("$p"); done; running=("${alive[@]}")
    done
    run_one "$i" "${want[$i]}" & running+=("$!")
  done
  wait
fi
n=0; bad=0; names=""
for i in "${!want[@]}"; do
  rel="${want[$i]}"; name="$(basename "$rel")"; n=$((n + 1))
  echo "== $name" >>"$LOG"; cat "$res/$i.log" >>"$LOG" 2>/dev/null
  rc="$(cat "$res/$i.rc" 2>/dev/null)"; rc="${rc:-no exit code}"
  case "$rc" in
    0) ;;
    missing) bad=$((bad + 1)); names="$names $name"; echo "  $name missing" ;;
    124) bad=$((bad + 1)); names="$names $name"; echo "  $name timed out (300 s)" ;;
    *) bad=$((bad + 1)); names="$names $name"; echo "  $name failed"; tail -12 "$res/$i.log" 2>/dev/null ;;
  esac
done
rm -rf "$wdir" "$res"
if [ "$n" = 0 ]; then echo "[FAIL] Windows script tests — no deploy/docker/tests/Test-*.ps1 to run"; exit 1; fi
if [ "$bad" = 0 ]; then echo "[PASS] Windows script tests — $n scripts passed"; exit 0; fi
echo "[FAIL] Windows script tests — $bad of $n scripts failed:$names"; tail -25 "$LOG"; exit 1
