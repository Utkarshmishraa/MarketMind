#!/usr/bin/env bash
# Live view of the Project Insight (NSE/FYERS) feed exactly as the Orchestrator receives it.
# Read-only: it only calls the Orchestrator's existing endpoints. Refreshes every 30 s.
set -u
printf '\033]0;insight feed\007'
while :; do
  clear
  printf '\033[1mProject Insight feed via Orchestrator — %s IST\033[0m\n\n' "$(TZ=Asia/Kolkata date '+%a %d %b %H:%M:%S')"
  feed="$(curl -s -m 15 http://127.0.0.1:8001/api/providers/fyers/market/indices 2>/dev/null)"
  if [ -z "$feed" ] || ! echo "$feed" | jq -e . >/dev/null 2>&1; then
    echo "Feed unavailable (Orchestrator down or Insight API unreachable)."
  else
    echo "$feed" | jq -r '"Upstream: \(.source)   Verdict: \(.orchestrator.status // "?") (\(.orchestrator.mode // "?"))"'
    echo "$feed" | jq -r '"Source time: " + ((.indices[0].timestamp // "") | if . == "" then "not supplied (off-market / stale)" else . end)'
    echo
    printf '\033[1m%-28s %12s %9s %12s %12s\033[0m\n' INDEX LAST CHANGE LOW HIGH
    echo "$feed" | jq -r '.indices[] | [.name, .last, .percent_change, .low, .high] | @tsv' | while IFS=$'\t' read -r n l p lo hi; do
      colour=32; case "$p" in -*) colour=31 ;; esac
      printf "%-28s %12s \033[${colour}m%8s%%\033[0m %12s %12s\n" "$n" "$l" "$p" "$lo" "$hi"
    done
    echo
    echo "$feed" | jq -r '"India VIX: \(.vix.current) (\(.vix.percent_change)%)   Breadth: \(.breadth.advances) up / \(.breadth.declines) down"'
  fi
  echo
  curl -s -m 8 http://127.0.0.1:8001/api/orchestrator/providers 2>/dev/null \
    | jq -r '.[] | "Provider \(.source): \(.status)  latency \(.latency_ms)ms  \(.last_error // "")"' 2>/dev/null
  sleep 30
done
