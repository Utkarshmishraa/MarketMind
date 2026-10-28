#!/usr/bin/env bash
# T-1531 / T-2123: the Windows deploy scripts' behaviour tests (deploy/docker/tests/Test-*.ps1: stubbed docker, temp
# folders) on one commit's tree, the one runner for the full gate (scripts/release-gate.sh) and the change-impact gate
# (scripts/impact-gate.sh).
#   bash scripts/win-script-tests.sh <tree> <log file> [Test-*.ps1 repo paths ...]      (none given = every one)
# They run on Windows PowerShell through WSL interop, one after another, on the tree's deploy/, scripts/, mia/config/
# extracted to a Windows temp folder: run from \\wsl.localhost their $PSScriptRoot is provider-qualified and the scripts
# they start with -File refuse it ("The given path's format is not supported"). Prints ONE [PASS]/[FAIL] line; exit 0/1.
set -u
TREE="${1:?usage: win-script-tests.sh <tree> <log> [tests]}"; LOG="${2:?log file}"; shift 2
ps="${GATE_POWERSHELL:-/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe}"
if [ ! -x "$ps" ] || ! command -v wslpath >/dev/null 2>&1; then
  echo "[FAIL] Windows script tests — powershell.exe or wslpath not reachable ($ps): the gate needs WSL interop"; exit 1
fi
want=("$@")
if [ "${#want[@]}" = 0 ]; then
  for f in "$TREE"/deploy/docker/tests/Test-*.ps1; do [ -f "$f" ] && want+=("deploy/docker/tests/$(basename "$f")"); done
fi
wtmp="$("$ps" -NoProfile -NonInteractive -Command '[IO.Path]::GetTempPath()' </dev/null 2>/dev/null | tr -d '\r')"
wdir=""; [ -n "$wtmp" ] && wdir="$(mktemp -d "$(wslpath -u "$wtmp")/mm-gate-ps.XXXXXX" 2>/dev/null)"
# a one-commit git repo: Run-Docker.ps1 (Test-DeployImages) reads the commit id of the folder it runs from.
# mia/market_schedule.py: the ops tools' one hold rule (scripts/mm_policy.py, G9) reads it; without it every day is held
# aiad/requirements: the deploy record's AIAD lock digest (T-1791, DeployEvidence.ps1) is read from this copy's commit
if [ -z "$wdir" ] || ! tar -C "$TREE" -cf - deploy scripts mia/config mia/market_schedule.py aiad/requirements | tar -x -C "$wdir" \
   || ! { git -C "$wdir" init -q && git -C "$wdir" add -A \
          && git -C "$wdir" -c user.name=gate -c user.email=gate@localhost commit -qm "gate copy"; } >/dev/null 2>&1; then
  echo "[FAIL] Windows script tests — could not extract the commit to a Windows temp folder (${wtmp:-no TEMP})"
  [ -n "$wdir" ] && rm -rf "$wdir"; exit 1
fi
: >"$LOG"
# each script takes seconds; 300 s is a hang (24 Oct: a test waited on the machine-wide Run-Docker lock held by the
# nightly snapshot), named in the log instead of a cut-off output with no verdict line
n=0; bad=0
for rel in "${want[@]}"; do
  f="$wdir/$rel"
  n=$((n + 1)); echo "== $(basename "$rel")" >>"$LOG"
  if [ ! -f "$f" ]; then echo "MISSING: $rel" >>"$LOG"; echo "  $(basename "$rel") missing"; bad=$((bad + 1)); continue; fi
  timeout 300 "$ps" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$(wslpath -w "$f")" </dev/null >>"$LOG" 2>&1
  rc=$?
  if [ "$rc" != 0 ]; then
    bad=$((bad + 1))
    if [ "$rc" = 124 ]; then echo "TIMEOUT: $(basename "$rel") still running after 300 s, stopped" >>"$LOG"; echo "  $(basename "$rel") timed out (300 s)"
    else echo "  $(basename "$rel") failed"; fi
  fi
done
rm -rf "$wdir"
if [ "$n" = 0 ]; then echo "[FAIL] Windows script tests — no deploy/docker/tests/Test-*.ps1 to run"; exit 1; fi
if [ "$bad" = 0 ]; then echo "[PASS] Windows script tests — $n scripts passed"; exit 0; fi
echo "[FAIL] Windows script tests — $bad of $n scripts failed"; tail -25 "$LOG"; exit 1
