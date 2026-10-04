#!/usr/bin/env bash
# Live log of one MIA service for a VS Code split terminal (run inside WSL).
#   bash scripts/dev/watch-service.sh <athena|orchestrator|tracker|client|insight> [port]
# The service itself runs under systemd (24x7, auto-restart); this terminal only attaches to it,
# so closing VS Code never stops a server.
set -u
name="$1"; port="${2:-}"; unit="mia-$name"
title="$name${port:+ :$port}"
printf '\033]0;%s\007' "$title"
while :; do
  state="$(systemctl is-active "$unit" 2>/dev/null)"
  since="$(systemctl show "$unit" -p ActiveEnterTimestamp --value 2>/dev/null)"
  restarts="$(systemctl show "$unit" -p NRestarts --value 2>/dev/null)"
  printf '\033[1;36m── %s · %s · since %s · restarts %s ──\033[0m\n' "$title" "${state:-unknown}" "${since:-?}" "${restarts:-0}"
  if [ "$state" != active ]; then
    printf '\033[33mNot running. Start everything with the desktop launcher, or: wsl -u root -- systemctl start %s\033[0m\n' "$unit"
    sleep 10
    continue
  fi
  # Follows across service restarts; ends only if journald itself restarts.
  journalctl -u "$unit" -f -n 80 -o short-iso --no-hostname
  sleep 2
done
