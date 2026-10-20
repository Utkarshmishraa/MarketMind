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
exec bash "$script" "$@"
