#!/usr/bin/env bash
# T-518 One Ollama (user decision 9 Oct 2026: the WSL ollama.service serves, nothing else).
# A Windows ollama.exe reached through WSL mirrored networking holds 127.0.0.1:11434; the WSL ollama.service then
# failed every start with "bind: address already in use" and systemd restarted it forever (3361 restarts), while
# health stayed green because it only asked the port.
#   ollama-port-guard.sh pre-start   ExecStartPre of ollama.service: refuse (exit 1, clear message) when something
#                                    already answers or listens on 127.0.0.1:11434 before our service has started.
#   ollama-port-guard.sh owner       Who serves 127.0.0.1:11434: prints WSL (exit 0), FOREIGN (exit 2) or NONE (exit 1).
#                                    WSL = the listener is ollama.service's own process; FOREIGN = the API answers but
#                                    no ollama.service process listens inside WSL (Windows app, or a stray `ollama serve`).
#                                    As non-root, ss cannot name the listener's process; an active unit then counts as WSL.
set -uo pipefail
PORT="${OLLAMA_GUARD_PORT:-11434}"
URL="http://127.0.0.1:$PORT/api/version"

answers() { curl -fsS -m 2 "$URL" >/dev/null 2>&1; }
# PIDs listening on the port inside this WSL network namespace (a Windows listener under mirrored networking is not
# visible here, which is exactly how a foreign Ollama is told apart).
listener_pids() { ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u; }
unit_pids() {  # every process of ollama.service (the main `ollama serve` and its runners)
  local main; main="$(systemctl show ollama -p MainPID --value 2>/dev/null)"
  [ -n "$main" ] && [ "$main" != 0 ] && echo "$main"
  systemctl show ollama -p ControlGroup --value 2>/dev/null | while read -r cg; do
    [ -n "$cg" ] && cat "/sys/fs/cgroup$cg/cgroup.procs" 2>/dev/null
  done
}

case "${1:-owner}" in
  pre-start)
    held="$(listener_pids | paste -sd, -)"
    if answers || [ -n "$held" ]; then
      if [ -n "$held" ]; then who="by pid $held inside WSL"; else who="outside WSL (probably the Windows Ollama app)"; fi
      echo "ollama-port-guard: 127.0.0.1:$PORT is already held $who." >&2
      echo "ollama-port-guard: MarketMind runs exactly one Ollama, the WSL ollama.service (T-518). Stop the other one (Windows: quit Ollama from the tray and remove it from Windows Startup; WSL: stop the stray process), then: systemctl reset-failed ollama; systemctl start ollama" >&2
      exit 1
    fi
    exit 0 ;;
  owner)
    if ! answers; then echo NONE; exit 1; fi
    # Nobody listens inside WSL, yet the port answers: the server is outside WSL (mirrored networking).
    if [ -z "$(ss -ltnH "sport = :$PORT" 2>/dev/null)" ]; then echo FOREIGN; exit 2; fi
    pids="$(listener_pids)"
    if [ -z "$pids" ]; then  # not root: ss cannot name another user's process, so trust the unit state
      if systemctl is-active --quiet ollama 2>/dev/null; then echo WSL; exit 0; fi
      echo FOREIGN; exit 2
    fi
    mine="$(unit_pids | sort -u)"
    for pid in $pids; do
      if printf '%s\n' "$mine" | grep -qx "$pid"; then echo WSL; exit 0; fi
    done
    echo FOREIGN; exit 2 ;;
  *) echo "Usage: ollama-port-guard.sh pre-start|owner" >&2; exit 64 ;;
esac
