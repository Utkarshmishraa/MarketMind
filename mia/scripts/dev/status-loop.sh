#!/usr/bin/env bash
# One-screen status of every MIA server, refreshed every 15 s (VS Code "Status" terminal, inside WSL).
set -u
code() { curl -s -o /dev/null -m 4 -w '%{http_code}' "$1" 2>/dev/null || echo 000; }
row() { # unit port url
  local unit="$1" port="$2" url="$3" state restarts since http colour
  state="$(systemctl is-active "$unit" 2>/dev/null)"; restarts="$(systemctl show "$unit" -p NRestarts --value 2>/dev/null)"
  since="$(systemctl show "$unit" -p ActiveEnterTimestamp --value 2>/dev/null | awk '{print $2, $3}')"
  http="$( [ -n "$url" ] && code "$url" || echo '-')"
  colour='32'; { [ "$state" != active ] || { [ "$http" != 200 ] && [ "$http" != '-' ]; }; } && colour='31'
  printf "\033[${colour}m%-18s %-6s %-9s %-6s %-8s %s\033[0m\n" "$unit" ":$port" "${state:-?}" "$http" "${restarts:-0}" "${since:-}"
}
printf '\033]0;status\007'
while :; do
  clear
  printf '\033[1mMarket Inteli Assist — %s IST\033[0m   (servers run under systemd; these terminals only watch)\n\n' "$(TZ=Asia/Kolkata date '+%a %d %b %H:%M:%S')"
  printf '\033[1m%-18s %-6s %-9s %-6s %-8s %s\033[0m\n' SERVICE PORT STATE HTTP RESTARTS SINCE
  row mia-athena 8000 http://127.0.0.1:8000/health
  row mia-orchestrator 8001 http://127.0.0.1:8001/health
  row mia-tracker 8002 http://127.0.0.1:8002/api/tracker/status
  row mia-client 3000 http://127.0.0.1:3000/dashboard
  systemctl list-unit-files mia-insight.service >/dev/null 2>&1 && row mia-insight 4173 ''
  echo
  health="$(curl -s -m 5 http://127.0.0.1:8001/health 2>/dev/null)"
  if [ -n "$health" ]; then
    echo "$health" | jq -r '"Platform: \(.platform)   Insight: \(.insight)   Kite: \(.zerodha)   Tracker: \(.tracker)   Telegram: \(.telegram)"' 2>/dev/null
  else echo "Orchestrator /health unreachable"; fi
  kite="$(curl -s -m 8 http://127.0.0.1:8000/broker/kite/status 2>/dev/null | jq -r 'if .tokenValid then "valid" elif .hasAccessToken then "EXPIRED — log in again in Settings" else "not connected" end' 2>/dev/null)"
  echo "Kite session: ${kite:-unknown}"
  curl -s -m 3 http://127.0.0.1:11434/api/version >/dev/null 2>&1 && echo "Ollama (local AI): up" || echo "Ollama (local AI): not responding"
  echo; echo "Dashboard: http://localhost:3000   Orchestrator: http://localhost:3000/orchestrator"
  sleep 15
done
