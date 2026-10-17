#!/usr/bin/env bash
# Pure helpers of scripts/watchdog.sh (T-255), sourced so tests/ops/test_watchdog_lib.sh can exercise them without
# systemd. Needs: $SUITE_DIR (or $OPS_CONF), curl, jq.

# conf_get KEY DEFAULT - value from deploy/ops.conf (one place for every threshold), else the default.
conf_get() {
  local file="${OPS_CONF:-${SUITE_DIR:-.}/deploy/ops.conf}" v
  v="$(grep -E "^$1=" "$file" 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'\$//")"
  echo "${v:-$2}"
}

# is_required UNIT - units whose failure makes the platform degraded. AIAD, the Insight copies and the optional
# signal collector are advisory (R-069): they are healed and reported but never mark the platform degraded.
is_required() { case "$1" in mia-athena|mia-orchestrator|mia-tracker|mia-client|mia-insight-data) return 0 ;; *) return 1 ;; esac; }

# probe URL [HEADER] [TIMEOUT] - prints the HTTP code; prints 599 when a 200 answer is JSON that says "ready": false
# (WS-A /health: failed worker, unwritable database). So the watchdog restarts on failed READINESS, not only on
# a dead process or non-200.
probe() {
  local out code body
  out="$(curl -s -m "${3:-10}" -w '\n%{http_code}' ${2:+-H "$2"} "$1" 2>/dev/null)" || { echo 000; return; }
  code="${out##*$'\n'}"; body="${out%$'\n'*}"
  if [ "$code" = 200 ] && [ "${body:0:1}" = "{" ] && printf '%s' "$body" | jq -e 'type=="object" and (.ready == false)' >/dev/null 2>&1; then echo 599; else echo "$code"; fi
}

# probe_ready READY_URL FALLBACK_URL [HEADER] [TIMEOUT] - T-261: the service's own /health/ready decides.
# 200 -> 200; 503 (a required loop is failed/stale or the database does not answer) -> 599, the same "not ready" code
# probe() gives for {"ready": false}; 404/405 (an older build without the route) -> the old probe of FALLBACK_URL;
# anything else (000 no answer, 500 ...) passes through. Readiness does not depend on the market session (the loops
# beat around the clock), so a warm-up hour never reads as "not ready"; the watchdog's in-session hold still applies.
probe_ready() {
  local code
  code="$(probe "$1" "${3:-}" "${4:-10}")"
  case "$code" in
    200|599) echo "$code" ;;
    503) echo 599 ;;
    404|405) probe "$2" "${3:-}" "${4:-10}" ;;
    *) echo "$code" ;;
  esac
}

# backoff_wait_seconds RESTARTS_IN_LAST_HOUR SECONDS_SINCE_LAST_RESTART - seconds still to wait (0 = restart now).
# RESTART_BACKOFF_SECONDS (ops.conf) lists the minimum gap before the 1st, 2nd, 3rd ... restart in the hour.
backoff_wait_seconds() {
  local n="$1" since="$2" list gap i=0
  read -r -a list <<<"$(conf_get RESTART_BACKOFF_SECONDS "0 120 600")"
  [ "$n" -ge "${#list[@]}" ] && i=$(( ${#list[@]} - 1 )) || i=$n
  gap="${list[$i]:-0}"
  [ "$since" -ge "$gap" ] && echo 0 || echo $(( gap - since ))
}

# session_window DATE - "HHMM HHMM": [open, close) of F&O continuous trading on DATE from mia/config/session_schedule.yaml
# (scripts/mm_policy.py fo-window, T-906 SSOT-07: past the cash close since the 3 Aug 2026 closing auction). Empty when the
# schedule cannot say. No clock literal here: the schedule is the one home of session times.
session_window() {
  local policy="${SUITE_DIR:-.}/scripts/mm_policy.py"
  [ -r "$policy" ] || return 1
  python3 "$policy" fo-window --date "$1" 2>/dev/null | grep -E '^[0-9]{4} [0-9]{4}$'
}

# in_market_session HHMM DATE ISO_DOW - 0 inside the F&O session of DATE (session_window) on an NSE trading day (T-374,
# M-008): the watchdog does not restart a service that still has a process in this window, however slow its health
# answers are. T-906: an unknown window holds the whole trading day (the safe side: a dead process is still restarted).
in_market_session() {
  is_trading_day "$2" "$3" || return 1
  local w open=0 close=2400
  w="$(session_window "$2")"
  [ -n "$w" ] && read -r open close <<<"$w"
  [ "$(( 10#$1 ))" -ge "$(( 10#$open ))" ] && [ "$(( 10#$1 ))" -lt "$(( 10#$close ))" ]
}

# is_trading_day DATE(YYYY-MM-DD) ISO_DOW(1=Mon..7=Sun) - 0 on an NSE trading day: weekday and not listed in the
# holiday calendar (CALENDAR_FILE in ops.conf, default mia/config/market_calendar.json; MARKET_CALENDAR overrides for
# tests). A missing/unreadable calendar means weekdays only (the advisory then behaves as before: noise at worst).
is_trading_day() {
  [ "$2" -le 5 ] || return 1
  local cal="${MARKET_CALENDAR:-${SUITE_DIR:-.}/$(conf_get CALENDAR_FILE mia/config/market_calendar.json)}" rc
  [ -r "$cal" ] || return 0
  jq -e --arg d "$1" '((.holidays // []) | index($d)) == null' "$cal" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq 1 ] && return 1      # jq exit 1 = the date is a listed holiday; any other failure = unreadable = trading day
  return 0
}

# instance_restarted MARKER PID1_AGE_SECONDS - 0 on the first watchdog run of a new WSL instance. T-549: MARKER lives in
# /run, a tmpfs that belongs to the running instance, so it is gone after every distro restart (keep-alive lost,
# wsl --terminate/--shutdown, reboot) even when the WSL VM and its kernel boot id stay. A missing marker alone is not
# enough: systemd (PID 1) must also have started within the last 15 minutes, so the first run after this check was
# deployed (marker never written, instance up for hours) is not reported as a restart. The marker is always written.
instance_restarted() {
  local marker="$1" age="${2:-}" was_missing=1
  [ -f "$marker" ] && was_missing=0
  if [ "$was_missing" = 1 ]; then mkdir -p "$(dirname "$marker")" 2>/dev/null && date -Is > "$marker" 2>/dev/null; fi
  [ "$was_missing" = 1 ] && [ -n "$age" ] && [ "$age" -le 900 ] 2>/dev/null
}
