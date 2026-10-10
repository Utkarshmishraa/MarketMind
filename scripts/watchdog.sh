#!/usr/bin/env bash
# MarketMind watchdog (root, every minute via marketmind-watchdog.timer).
# Detects -> heals (bounded restarts) -> documents (incident report + local-AI analysis).
# Never touches broker orders, credentials or trading rules; advisories never restart anything.
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
STATE=/var/lib/marketmind/watchdog
INCIDENTS=/var/log/marketmind/incidents
mkdir -p "$STATE" "$INCIDENTS"
# Thresholds live in deploy/ops.conf (T-255); the defaults below equal the values written there.
. "$SUITE_DIR/scripts/watchdog-lib.sh"
FAIL_LIMIT="$(conf_get READY_FAIL_LIMIT 3)"        # consecutive failed readiness checks (minutes) before a restart
RESTART_BUDGET="$(conf_get RESTART_BUDGET 3)"      # restarts per unit per rolling hour, then hand over to a human
now=$(date +%s); stamp=$(date +%Y%m%d-%H%M%S)
# T-549: first run of a new WSL instance? Decided before the maintenance exit, so a restart inside a deliberate
# maintenance window is not reported later as an outage. The incident itself is raised below (needs incident()).
instance_new=0
instance_restarted "${MM_INSTANCE_MARKER:-/run/marketmind/instance-started}" "$(ps -o etimes= -p 1 2>/dev/null | tr -dc 0-9)" && instance_new=1
[ -f /var/lib/marketmind/maintenance ] && instance_new=0
# Maintenance (marketmind stop / maintenance on / migrations): deliberate stops are not "failures".
# The flag expires after 2 hours so self-healing can never stay off by accident.
MAINT=/var/lib/marketmind/maintenance
if [ -f "$MAINT" ]; then
  if [ $((now - $(stat -c %Y "$MAINT"))) -lt 7200 ]; then echo "maintenance mode ($(cat "$MAINT" 2>/dev/null)): healing paused"; exit 0; fi
  rm -f "$MAINT"; echo "maintenance flag older than 2 h removed; healing resumed"
fi
ist_hm=$(TZ=Asia/Kolkata date +%H%M); ist_dow=$(TZ=Asia/Kolkata date +%u)
in_session=0
in_market_session "$ist_hm" "$(TZ=Asia/Kolkata date +%F)" "$ist_dow" && in_session=1   # T-374 (M-008)

log() { echo "$*"; }
redact() {
  sed -E 's/((access[_-]?token|api[_-]?key|api[_-]?secret|secret|password|authorization|x-aiad-token|bearer|token)["'"'"' :=]+)[^ ,"'"'"'}]+/\1[REDACTED]/Ig'
}
http() { curl -s -o /dev/null -m "${3:-8}" -w '%{http_code}' ${2:+-H "$2"} "$1" 2>/dev/null || echo 000; }
aiad_token() { cat /var/lib/aiad/AIAD/session_token 2>/dev/null; }

incident() { # unit kind summary
  local unit="$1" kind="$2" summary="$3" file="$INCIDENTS/$stamp-$1-$2.md"
  {
    echo "# Incident: $unit — $kind"
    echo; echo "- When: $(TZ=Asia/Kolkata date '+%Y-%m-%d %H:%M:%S IST')"
    echo "- Summary: $summary"
    echo "- Unit state: $(systemctl is-active "$unit" 2>/dev/null) · restarts (systemd): $(systemctl show "$unit" -p NRestarts --value 2>/dev/null)"
    echo "- Watchdog restarts in the last hour: $(recent_restarts "$unit")"
    echo; echo '## Health endpoints'; echo '```'
    for check in "${CHECKS[@]}"; do IFS='|' read -r u url hdr ready <<<"$check"; printf '%-18s %s%s\n' "$u" "$(http "$url" "$hdr" 5)" "${ready:+ ready=$(http "$ready" "$hdr" 5)}"; done
    curl -s -m 5 http://127.0.0.1:8001/health 2>/dev/null | redact; echo
    # T-261: the readiness answers name the failing loops (failed / stale heartbeat) and the database state.
    for ready_url in http://127.0.0.1:8001/health/ready http://127.0.0.1:8002/health/ready; do
      echo "$ready_url:"; curl -s -m 5 "$ready_url" 2>/dev/null | redact; echo
    done
    echo '```'; echo; echo '## Listening ports'; echo '```'
    ss -ltnH 2>/dev/null | awk '{print $4}' | grep -E ':(3000|3100|4173|8000|8001|8002|8003|8766|11434)$' | sort -u
    echo '```'; echo; echo '## Resources'; echo '```'
    free -m | head -2; df -h / | tail -1; uptime
    echo '```'; echo; echo "## Last log lines ($unit)"; echo '```'
    journalctl -u "$unit" -n 150 --no-pager -o short-iso 2>/dev/null | redact | tail -150
    echo '```'
  } > "$file"
  chmod 644 "$file"   # redacted; readable by the operator's WSL user
  log "INCIDENT $unit $kind: $summary -> $file"
  # Local-AI analysis runs as its own transient unit so this check never blocks.
  systemd-run --quiet --collect --unit="marketmind-ai-$stamp-$unit" -p TimeoutStartSec=240 \
    "$SUITE_DIR/scripts/ai-diagnose.sh" "$file" >/dev/null 2>&1 || true
}

recent_restarts() { local f="$STATE/$1.restarts"; [ -f "$f" ] || { echo 0; return; }; awk -v t=$((now-3600)) '$1>t' "$f" | wc -l; }
heal() { # unit reason
  local unit="$1" reason="$2"
  if [ "$(recent_restarts "$unit")" -ge "$RESTART_BUDGET" ]; then
    if [ ! -f "$STATE/$unit.gaveup" ] || [ $((now - $(cat "$STATE/$unit.gaveup"))) -gt 3600 ]; then
      echo "$now" > "$STATE/$unit.gaveup"
      incident "$unit" needs-human "$reason; restart budget ($RESTART_BUDGET/hour) used up — not restarting again. Investigate with the report below."
    fi
    return
  fi
  # Back-off (ops.conf RESTART_BACKOFF_SECONDS): a unit that keeps failing is not restarted every minute.
  local last hold; last="$(tail -1 "$STATE/$unit.restarts" 2>/dev/null)"
  hold="$(backoff_wait_seconds "$(recent_restarts "$unit")" $(( now - ${last:-0} )))"
  if [ "${last:-0}" -gt 0 ] && [ "$hold" -gt 0 ]; then log "backoff $unit: next restart allowed in ${hold}s ($reason)"; return; fi
  is_required "$unit" || reason="ADVISORY service (not required for the platform): $reason"
  incident "$unit" auto-restart "$reason; restarting"
  systemctl reset-failed "$unit" 2>/dev/null; systemctl restart "$unit"
  echo "$now" >> "$STATE/$unit.restarts"
  log "HEALED $unit: restarted ($reason)"
}

# unit|health URL|optional header|optional readiness URL (T-261: probed first; 404 on an older build -> health URL)
token="$(aiad_token)"
header_file="$(mktemp /run/marketmind-watchdog-aiad-header.XXXXXX)" || exit 1
chmod 600 "$header_file" || { rm -f -- "$header_file"; exit 1; }
printf 'x-aiad-token: %s\n' "$token" > "$header_file" || { rm -f -- "$header_file"; exit 1; }
unset token
trap 'rm -f -- "$header_file"' EXIT
CHECKS=(
  "mia-athena|http://127.0.0.1:8000/health|"
  "mia-orchestrator|http://127.0.0.1:8001/health||http://127.0.0.1:8001/health/ready"
  "mia-tracker|http://127.0.0.1:8002/api/tracker/status||http://127.0.0.1:8002/health/ready"
  "mia-client|http://127.0.0.1:3000/dashboard|"
  "aiad-api|http://127.0.0.1:8766/v1/health|@${header_file}"
  "aiad-web|http://127.0.0.1:3100/|"
  "mia-insight|http://127.0.0.1:4173/|"
  "mia-insight-data|http://127.0.0.1:8004/health|"
  "mia-collector|http://127.0.0.1:8005/health|"     # OPTIONAL signal collector: healed/reported only if installed and enabled
  "mia-lan-gateway|http://127.0.0.1:3001/login|" # OPTIONAL home Wi-Fi gateway (T-231/T-445): only if installed and enabled
)

# T-549: the WSL instance (systemd, every service) started anew during the market session: on 9 Oct the keep-alive
# was lost and Ubuntu restarted ~26 times 13:52-14:41 without one incident inside WSL. Report it (never a restart).
if [ "$instance_new" = 1 ] && [ "$in_session" = 1 ]; then
  incident wsl-instance restarted "The WSL instance started during the market session (systemd up since $(ps -o lstart= -p 1 2>/dev/null | xargs)): every service was restarted with it. Check that the keep-alive logon task MarketMind-WSL-KeepAlive is Running (Windows: Get-ScheduledTask MarketMind-WSL-KeepAlive) and the Windows watchdog log %LOCALAPPDATA%\\MarketMind\\wsl-watchdog.log."
fi

summary=(); required_bad=()
for check in "${CHECKS[@]}"; do
  IFS='|' read -r unit url hdr ready <<<"$check"
  systemctl cat "$unit.service" >/dev/null 2>&1 || continue          # not installed here
  [ "$(systemctl is-enabled "$unit" 2>/dev/null)" = enabled ] || continue         # deliberately off
  state="$(systemctl is-active "$unit" 2>/dev/null)"
  # F-01-06: activating/deactivating are transitions (a deliberate stop/restart); systemd ends a stuck one itself.
  if [ "$state" != active ] && [ "$state" != activating ] && [ "$state" != deactivating ]; then
    # T-374 (M-008): inside the market session even a dead process must stay dead for FAIL_LIMIT consecutive minutes
    # (health down AND process absent) before a restart; outside the session it is healed at once as before.
    if [ "$in_session" = 1 ]; then
      fails=$(( $(cat "$STATE/$unit.fails" 2>/dev/null || echo 0) + 1 )); echo "$fails" > "$STATE/$unit.fails"
      summary+=("$unit=$state($fails/$FAIL_LIMIT)"); is_required "$unit" && required_bad+=("$unit")
      if [ "$fails" -ge "$FAIL_LIMIT" ]; then rm -f "$STATE/$unit.fails"; heal "$unit" "service is $state and health is down for $FAIL_LIMIT minutes (in session)"; fi
      continue
    fi
    heal "$unit" "service is $state"; summary+=("$unit=$state"); is_required "$unit" && required_bad+=("$unit"); continue
  fi
  if [ -n "${ready:-}" ]; then code="$(probe_ready "$ready" "$url" "$hdr" 10)"; else code="$(probe "$url" "$hdr" 10)"; fi
  if [ "$code" = 200 ]; then rm -f "$STATE/$unit.fails"; summary+=("$unit=ok"); continue; fi
  is_required "$unit" && required_bad+=("$unit")
  fails=$(( $(cat "$STATE/$unit.fails" 2>/dev/null || echo 0) + 1 )); echo "$fails" > "$STATE/$unit.fails"
  what="HTTP $code"; [ "$code" = 599 ] && what="NOT READY (/health/ready 503 or ready=false: failed or stale worker, or database not answering)"
  summary+=("$unit=$([ "$code" = 599 ] && echo notready || echo "http$code")($fails/$FAIL_LIMIT)")
  if [ "$fails" -ge "$FAIL_LIMIT" ]; then
    if [ "$in_session" = 1 ]; then
      # T-374 (M-008): the process is present: a slow or failing health answer in market hours is reported, never a
      # restart (a restart discards the live in-memory state). Report once an hour; the process is healed only if it dies.
      if [ ! -f "$STATE/$unit.session-hold" ] || [ $((now - $(cat "$STATE/$unit.session-hold"))) -ge 3600 ]; then
        echo "$now" > "$STATE/$unit.session-hold"
        incident "$unit" session-hold "health check: $what for $fails minutes, but the process is running and the market session is open: NOT restarting (restart only if the process is absent)."
      fi
      log "session-hold $unit: $what (no restart in market hours while the process runs)"
    else
      rm -f "$STATE/$unit.fails"; heal "$unit" "health check: $what for $FAIL_LIMIT minutes"
    fi
  fi
done

# ── Advisories (report once per window, never restart) ───────────────────────
advise() { # key minimum-seconds-between unit summary
  local f="$STATE/advice-$1"
  if [ ! -f "$f" ] || [ $((now - $(cat "$f"))) -ge "$2" ]; then echo "$now" > "$f"; incident "$3" "$1" "$4"; fi
}
if is_trading_day "$(TZ=Asia/Kolkata date +%F)" "$ist_dow" && [ "$ist_hm" -ge 0800 ] && [ "$ist_hm" -le 1545 ]; then   # R-095: holiday-aware
  kite="$(curl -s -m 10 http://127.0.0.1:8000/broker/kite/status 2>/dev/null | jq -r 'if .tokenValid then "valid" elif .hasAccessToken then "expired" else "missing" end' 2>/dev/null)"
  case "$kite" in expired|missing) advise kite-token 3600 mia-athena "Kite session is $kite on a market day: live prices and charts are stale. Log in again: dashboard -> Settings -> Connect Zerodha." ;; esac
fi
platform="$(curl -s -m 8 http://127.0.0.1:8001/health 2>/dev/null)"
degraded="$(echo "$platform" | jq -r 'to_entries | map(select(.value=="degraded" or .value=="unreachable" or .value=="down")) | map(.key) | join(",")' 2>/dev/null)"
[ -n "$degraded" ] && advise "degraded-$degraded" 3600 mia-orchestrator "Platform health reports degraded/unreachable: $degraded"
free_gb=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
[ "${free_gb:-99}" -lt 3 ] && advise low-disk 21600 mia-orchestrator "Only ${free_gb} GB free on the WSL disk"
# T-216: a failed after-close batch run is reported, never restarted here (the next timer / on-boot run retries).
# The detail (job, reason, attempts, missing F&O ban list + manual load route) comes from the Orchestrator.
if [ "$(systemctl is-failed mia-batches.service 2>/dev/null)" = failed ]; then
  batch_detail="$(curl -s -m 8 http://127.0.0.1:8001/api/orchestrator/batch-health 2>/dev/null | jq -r '[.alerts[]? | select(.severity=="INCIDENT") | .message] | join(" | ")' 2>/dev/null)"
  advise batch-failed 21600 mia-batches "After-close batch run failed. ${batch_detail:-See the Batch page (/batches) and journalctl -u mia-batches.}"
fi

# T-445 (01 F19): a timer that has not fired for longer than its period + 5 minutes is reported (advisory, never a
# restart). Weekday-only timers use 4 days so a weekend plus one holiday stays quiet. timer|period seconds
TIMERS=(
  "aiad-knowledge-intake|120"
  "marketmind-disk-guard|86400"
  "marketmind-preopen-check|345600"
  "marketmind-session-bundle|345600"
  "mia-ban-list|345600"
  "mia-batches|345600"
  "mia-recorder|345600"
)
# timer_overdue LAST_TRIGGER_EPOCH PERIOD_SECONDS NOW_EPOCH - 0 when the last trigger is older than period + 300 s.
# An unknown last trigger (0 / empty: never fired since boot) is not judged.
timer_overdue() {
  local last="${1:-0}" period="$2" at="$3"
  [ "${last:-0}" -gt 0 ] 2>/dev/null || return 1
  [ $(( at - last )) -gt $(( period + 300 )) ]
}
for t in "${TIMERS[@]}"; do
  IFS='|' read -r tname tperiod <<<"$t"
  systemctl cat "$tname.timer" >/dev/null 2>&1 || continue
  [ "$(systemctl is-enabled "$tname.timer" 2>/dev/null)" = enabled ] || continue
  last_s="$(systemctl show "$tname.timer" -p LastTriggerUSec --value --timestamp=unix 2>/dev/null | tr -dc 0-9)"
  if timer_overdue "${last_s:-0}" "$tperiod" "$now"; then
    advise "timer-$tname" 21600 "$tname.service" "Timer $tname.timer last fired $(( (now - last_s) / 60 )) minutes ago (period $(( tperiod / 60 )) min + 5 min): check 'systemctl list-timers $tname.timer'."
  fi
done

# "platform" reflects REQUIRED services only: AIAD / Insight copies / the optional collector never degrade it.
printf '{"checked_at":"%s","written_at":"%s","results":"%s","platform":"%s","required_failing":"%s"}\n' "$(date -Is)" "$(date -Is)" "${summary[*]}" \
  "$([ "${#required_bad[@]}" -eq 0 ] && echo ok || echo degraded)" "${required_bad[*]:-}" > /var/lib/marketmind/status.json
# Quiet when healthy: one line per run is enough for the log terminal.
log "check: ${summary[*]}"
# T-251 (R-077): incident files are archived (compressed, checksummed, verified) BEFORE they leave the folder, once a
# day; if the archive step fails nothing is deleted. Replaces the old `find ... -mtime +30 -delete`.
if [ "$(cat /var/lib/marketmind/incident-archive.day 2>/dev/null)" != "$(date +%F)" ]; then
  if python3 "$SUITE_DIR/scripts/mm_logs.py" archive-incidents >/dev/null 2>&1; then date +%F > /var/lib/marketmind/incident-archive.day; fi
fi
