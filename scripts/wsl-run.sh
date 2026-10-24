#!/usr/bin/env bash
# The one way to run a bash script in WSL (owner 20 Oct 2026: "fix it once and for all", known problem 9).
# A script saved by a Windows tool can carry CRLF line endings, which bash reads as part of each line
# ("cd: /mnt/d/MarketMind\r: No such file", "trap: EXIT\r: invalid signal"). This normalises the script to LF in place
# (the repo's .gitattributes keeps *.sh LF anyway) and then runs it, so $0 / BASH_SOURCE / dirname still work.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh <script> [args...]
set -u
script="${1:?usage: wsl-run.sh <script> [args...]}"; shift
if grep -q $'\r' "$script" 2>/dev/null; then
  sed -i 's/\r$//' "$script" && echo "[wsl-run] normalised CRLF -> LF: $script" >&2
fi
# MM_WSL_RUN tells a script that this wrapper reclaims memory after it (run-gate.sh then skips its own reclaim)
MM_WSL_RUN=1 bash "$script" "$@"
code=$?
# T-1511 (23 Oct: Windows at 96 % while WSL itself used ~3 GB): test and build runs fill the WSL caches up to the
# VM's memory cap, and WSL hands that memory back to Windows only slowly. Reclaim after every run with the one reclaim
# step (T-1671: caches + compaction; root only, nothing is lost). MM_KEEP_CACHE=1 skips it.
if [ "${MM_KEEP_CACHE:-0}" != 1 ] && [ -w "${MM_VM_DIR:-/proc/sys/vm}/drop_caches" ]; then
  sh "$(dirname "$0")/../deploy/docker/wsl-cache-drop.sh" --always || true
fi
exit "$code"
