#!/usr/bin/env bash
# Cold-start drill (T-332, R-097): after MarketMind is launched, with NO browser open, is everything that should run
# actually running and healthy? Every check prints PASS / FAIL / WARN / SKIP with the reason; the exit status is 1 when
# any FAIL, 0 otherwise (WARN = advisory or token-dependent, SKIP = not applicable on this machine).
#
#   marketmind drill coldstart [--restart] [--wait SECONDS]      (or: wsl -u root -- bash scripts/coldstart_drill.sh ...)
#
# Read-only by default (systemctl show/is-active, loopback GETs, reading status files). Nothing is started, stopped or
# changed, no Kite call is made by this script, no credential or token file is read.
# --restart (dev machine only, root, outside the change freeze): simulates a cold start first, the same way
#   scripts/Start-MarketMind.ps1 launches it: stop marketmind.target + the MIA units, then
#   `systemctl start marketmind.target mia-athena mia-orchestrator mia-tracker mia-client aiad-api aiad-web
#   marketmind-watchdog.timer`, then the launch-time tasks (launch_tasks.py). Refused on a live machine and inside
#   the freeze window (08:30-15:45 IST on an NSE trading day). The watchdog is paused (maintenance flag) while it runs.
# Scheduler behaviour over a simulated day is proven separately, without waiting: tests/ops/test_scheduler_clockdrill.py.
set -uo pipefail
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd:)"; export PATH
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
MAINT=/var/lib/marketmind/maintenance
WAIT=150; RESTART=0
while [ $# -gt 0 ]; do
  case "$1" in
    --restart) RESTART=1 ;;
    --wait) WAIT="${2:-150}"; shift ;;
    -h|--help) sed -n 2,18p "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "Usage: coldstart_drill.sh [--restart] [--wait SECONDS]"; exit 2 ;;
  esac
  shift
done

PASS=0; FAIL=0; WARN=0; SKIP=0
c() { [ -t 1 ] && printf '\033[%sm' "$1"; }
pass() { PASS=$((PASS+1)); printf '%s[PASS]%s %s - %s\n' "$(c 32)" "$(c 0)" "$1" "$2"; }
fail() { FAIL=$((FAIL+1)); printf '%s[FAIL]%s %s - %s\n' "$(c 31)" "$(c 0)" "$1" "$2"; }
warn() { WARN=$((WARN+1)); printf '%s[WARN]%s %s - %s\n' "$(c 33)" "$(c 0)" "$1" "$2"; }
skip() { SKIP=$((SKIP+1)); printf '%s[SKIP]%s %s - %s\n' "$(c 90)" "$(c 0)" "$1" "$2"; }
section() { printf '\n== %s ==\n' "$1"; }
code() { curl -s -o /dev/null -m "${2:-8}" -w '%{http_code}' "$1" 2>/dev/null || echo 000; }
getj() { curl -s -m "${2:-8}" "$1" 2>/dev/null; }

policy() { python3 "$SUITE_DIR/scripts/mm_policy.py" "$@" 2>/dev/null; }
ROLE="$(policy role || echo unknown)"
IST_NOW="$(TZ=Asia/Kolkata date '+%a %Y-%m-%d %H:%M:%S IST')"
STATE_LINE="$(policy state || echo 'freeze state unknown')"
TRADING_TODAY="$(python3 - "$SUITE_DIR" <<'PY' 2>/dev/null || echo unknown
import sys, datetime, zoneinfo
sys.path.insert(0, sys.argv[1] + "/scripts")
import mm_policy
d = datetime.datetime.now(zoneinfo.ZoneInfo("Asia/Kolkata")).date()
print("yes" if mm_policy.is_trading_day(d, mm_policy.load_conf()) else "no")
PY
)"
HM="$(TZ=Asia/Kolkata date +%H%M)"
# T-360: session end = the F&O close of today's era in mia/config/session_schedule.yaml (15:40 since 3 Aug 2026).
SESSION_END="$(python3 - "$SUITE_DIR" <<'PY' 2>/dev/null || echo 1540
import sys, datetime, zoneinfo
sys.path.insert(0, sys.argv[1] + "/scripts")
import mm_policy
t = mm_policy.fo_close(datetime.datetime.now(zoneinfo.ZoneInfo("Asia/Kolkata")).date())
print(t.strftime("%H%M") if t else "2359")
PY
)"
IN_SESSION=no
if [ "$TRADING_TODAY" = yes ] && [ "$HM" -ge 0900 ] && [ "$HM" -lt "$SESSION_END" ]; then IN_SESSION=yes; fi

printf 'MarketMind cold-start drill\nNow: %s | machine role: %s | trading day: %s | in session (09:00-%s): %s\nFreeze: %s\n' \
  "$IST_NOW" "$ROLE" "$TRADING_TODAY" "$SESSION_END" "$IN_SESSION" "$STATE_LINE"

# ----------------------------------------------------------------------------------------------- optional cold start
if [ "$RESTART" = 1 ]; then
  section "Cold start (--restart)"
  if [ "$(id -u)" -ne 0 ]; then echo "[REFUSED] --restart needs root: wsl -u root -- marketmind drill coldstart --restart"; exit 2; fi
  if [ "$ROLE" != dev ]; then echo "[REFUSED] --restart runs only on a dev machine (role: $ROLE). Never restart a live machine from a drill."; exit 2; fi
  if [ "$IN_SESSION" = yes ] || printf '%s' "$STATE_LINE" | grep -q '^FROZEN'; then
    echo "[REFUSED] inside the change freeze / market hours ($STATE_LINE)"; exit 2
  fi
  echo "cold start $(date -Is)" > "$MAINT"; trap 'rm -f "$MAINT"' EXIT   # a deliberate restart is not a failure for the watchdog
  t0=$(date +%s)
  systemctl stop marketmind.target mia.target mia-athena mia-orchestrator mia-tracker mia-client mia-insight-data mia-insight \
    mia-insight-reference mia-collector aiad-api aiad-web marketmind-watchdog.timer 2>/dev/null
  down=$(systemctl is-active mia-orchestrator mia-athena 2>/dev/null | grep -c '^active')
  [ "$down" = 0 ] && pass "stack stopped" "orchestrator and athena are down (cold)" || warn "stack stopped" "$down core unit(s) still active after stop"
  systemctl daemon-reload
  if systemctl start marketmind.target mia-athena mia-orchestrator mia-tracker mia-client aiad-api aiad-web marketmind-watchdog.timer; then
    pass "launcher start command" "systemctl start marketmind.target + core units returned 0"
  else
    fail "launcher start command" "systemctl start returned non-zero"
  fi
  ready=no
  while [ $(( $(date +%s) - t0 )) -lt "$WAIT" ]; do
    if [ "$(getj http://127.0.0.1:8001/health | jq -r '.ready // false' 2>/dev/null)" = true ] \
       && [ "$(code http://127.0.0.1:3000/dashboard 10)" = 200 ] && [ "$(code http://127.0.0.1:3100/ 10)" = 200 ]; then ready=yes; break; fi
    sleep 3
  done
  took=$(( $(date +%s) - t0 ))
  [ "$ready" = yes ] && pass "launcher readiness wait" "Orchestrator ready + dashboard + AIAD web answered after ${took}s (budget ${WAIT}s)" \
                     || fail "launcher readiness wait" "not ready within ${WAIT}s"
  if out="$(python3 "$SUITE_DIR/scripts/launch_tasks.py" launch 2>&1)"; then pass "launch-time tasks (recorder / ban list)" "$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-200)"
  else fail "launch-time tasks (recorder / ban list)" "launch_tasks.py exited non-zero: $(printf '%s' "$out" | tail -1)"; fi
  sleep 20   # let the supervised workers beat once and the collector connect
  rm -f "$MAINT"; trap - EXIT
fi

# ----------------------------------------------------------------------------------------------- systemd services
section "systemd services (no browser involved)"
svc() { # unit required(yes|opt)
  local u="$1" req="$2" st en
  st="$(systemctl is-active "$u" 2>/dev/null)"; en="$(systemctl is-enabled "$u" 2>/dev/null)"
  if [ "$req" = opt ] && [ "$en" != enabled ]; then skip "$u" "optional, not enabled on this machine (${en:-not installed})"; return; fi
  if [ "$st" = active ]; then
    [ "$en" = enabled ] && pass "$u" "active, enabled (starts with the target)" || warn "$u" "active but is-enabled=$en: it will NOT start at the next boot"
  else fail "$u" "state=$st enabled=$en"; fi
}
for u in mia-athena mia-orchestrator mia-tracker mia-client mia-insight-data mia-insight mia-insight-reference aiad-api aiad-web; do svc "$u" yes; done
svc mia-collector opt; svc mia-lan-gateway opt
for u in mia.target marketmind.target; do
  [ "$(systemctl is-active "$u" 2>/dev/null)" = active ] && pass "$u" "active" || fail "$u" "not active: the units are not held by the target"
done
# One-shot units run by timers: a failed LAST run is reported (it does not make the stack unhealthy).
for u in mia-batches mia-ban-list mia-recorder mia-insight-archive mia-insight-compare marketmind-session-bundle marketmind-preopen-check marketmind-disk-guard aiad-warm aiad-cool aiad-reference-daily; do
  if systemctl cat "$u.service" >/dev/null 2>&1 && [ "$(systemctl is-failed "$u.service" 2>/dev/null)" = failed ]; then
    warn "$u.service last run" "FAILED (journalctl -u $u.service -n 40): $(systemctl show "$u.service" -p Result --value 2>/dev/null)"
  fi
done

# ----------------------------------------------------------------------------------------------- timers
section "systemd timers (schedule armed, next run in the future and on the documented minute)"
timer() { # timer [required hh:mm list (space separated, optional)]
  local t="$1" want="${2:-}" st next epoch now hm sched ok=no h
  if ! systemctl cat "$t" >/dev/null 2>&1; then fail "$t" "unit not installed"; return; fi
  st="$(systemctl is-active "$t" 2>/dev/null)"
  [ "$st" = active ] || { fail "$t" "state=$st (not armed: nothing will fire at the scheduled time)"; return; }
  sched="$(systemctl cat "$t" 2>/dev/null | sed -n 's/^OnCalendar=[A-Za-z.,]* \([0-9][0-9]:[0-9][0-9]\).*/\1/p' | sort -u | tr '\n' ' ')"
  next="$(systemctl show "$t" -p NextElapseUSecRealtime --value 2>/dev/null)"
  if [ -z "$sched" ]; then
    pass "$t" "armed (interval timer, no calendar time)"; return
  fi
  if [ -z "$next" ]; then fail "$t" "armed but has no next elapse"; return; fi
  epoch="$(TZ=Asia/Kolkata date -d "$(printf '%s' "$next" | sed -E 's/^[A-Za-z]{3} //; s/ [A-Za-z]+$//')" +%s 2>/dev/null)"; now=$(date +%s)
  if [ -z "$epoch" ] || ! printf '%s' "$next" | grep -q ' IST$'; then warn "$t" "armed; next elapse '$next' not in IST, time-of-day not compared"; return; fi
  [ "$epoch" -gt "$now" ] || { fail "$t" "next elapse '$next' is not in the future"; return; }
  hm="$(TZ=Asia/Kolkata date -d "@$epoch" +%H:%M)"
  for h in $sched; do   # RandomizedDelaySec: up to 3 minutes late is the same slot
    d=$(( (10#${hm%:*} * 60 + 10#${hm#*:}) - (10#${h%:*} * 60 + 10#${h#*:}) ))
    [ "$d" -ge 0 ] && [ "$d" -le 3 ] && ok=yes
  done
  [ -n "$want" ] && { printf '%s' " $want " | grep -q " $hm " || [ "$ok" = yes ] || ok=no; }
  [ "$ok" = yes ] && pass "$t" "armed, next $next (schedule: $sched)" || fail "$t" "next $next does not match the unit schedule ($sched)"
}
timer mia-recorder.timer          # 08:50 Mon-Fri
timer mia-ban-list.timer          # 07:30 07:50 08:05 08:20 08:40 08:55 17:30 19:00 21:30
timer marketmind-preopen-check.timer   # 08:35
timer marketmind-disk-guard.timer   # 19:30
timer marketmind-session-bundle.timer  # nightly bundle 19:20 + 08:00 rerun
timer mia-batches.timer           # after-close jobs
timer marketmind-watchdog.timer
timer mia-insight-archive.timer
timer mia-insight-compare.timer
timer aiad-warm.timer
timer aiad-cool.timer
timer aiad-knowledge-intake.timer
timer aiad-reference-daily.timer
# Evening study (19:45 IST) is a Windows scheduled task on the live machine only.
if [ "$ROLE" != live ]; then skip "Windows task 'MarketMind Evening Study' (19:45 IST)" "this is a $ROLE machine: the task is installed on the live machine only"
else
  PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
  if [ -x "$PS" ]; then
    r="$("$PS" -NoProfile -Command "(Get-ScheduledTask -TaskName 'MarketMind Evening Study' -ErrorAction SilentlyContinue).State" 2>/dev/null | tr -d '\r')"
    case "$r" in Ready|Running) pass "Windows task 'MarketMind Evening Study'" "state $r (weekdays 19:45 IST + 08:00 rerun)" ;;
                 *) fail "Windows task 'MarketMind Evening Study'" "not registered or disabled (state '${r:-none}'); run Update-MarketMind" ;; esac
  else warn "Windows task 'MarketMind Evening Study'" "powershell.exe not reachable from WSL; check Task Scheduler by hand"; fi
fi
# The watchdog ran recently and healing is not paused.
if [ -f "$MAINT" ]; then fail "watchdog healing" "maintenance flag present ($(cat "$MAINT" 2>/dev/null | head -c 80)): self-healing is paused"
else pass "watchdog healing" "not paused (no maintenance flag)"; fi
if [ -f /var/lib/marketmind/status.json ]; then
  ts="$(jq -r '.checked_at // empty' /var/lib/marketmind/status.json 2>/dev/null)"; ep="$(date -d "$ts" +%s 2>/dev/null || echo 0)"; age=$(( $(date +%s) - ep ))
  req="$(jq -r '.required_failing // ""' /var/lib/marketmind/status.json 2>/dev/null)"
  if [ "$age" -le 180 ] && [ -z "$req" ]; then pass "watchdog last check" "${age}s ago, no required unit failing"
  elif [ "$age" -gt 180 ]; then fail "watchdog last check" "${age}s ago (should run every minute)"
  else fail "watchdog last check" "required failing: $req"; fi
else fail "watchdog last check" "/var/lib/marketmind/status.json missing: the watchdog has never run"; fi

# ----------------------------------------------------------------------------------------------- HTTP health
section "service health endpoints"
http_ok() { # name url [advisory]
  local c; c="$(code "$2")"
  if [ "$c" = 200 ]; then pass "$1" "HTTP 200 $2"
  elif [ "${3:-}" = advisory ]; then warn "$1" "HTTP $c (advisory, not required) $2"
  else fail "$1" "HTTP $c $2"; fi
}
http_ok "Athena /health" http://127.0.0.1:8000/health
r="$(getj http://127.0.0.1:8000/health/ready | jq -r '.status // "?"' 2>/dev/null)"
[ "$r" = ready ] && pass "Athena /health/ready" "status ready (news database writable)" || fail "Athena /health/ready" "status=$r"
http_ok "Tracker status" http://127.0.0.1:8002/api/tracker/status
http_ok "Dashboard (Next.js)" http://127.0.0.1:3000/dashboard
http_ok "AIAD web" http://127.0.0.1:3100/
http_ok "AIAD API via web proxy" http://127.0.0.1:3100/api/aiad/health
http_ok "Project Insight (:4173)" http://127.0.0.1:4173/
http_ok "Insight reference (:4174)" http://127.0.0.1:4174/
http_ok "Ollama (local AI)" http://127.0.0.1:11434/api/version advisory
ID="$(getj http://127.0.0.1:8004/health)"
s="$(printf '%s' "$ID" | jq -r '.status // "?"' 2>/dev/null)"
[ "$s" = ok ] && pass "Insight data /health (:8004)" "status ok, Kite token $(printf '%s' "$ID" | jq -r '.kite_token_state // "?"' 2>/dev/null)" || fail "Insight data /health (:8004)" "status=$s"

# Signal engine (collector :8005): READY when connected; outside the session a quiet engine is normal.
if [ "$(systemctl is-enabled mia-collector 2>/dev/null)" = enabled ]; then
  EH="$(getj http://127.0.0.1:8005/health)"
  s="$(printf '%s' "$EH" | jq -r '.status // "?"' 2>/dev/null)"; rsn="$(printf '%s' "$EH" | jq -r '.reason // ""' 2>/dev/null)"
  mode="$(printf '%s' "$EH" | jq -r '.mode // "?"' 2>/dev/null)"; ws="$(printf '%s' "$EH" | jq -r '.ws.state // "?"' 2>/dev/null)"
  warm="$(printf '%s' "$EH" | jq -r '.warmup.state // "?"' 2>/dev/null)"
  if [ "$s" = READY ]; then pass "Signal engine /health (:8005)" "READY, mode $mode, websocket $ws, warm-up $warm, session_open $(printf '%s' "$EH" | jq -r '.session_open | tostring')"
  elif [ "$IN_SESSION" = no ] && [ "$s" != "?" ]; then warn "Signal engine /health (:8005)" "$s ($rsn) outside the session; mode $mode, websocket $ws"
  else fail "Signal engine /health (:8005)" "status=$s reason=$rsn"; fi
  [ "$ws" = connected ] || warn "Signal engine websocket" "state '$ws': needs a valid Kite token (login happens on the live machine only)"
else skip "Signal engine /health (:8005)" "mia-collector is not enabled on this machine"; fi

# ----------------------------------------------------------------------------------------------- orchestrator workers
section "Orchestrator /health: readiness, supervised workers, decision scheduler"
OH="$(getj http://127.0.0.1:8001/health)"
if [ -z "$OH" ]; then fail "Orchestrator /health" "no answer on :8001"
else
  [ "$(printf '%s' "$OH" | jq -r '.ready // "n/a"')" = true ] && pass "Orchestrator ready" "ready=true, database writable=$(printf '%s' "$OH" | jq -r '.ready_detail.database_writable')" \
    || fail "Orchestrator ready" "ready=$(printf '%s' "$OH" | jq -r '.ready // "n/a"') failed_workers=$(printf '%s' "$OH" | jq -rc '.ready_detail.failed_workers // []')"
  for w in decision_scheduler ideas_worker picks_board contract_facts operations_probe lapse_sweeper deliver_outbox deliver_handoffs deliver_equity_handoffs forward_approved; do
    st="$(printf '%s' "$OH" | jq -r --arg w "$w" '.workers[$w].state // "missing"')"
    rs="$(printf '%s' "$OH" | jq -r --arg w "$w" '.workers[$w].restarts // 0')"
    if [ "$st" = running ]; then
      [ "$rs" = 0 ] && pass "worker $w" "running, 0 restarts" || warn "worker $w" "running but restarted $rs time(s): $(printf '%s' "$OH" | jq -r --arg w "$w" '.workers[$w].last_error // "no error text"')"
    else fail "worker $w" "state=$st: $(printf '%s' "$OH" | jq -r --arg w "$w" '.workers[$w].last_error // "no error text"')"; fi
  done
  hb="$(printf '%s' "$OH" | jq -r '.workers.decision_scheduler.seconds_since_heartbeat // "null"')"; ms="$(printf '%s' "$OH" | jq -r '.workers.decision_scheduler.max_silence // "null"')"
  if [ "$hb" != null ] && [ "$ms" != null ] && awk -v a="$hb" -v b="$ms" 'BEGIN{exit !(a<=b)}'; then pass "decision scheduler heartbeat" "last beat ${hb}s ago (max silence ${ms}s)"
  else fail "decision scheduler heartbeat" "seconds_since_heartbeat=$hb max_silence=$ms"; fi
  en="$(printf '%s' "$OH" | jq -r '.scheduler.enabled')"
  idle="$(printf '%s' "$OH" | jq -r '.scheduler.idle_reason // ""')"; sess="$(printf '%s' "$OH" | jq -r '.scheduler.session // "?"')"
  if [ "$en" != true ]; then fail "decision scheduler enabled" "scheduler.enabled=$en (DECISION_SCHEDULER_ENABLED)"
  elif [ "$IN_SESSION" = yes ]; then
    last="$(printf '%s' "$OH" | jq -r '.scheduler.last_run_at // empty')"; lage=$(( $(date +%s) - $(date -d "${last:-1970-01-01}" +%s 2>/dev/null || echo 0) ))
    { [ -z "$idle" ] && [ "$lage" -le 120 ]; } && pass "decision scheduler in session" "session $sess, last cycle ${lage}s ago, trigger $(printf '%s' "$OH" | jq -r '.scheduler.last_trigger')" \
      || fail "decision scheduler in session" "session $sess idle_reason='${idle}' last cycle ${lage}s ago (it must cycle every 30 s from 09:15)"
  else
    if [ -n "$idle" ]; then pass "decision scheduler outside session" "idle as designed: $idle"
    else warn "decision scheduler outside session" "session $sess, no idle reason while the market is closed (cycling off-hours?)"; fi
  fi
  plat="$(printf '%s' "$OH" | jq -r '.platform // "?"')"
  [ "$plat" = healthy ] && pass "platform status" "healthy (orchestrator, athena, tracker)" || fail "platform status" "platform=$plat orchestrator=$(printf '%s' "$OH" | jq -r '.orchestrator') athena=$(printf '%s' "$OH" | jq -r '.athena') tracker=$(printf '%s' "$OH" | jq -r '.tracker')"
  z="$(printf '%s' "$OH" | jq -r '.zerodha // "?"')"
  [ "$z" = connected ] && pass "Kite session (reported by Orchestrator)" "connected" || warn "Kite session (reported by Orchestrator)" "$z: $(printf '%s' "$OH" | jq -r '.zerodha_detail // ""') (login is done on the live machine only)"
  [ "$(printf '%s' "$OH" | jq -r '.telegram // "?"')" = disabled ] && pass "Telegram forwarding" "disabled (safety rule: stays off until Orchestrator approval is wired)" || fail "Telegram forwarding" "telegram=$(printf '%s' "$OH" | jq -r '.telegram') (must be disabled)"
fi

# ----------------------------------------------------------------------------------------------- what a launch would do now
section "launch-time tasks (dry run, nothing started)"
out="$(python3 "$SUITE_DIR/scripts/launch_tasks.py" launch --dry-run 2>&1)"; rc=$?
[ "$rc" = 0 ] && pass "launch_tasks launch --dry-run" "$(printf '%s' "$out" | tr '\n' ' ' | cut -c1-220)" || fail "launch_tasks launch --dry-run" "exit $rc: $(printf '%s' "$out" | tail -1)"

printf '\nSummary: %s PASS, %s FAIL, %s WARN, %s SKIP  (%s)\n' "$PASS" "$FAIL" "$WARN" "$SKIP" "$IST_NOW"
[ "$FAIL" -eq 0 ] && { echo "COLD-START DRILL: PASS"; exit 0; }
echo "COLD-START DRILL: FAIL"; exit 1
