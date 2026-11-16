#!/usr/bin/env bash
# The one way to run a bash script in WSL (owner 20 Oct 2026: "fix it once and for all", known problem 9).
# A script saved by a Windows tool can carry CRLF line endings, which bash reads as part of each line
# ("cd: /mnt/d/MarketMind\r: No such file", "trap: EXIT\r: invalid signal"). This normalises the script to LF in place
# (the repo's .gitattributes keeps *.sh LF anyway) and then runs it, so $0 / BASH_SOURCE / dirname still work.
#   wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh <script> [args...]
# Owner, 16 Nov 2026 ("make sure no running process is left idle"): the script runs at most deploy/ops.conf
# WSL_RUN_MAX_MINUTES (WSL_RUN_LONG_MAX_MINUTES for the scripts named in WSL_RUN_LONG_SCRIPTS: the gates); then it and
# every process it started are ended (TERM, KILL 30 s later) with one plain line and exit 124, so a stuck test cannot
# hold a heavy-run slot forever. MM_WSL_RUN_MAX_MIN=<minutes> sets the limit for one run (0 = no limit).
set -u
script="${1:?usage: wsl-run.sh <script> [args...]}"; shift
if grep -q $'\r' "$script" 2>/dev/null; then
  sed -i 's/\r$//' "$script" && echo "[wsl-run] normalised CRLF -> LF: $script" >&2
fi
conf="${MM_OPS_CONF:-$(dirname "$0")/../deploy/ops.conf}"
conf_value() { sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}[[:space:]]*\$/\1/p" "$conf" 2>/dev/null | tail -1; }
max="${MM_WSL_RUN_MAX_MIN:-}"
if [ -z "$max" ]; then
  max="$(conf_value WSL_RUN_MAX_MINUTES)"; max="${max:-45}"
  case " $(conf_value WSL_RUN_LONG_SCRIPTS) " in *" $(basename "$script") "*)
    max="$(conf_value WSL_RUN_LONG_MAX_MINUTES)"; max="${max:-240}";; esac
fi
case "$max" in ''|*[!0-9.]*|*.*.*|.) max=45;; esac
# MM_WSL_RUN tells a script that this wrapper reclaims memory after it (run-gate.sh then skips its own reclaim)
if [ "$(printf '%s' "$max" | tr -d '0.')" != "" ]; then   # anything but 0 / 0.0: a limit (minutes, decimals allowed)
  # timeout runs the script in its own process group and ends that whole group (the script's test processes too). That
  # group is not the terminal's, so a Ctrl+C, a stop or a closed wsl.exe reaching this wrapper is passed on to it.
  MM_WSL_RUN=1 timeout --kill-after=30 "${max}m" bash "$script" "$@" <&0 &
  tpid=$!
  trap 'kill -TERM "$tpid" 2>/dev/null' INT TERM HUP
  wait "$tpid"; code=$?
  while kill -0 "$tpid" 2>/dev/null; do wait "$tpid"; code=$?; done   # a trapped signal ends the first wait early
  trap - INT TERM HUP
  if [ "$code" = 124 ] || [ "$code" = 137 ]; then
    echo "[wsl-run] ended $(basename "$script") after its ${max} min limit (deploy/ops.conf WSL_RUN_MAX_MINUTES /" \
         "WSL_RUN_LONG_MAX_MINUTES; MM_WSL_RUN_MAX_MIN=0 for no limit): it and its processes were stopped" >&2
    code=124
  fi
else
  MM_WSL_RUN=1 bash "$script" "$@"
  code=$?
fi
# T-1511 (23 Oct: Windows at 96 % while WSL itself used ~3 GB): test and build runs fill the WSL caches up to the
# VM's memory cap, and WSL hands that memory back to Windows only slowly. Reclaim after every run with the one reclaim
# step (T-1671: caches + compaction; root only, nothing is lost). MM_KEEP_CACHE=1 skips it.
if [ "${MM_KEEP_CACHE:-0}" != 1 ] && [ -w "${MM_VM_DIR:-/proc/sys/vm}/drop_caches" ]; then
  sh "$(dirname "$0")/../deploy/docker/wsl-cache-drop.sh" --always || true
fi
exit "$code"
