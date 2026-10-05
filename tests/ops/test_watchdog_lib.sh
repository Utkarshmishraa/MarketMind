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
[ "$fail" = 0 ] && echo "ALL PASSED" || { echo "FAILURES"; exit 1; }
