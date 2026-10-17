#!/usr/bin/env bash
# Self-test of scripts/watchdog-lib.sh (T-255). Uses a fake `curl`; touches no service.  bash tests/ops/test_watchdog_lib.sh
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; SUITE_DIR="$(cd "$HERE/../.." && pwd)"; export SUITE_DIR
. "$SUITE_DIR/scripts/watchdog-lib.sh"
fail=0; ok() { echo "[PASS] $1"; }; bad() { echo "[FAIL] $1 (got '$2', want '$3')"; fail=1; }
eq() { [ "$2" = "$3" ] && ok "$1" || bad "$1" "$2" "$3"; }

WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
# fake curl: prints $FAKE_BODY then a newline and $FAKE_CODE (what `-w '\n%{http_code}'` would produce)
cat > "$WORK/curl" <<'FAKE'
#!/usr/bin/env bash
case "$*" in *health/ready*) [ -n "${READY_CODE:-}" ] && { [ "$READY_CODE" = down ] && exit 7; printf '%s\n%s' "${READY_BODY:-}" "$READY_CODE"; exit 0; } ;; esac
[ "${FAKE_CODE:-}" = down ] && exit 7
printf '%s\n%s' "${FAKE_BODY:-}" "${FAKE_CODE:-200}"
FAKE
chmod +x "$WORK/curl"; PATH="$WORK:$PATH"

FAKE_CODE=200 FAKE_BODY='{"ready": true, "platform": "healthy"}' eq "ready true -> 200" "$(FAKE_CODE=200 FAKE_BODY='{"ready": true}' probe http://x)" 200
eq "ready false at HTTP 200 -> 599 (restart on readiness)" "$(FAKE_CODE=200 FAKE_BODY='{"ready": false, "ready_detail": {"failed_workers": ["ideas"]}}' probe http://x)" 599
eq "older build without ready -> 200" "$(FAKE_CODE=200 FAKE_BODY='{"platform": "healthy"}' probe http://x)" 200
eq "html page -> 200" "$(FAKE_CODE=200 FAKE_BODY='<html>ready: false</html>' probe http://x)" 200
eq "HTTP 500 passes through" "$(FAKE_CODE=500 FAKE_BODY='{"ready": false}' probe http://x)" 500
eq "no answer -> 000" "$(FAKE_CODE=down probe http://x)" 000

# T-261: /health/ready decides; 503 = not ready (599); an older build without the route (404) -> old probe
eq "ready 200 -> 200" "$(READY_CODE=200 READY_BODY='{"ready": true}' FAKE_CODE=500 probe_ready http://x/health/ready http://x/health)" 200
eq "ready 503 (stale loop) -> 599" "$(READY_CODE=503 READY_BODY='{"ready": false, "failing_workers": ["deliver_outbox"]}' FAKE_CODE=200 FAKE_BODY='{"ready": true}' probe_ready http://x/health/ready http://x/health)" 599
eq "ready 404 (old build) -> fallback 200" "$(READY_CODE=404 READY_BODY='{"detail":"Not Found"}' FAKE_CODE=200 FAKE_BODY='{"ready": true}' probe_ready http://x/health/ready http://x/health)" 200
eq "ready 404 -> fallback says ready=false -> 599" "$(READY_CODE=404 FAKE_CODE=200 FAKE_BODY='{"ready": false}' probe_ready http://x/health/ready http://x/api/tracker/status)" 599
eq "ready no answer -> 000 (no fallback)" "$(READY_CODE=down FAKE_CODE=200 probe_ready http://x/health/ready http://x/health)" 000
eq "ready 500 passes through" "$(READY_CODE=500 FAKE_CODE=200 probe_ready http://x/health/ready http://x/health)" 500
grep -q 'http://127.0.0.1:8001/health||http://127.0.0.1:8001/health/ready' "$SUITE_DIR/scripts/watchdog.sh" && ok "watchdog probes Orchestrator /health/ready" || bad "orchestrator ready url" no yes
grep -q 'http://127.0.0.1:8002/api/tracker/status||http://127.0.0.1:8002/health/ready' "$SUITE_DIR/scripts/watchdog.sh" && ok "watchdog probes Tracker /health/ready" || bad "tracker ready url" no yes
grep -q 'probe_ready "$ready" "$url"' "$SUITE_DIR/scripts/watchdog.sh" && ok "watchdog uses probe_ready when a readiness URL is set" || bad "probe_ready wired" no yes

for u in mia-athena mia-orchestrator mia-tracker mia-client mia-insight-data; do is_required "$u" && ok "$u required" || bad "$u required" no yes; done
for u in aiad-api aiad-web mia-insight mia-insight-reference mia-collector; do is_required "$u" && bad "$u advisory" required advisory || ok "$u advisory (never degrades the platform)"; done

OPS_CONF="$WORK/none"            # absent file -> built-in defaults "0 120 600"
eq "1st restart immediately" "$(backoff_wait_seconds 0 0)" 0
eq "2nd restart waits 120s" "$(backoff_wait_seconds 1 30)" 90
eq "2nd restart allowed after 120s" "$(backoff_wait_seconds 1 130)" 0
eq "3rd restart waits 600s" "$(backoff_wait_seconds 2 100)" 500
echo 'RESTART_BACKOFF_SECONDS="0 10"' > "$WORK/ops.conf"; OPS_CONF="$WORK/ops.conf"
eq "config overrides backoff" "$(backoff_wait_seconds 1 3)" 7
eq "conf_get default" "$(conf_get NOPE fallback)" fallback
eq "real ops.conf read" "$(OPS_CONF="$SUITE_DIR/deploy/ops.conf" conf_get READY_FAIL_LIMIT x)" 3
# is_trading_day (R-095): weekday AND not a calendar holiday; unreadable calendar -> weekdays only
echo '{"year": 2026, "holidays": ["2026-10-20", "2026-10-02"]}' > "$WORK/cal.json"; MARKET_CALENDAR="$WORK/cal.json"
is_trading_day 2026-10-06 2 && ok "Tue 6 Oct is a trading day" || bad "Tue 6 Oct trading day" no yes
is_trading_day 2026-10-20 2 && bad "Tue 20 Oct holiday" trading holiday || ok "Tue 20 Oct (NSE holiday) is not a trading day"
is_trading_day 2026-10-10 6 && bad "Saturday" trading weekend || ok "Saturday is not a trading day"
MARKET_CALENDAR="$WORK/missing.json"; is_trading_day 2026-10-20 2 && ok "no calendar file -> weekday counts (advisory side)" || bad "missing calendar" no yes
echo 'not json' > "$WORK/bad.json"; MARKET_CALENDAR="$WORK/bad.json"; is_trading_day 2026-10-20 2 && ok "unreadable calendar -> weekday counts" || bad "bad calendar" no yes
unset MARKET_CALENDAR; OPS_CONF="$SUITE_DIR/deploy/ops.conf"
is_trading_day 2026-10-20 2 && bad "real calendar 20 Oct" trading holiday || ok "real calendar: 20 Oct 2026 is a holiday"
grep -q 'is_trading_day "' "$SUITE_DIR/scripts/watchdog.sh" && ok "watchdog advisory window uses is_trading_day" || bad "watchdog uses is_trading_day" no yes
# T-374 (M-008): no restart inside the F&O session on a trading day unless the process is truly dead.
# T-906 (SSOT-07): the window is the schedule's F&O session (09:15-15:40 since 3 Aug 2026), not a 15:30 literal.
MARKET_CALENDAR="$WORK/cal.json"
eq "session window from the schedule (CAS era)" "$(session_window 2026-10-06)" "0915 1540"
eq "session window from the schedule (pre-CAS era)" "$(session_window 2026-07-07)" "0915 1530"
in_market_session 0915 2026-10-06 2 && ok "09:15 Tue is in session" || bad "09:15 in session" no yes
in_market_session 1530 2026-10-06 2 && ok "15:30 Tue is in session" || bad "15:30 in session" no yes
in_market_session 1531 2026-10-06 2 && ok "15:31 Tue is in session (F&O trades to 15:40)" || bad "15:31 in session" no yes
in_market_session 1539 2026-10-06 2 && ok "15:39 Tue is in session" || bad "15:39 in session" no yes
in_market_session 0914 2026-10-06 2 && bad "09:14 Tue" in out || ok "09:14 Tue is before the session"
in_market_session 1540 2026-10-06 2 && bad "15:40 Tue" in out || ok "15:40 Tue is after the session"
in_market_session 1530 2026-07-07 2 && bad "15:30 pre-CAS" in out || ok "15:30 before the closing auction era is after the session"
grep -Eq '1530|15:30|1540|15:40' "$SUITE_DIR/scripts/watchdog-lib.sh" && bad "watchdog-lib has a session-time literal" yes no || ok "watchdog-lib has no session-time literal"
SUITE_SAVE="$SUITE_DIR"; SUITE_DIR="$WORK/no-suite"
in_market_session 2200 2026-10-06 2 && ok "unknown schedule holds the whole trading day (safe side)" || bad "unknown schedule hold" no yes
SUITE_DIR="$SUITE_SAVE"
in_market_session 1030 2026-10-10 6 && bad "Sat 10:30" in out || ok "Saturday is never in session"
in_market_session 1030 2026-10-20 2 && bad "holiday 10:30" in out || ok "an NSE holiday is never in session"
grep -q 'session-hold' "$SUITE_DIR/scripts/watchdog.sh" && ok "watchdog holds restarts in session while the process runs" || bad "session hold" no yes
unset MARKET_CALENDAR
[ "$fail" = 0 ] && echo "ALL PASSED" || { echo "FAILURES"; exit 1; }
