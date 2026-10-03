#!/usr/bin/env bash
# One VS Code terminal per project: status table, then the live combined log of every server in it.
#   bash scripts/watch-stack.sh mia    -> Athena, Orchestrator, Tracker, Client, Insight + watchdog
#   bash scripts/watch-stack.sh aiad   -> AIAD API, AIAD Web
# Servers run under systemd 24x7; this only watches (closing VS Code never stops a server).
set -u
case "${1:-mia}" in
  mia)  title="MIA servers"; units=(mia-athena:8000:/health mia-orchestrator:8001:/health mia-tracker:8002:/api/tracker/status mia-client:3000:/dashboard mia-insight:4173:) ; extra=(marketmind-watchdog) ;;
  aiad) title="AIAD servers"; units=(aiad-api:8766: aiad-web:3100:/) ; extra=() ;;
  *) echo "usage: watch-stack.sh mia|aiad"; exit 2 ;;
esac
printf '\033]0;%s\007' "$title"

table() {
  printf '\033[1m%-18s %-6s %-9s %-5s %-8s %s\033[0m\n' SERVER PORT STATE HTTP RESTARTS SINCE
  for spec in "${units[@]}"; do
    IFS=: read -r unit port path <<<"$spec"
    systemctl list-unit-files "$unit.service" >/dev/null 2>&1 || continue
    state="$(systemctl is-active "$unit")"; restarts="$(systemctl show "$unit" -p NRestarts --value)"
    since="$(systemctl show "$unit" -p ActiveEnterTimestamp --value | awk '{print $2, $3}')"
    http='-'; [ -n "$path" ] && http="$(curl -s -o /dev/null -m 4 -w '%{http_code}' "http://127.0.0.1:$port$path")"
    colour=32; { [ "$state" != active ] || { [ "$http" != 200 ] && [ "$http" != '-' ]; }; } && colour=31
    printf "\033[${colour}m%-18s %-6s %-9s %-5s %-8s %s\033[0m\n" "$unit" ":$port" "$state" "$http" "${restarts:-0}" "$since"
  done
}
oneline() {
  local out=() spec unit state
  for spec in "${units[@]}"; do
    IFS=: read -r unit _ _ <<<"$spec"; systemctl list-unit-files "$unit.service" >/dev/null 2>&1 || continue
    state="$(systemctl is-active "$unit")"; [ "$state" = active ] && out+=("${unit#*-} ok") || out+=("${unit#*-} ${state^^}")
  done
  printf '\033[1;36m── %s %s · %s ──\033[0m\n' "$(TZ=Asia/Kolkata date +%H:%M)" "$title" "$(IFS=' · '; echo "${out[*]}")"
}

printf '\033[1m%s — %s IST\033[0m\n' "$title" "$(TZ=Asia/Kolkata date '+%a %d %b %H:%M')"
table
if [ "$1" = mia ]; then
  echo; echo "Dashboard http://127.0.0.1:3000 · Orchestrator http://127.0.0.1:3000/orchestrator · incidents: marketmind incidents"
else
  echo; echo "AIAD http://127.0.0.1:3100 (AI models, runtime, research and data)"
fi
echo
# Status line every minute, interleaved with the logs.
( while sleep 60; do oneline; done ) &
args=(); for spec in "${units[@]}"; do args+=(-u "${spec%%:*}"); done; for u in "${extra[@]}"; do args+=(-u "$u"); done
# Colour each line by its server so the combined stream stays readable.
journalctl -f -n 40 -o short-iso --no-hostname "${args[@]}" | awk '
  /mia-athena/{c="\033[36m"} /mia-orchestrator/{c="\033[33m"} /mia-tracker/{c="\033[35m"} /mia-client/{c="\033[34m"}
  /mia-insight/{c="\033[37m"} /marketmind-watchdog|marketmind-ai/{c="\033[1;32m"} /aiad-api/{c="\033[36m"} /aiad-web/{c="\033[34m"}
  /INCIDENT|HEALED|ERROR|Traceback|Exception|FAIL/{c="\033[1;31m"}
  {print c $0 "\033[0m"; fflush()}'
