#!/usr/bin/env bash
# Demo readiness check (live client demo, 9 Oct 2026). READ-ONLY: GET requests to 127.0.0.1 services, `git rev-parse`
# and `git ls-remote` only. It never writes, restarts, logs in to Kite or calls Kite itself; secrets are never read.
# Run right after the 06:00 deploy and again at 09:20 IST:
#   wsl -d Ubuntu-22.04 -- marketmind demo-check            (or: bash scripts/demo-readiness.sh [--no-ai])
# Prints PASS / WARN / FAIL / INFO lines; exits 1 if any FAIL, else 0.
# Before the open (session not OPENING..CLOSING_AUCTION) checks that need a live market are WARN, not FAIL.
# The phase comes from the Orchestrator's /api/orchestrator/test-mode market_session (MarketSessionEngine,
# config/session_schedule.yaml + market_calendar.json): the same single source every TEST switch uses.
#   --no-ai     skip the desk AI explain call (it asks the local model once; the answer is cached by the desk)
#   --dry-run   for tests: DEMO_CHECK_FIXTURES=<dir> answers every GET (stub curl/git from tests/ops/demo_readiness_stub,
#               or DEMO_CHECK_STUB_DIR); nothing on the machine is contacted
set -uo pipefail
SUITE_DIR="${MARKETMIND_SUITE_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)}"
NO_AI=0; DRY=0
for a in "$@"; do
  case "$a" in
    --no-ai) NO_AI=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Usage: demo-readiness.sh [--no-ai] [--dry-run]"; exit 2 ;;
  esac
done
if [ "$DRY" = 1 ]; then
  [ -d "${DEMO_CHECK_FIXTURES:-}" ] || { echo "--dry-run needs DEMO_CHECK_FIXTURES=<fixture dir>"; exit 2; }
  PATH="${DEMO_CHECK_STUB_DIR:-$SUITE_DIR/tests/ops/demo_readiness_stub}:$PATH"; export PATH DEMO_CHECK_FIXTURES
fi
command -v jq >/dev/null || { echo "FAIL jq is not installed"; exit 1; }

ORCH=http://127.0.0.1:8001; ATH=http://127.0.0.1:8000; TRK=http://127.0.0.1:8002; INS=http://127.0.0.1:8004
SIG=http://127.0.0.1:8005; WEB=http://127.0.0.1:3000; OLL=http://127.0.0.1:11434
DEPLOY_DIR="${DEMO_CHECK_DEPLOY_DIR:-/opt/mia}"
GITHUB_URL="${DEMO_CHECK_GITHUB_URL:-https://github.com/Utkarshmishraa/MarketMind.git}"
FAILS=0; WARNS=0
pass() { printf 'PASS  %s\n' "$*"; }
warn() { printf 'WARN  %s\n' "$*"; WARNS=$((WARNS + 1)); }
fail() { printf 'FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }
info() { printf 'INFO  %s\n' "$*"; }
section() { printf '\n== %s\n' "$*"; }
# get URL [timeout]: sets BODY and CODE (000 = no answer). GET only.
get() {
  local out
  out="$(curl -s -m "${2:-8}" -w $'\n%{http_code}' "$1" 2>/dev/null)" || true
  CODE="${out##*$'\n'}"; BODY="${out%$'\n'*}"
  [ "$CODE" = "$out" ] && BODY=""
  case "$CODE" in [0-9][0-9][0-9]) ;; *) CODE=000 ;; esac
}
jqb() { printf '%s' "$BODY" | jq -r "$1" 2>/dev/null; }
# soft: FAIL while the market is open, WARN before the open / after the close.
soft() { if [ "$OPEN" = 1 ]; then fail "$*"; else warn "$* (market not open yet: WARN)"; fi; }
gitq() { git -c safe.directory='*' "$@" 2>/dev/null; }

printf 'MarketMind demo readiness  %s  (read-only)\n' "$(TZ=Asia/Kolkata date '+%Y-%m-%d %H:%M:%S IST')"

# ── 0. Session phase (single source: Orchestrator /test-mode) ───────────────────────────────────────────────────────
get "$ORCH/api/orchestrator/test-mode"; TM_CODE="$CODE"; TM_BODY="$BODY"
SESSION="$(jqb '.market_session // "UNKNOWN"')"; [ -n "$SESSION" ] || SESSION=UNKNOWN
case "$SESSION" in OPENING|ACTIVE|LATE_SESSION|CLOSING|CLOSING_AUCTION) OPEN=1 ;; *) OPEN=0 ;; esac
# "Live" for the dummy-data rule = pre-open to the F&O close, or an unverified session (fails closed).
case "$SESSION" in PRE_MARKET|OPENING|ACTIVE|LATE_SESSION|CLOSING|CLOSING_AUCTION|UNKNOWN) LIVE=1 ;; *) LIVE=0 ;; esac
[ "$TM_CODE" = 200 ] || LIVE=1   # no answer: assume live (fail closed)
info "session=$SESSION market_open=$OPEN dummy_rule_live=$LIVE (test-mode HTTP $TM_CODE)"

# ── 1. Deployed commit == GitHub main, every service runs it ─────────────────────────────────────────────────────────
section "1. Deployed commit"
DEPLOYED="$(gitq -C "$DEPLOY_DIR" rev-parse HEAD)"
# The repository is private and WSL has no GitHub credentials: try WSL git, then Windows git (its credential manager)
# through WSL interop on the Windows checkout. Both are `ls-remote` only.
REMOTE="$(GIT_TERMINAL_PROMPT=0 timeout 25 git -c safe.directory='*' ls-remote "$GITHUB_URL" refs/heads/main 2>/dev/null | cut -c1-40)"
WIN_GIT="${DEMO_CHECK_WIN_GIT:-/mnt/c/Program Files/Git/cmd/git.exe}"
if [ -z "$REMOTE" ] && [ "$DRY" = 0 ] && [ -x "$WIN_GIT" ]; then
  REMOTE="$(GIT_TERMINAL_PROMPT=0 timeout 30 "$WIN_GIT" -C "${DEMO_CHECK_WIN_REPO:-C:\\DONOTDELETE\\MarketMind}" \
            ls-remote origin refs/heads/main 2>/dev/null | cut -c1-40)"
fi
if [ -z "$DEPLOYED" ]; then fail "cannot read the deployed commit in $DEPLOY_DIR"
elif [ -z "$REMOTE" ]; then fail "GitHub main unreadable (git ls-remote $GITHUB_URL); deployed ${DEPLOYED:0:7}"
elif [ "$DEPLOYED" = "$REMOTE" ]; then pass "deployed ${DEPLOYED:0:7} == GitHub main"
else fail "deployed ${DEPLOYED:0:7} != GitHub main ${REMOTE:0:7}"; fi
for svc in "athena|$ATH" "orchestrator|$ORCH" "tracker|$TRK" "insight-data|$INS"; do
  IFS='|' read -r name url <<<"$svc"; get "$url/version" 4; c="$(jqb '.commit // empty')"
  if [ "$CODE" != 200 ] || [ -z "$c" ]; then fail "$name /version HTTP $CODE (not running?)"
  elif [ -n "$DEPLOYED" ] && [ "${DEPLOYED:0:${#c}}" = "$c" ]; then pass "$name runs $c"
  else fail "$name runs $c but ${DEPLOYED:0:7} is deployed (restart needed)"; fi
done

# ── 2. Desk v2 default + scripts direct and through :3000 ────────────────────────────────────────────────────────────
section "2. Desk"
get "$ORCH/"; DESK="$BODY"
if [ "$CODE" != 200 ]; then fail "desk $ORCH/ HTTP $CODE"
elif printf '%s' "$DESK" | grep -q "q !== 'v1'" && printf '%s' "$DESK" | grep -q 'MIA_DESK_V2_ON = on'; then
  pass "desk serves v2 by default (?desk=v1 only for the old layout)"
else fail "desk index.html has no v2-default switch (old build?)"; fi
SCRIPTS="desk-v2.js desk-ai.js desk-live-prices.js"
printf '%s' "$DESK" | grep -q 'desk-watch' && SCRIPTS="$SCRIPTS desk-watch.js"
for f in $SCRIPTS; do
  printf '%s' "$DESK" | grep -q "src=\"/\?$f\"" || fail "index.html does not load $f"
  get "$ORCH/$f" 5; d="$CODE"; get "$WEB/$f" 8; w="$CODE"
  if [ "$d" = 200 ] && [ "$w" = 200 ]; then pass "$f 200 direct and via :3000"
  else fail "$f direct HTTP $d, via :3000 HTTP $w"; fi
done
get "$WEB/orchestrator-ui" 10
if [ "$CODE" = 200 ] && printf '%s' "$BODY" | grep -q 'MIA_DESK_V2_ON'; then pass ":3000/orchestrator-ui serves the desk"
else fail ":3000/orchestrator-ui HTTP $CODE or not the desk page"; fi

# ── 3. AI assistant ──────────────────────────────────────────────────────────────────────────────────────────────────
section "3. AI assistant"
get "$ATH/ai/status" 8
if [ "$CODE" = 401 ] || [ "$CODE" = 403 ]; then fail "MarketMind server /ai/status HTTP $CODE (auth)"
elif [ "$CODE" = 200 ] && [ "$(jqb '.available')" = true ]; then pass "MarketMind server /ai/status available ($(jqb '.provider // "?"'))"
else fail "MarketMind server /ai/status HTTP $CODE available=$(jqb '.available') reason=$(jqb '.reason // .detail // "-"')"; fi
if [ "$NO_AI" = 1 ]; then info "desk AI explain skipped (--no-ai)"
else
  get "$ORCH/api/orchestrator/ideas?mode=live&limit=1&events=none" 10; IDEA="$(jqb '.items[0].idea_id // empty')"
  if [ -z "$IDEA" ]; then warn "no live idea to explain yet (ideas HTTP $CODE)"
  else
    get "$ORCH/api/orchestrator/desk/ai/explain?idea_id=$IDEA&mode=live" 120
    if [ "$CODE" = 200 ] && [ "$(jqb '.available')" = true ]; then pass "desk AI explain answers (idea $IDEA, $(jqb '.provider // "?"'))"
    elif [ "$CODE" = 200 ] && [ "$(jqb '.withheld // false')" = true ]; then warn "desk AI explain withheld by the wording guard (idea $IDEA)"
    elif [ "$CODE" = 200 ] && [ -n "$(jqb '.reason // empty')" ]; then warn "desk AI explain unavailable: $(jqb '.reason')"
    else fail "desk AI explain HTTP $CODE (idea $IDEA) without a clear reason"; fi
  fi
fi
get "$OLL/api/ps" 5
if [ "$CODE" != 200 ]; then soft "Ollama /api/ps HTTP $CODE"
else
  n="$(jqb '.models | length')"
  if [ "${n:-0}" = 0 ]; then soft "no Ollama model loaded"
  else
    while IFS='|' read -r m size vram; do
      pct=$(( size > 0 ? vram * 100 / size : 0 ))
      if [ "$pct" -ge 100 ]; then pass "Ollama $m loaded 100% GPU"; else soft "Ollama $m only ${pct}% GPU"; fi
    done < <(jqb '.models[] | "\(.name)|\(.size // 0)|\(.size_vram // 0)"')
  fi
fi

# ── 4. No dummy data during the session ──────────────────────────────────────────────────────────────────────────────
section "4. No dummy data"
BODY="$TM_BODY"; avail="$(jqb 'if has("available") then (.available|tostring) else "missing" end')"
if [ "$TM_CODE" != 200 ]; then fail "test-mode HTTP $TM_CODE"
elif [ "$avail" = missing ]; then fail "test-mode has no 'available' field (dummy-data gate not deployed)"
elif [ "$LIVE" = 1 ] && [ "$avail" != false ]; then fail "test-mode available=$avail while the session is live"
elif [ "$LIVE" = 1 ]; then pass "test-mode off in session ($(jqb '.reason'))"
else info "test-mode available=$avail outside the session (allowed)"; fi
for path in "/api/orchestrator/inbox?mode=replay" "/api/orchestrator/ideas?mode=replay&limit=1&events=none" \
            "/api/orchestrator/replay/ideas/report" "/api/orchestrator/demo" "/api/orchestrator/demo/option-chart"; do
  get "$ORCH$path" 8
  if [ "$LIVE" = 1 ]; then
    if [ "$CODE" = 403 ]; then pass "$path 403 in session"; else fail "$path HTTP $CODE in session (want 403)"; fi
  else info "$path HTTP $CODE (outside the session)"; fi
done
get "$ATH/fno/analytics" 8
if [ "$LIVE" = 1 ]; then
  if [ "$CODE" = 503 ]; then pass "Athena /fno/analytics 503 in session"; else fail "Athena /fno/analytics HTTP $CODE in session (want 503)"; fi
else info "Athena /fno/analytics HTTP $CODE source=$(jqb '.source // .provider // "-"') (outside the session)"; fi
# Marker scan. Free text (notes, labels, help) is skipped so an honest "no demo data" sentence is not a hit.
SCAN='[paths(scalars) as $p | ($p[-1]|tostring) as $k | getpath($p) as $v
  | select(($k|test("note|label|help|description|hint|reason|text|title|message|explanation|observations";"i"))|not)
  | select( (($v|type)=="string" and ($v|test("\\b(SIMULATED|DEMO|MOCK|DUMMY|FIXTURE)\\b|mock-provider")))
         or (($k|test("^(test|is_test|demo|is_demo|simulated|mock)$";"i")) and $v==true)
         or (($k|test("^(mode|data_mode|source|provider)$";"i")) and ($v|type)=="string" and ($v|test("^(TEST|REPLAY|DEMO|SIMULATED|MOCK)";"i"))) )
  | "\($p|map(tostring)|join("."))=\($v|tostring|.[0:40])"] | .[0:3] | join("; ")'
for u in "$ORCH/api/orchestrator/monitor" "$ORCH/api/orchestrator/inbox?mode=live" \
         "$ORCH/api/orchestrator/ideas?mode=live&limit=100&events=none" "$TRK/api/tracker/personal/positions" \
         "$INS/api/market/indices"; do
  get "$u" 10; short="${u#http://127.0.0.1:}"
  if [ "$CODE" != 200 ]; then soft "$short HTTP $CODE"; continue; fi
  hits="$(printf '%s' "$BODY" | jq -r "$SCAN" 2>/dev/null)"
  if [ -z "$hits" ]; then pass "$short no test/demo markers"
  elif [ "$LIVE" = 1 ]; then fail "$short test/demo markers in session: $hits"
  else warn "$short test/demo markers (outside the session): $hits"; fi
done

# ── 5. Live prices ───────────────────────────────────────────────────────────────────────────────────────────────────
section "5. Live prices"
get "$TRK/api/tracker/personal/prices" 5; P_CODE="$CODE"; P_BODY="$BODY"
get "$ORCH/api/orchestrator/personal/prices" 6; O_CODE="$CODE"
if [ "$P_CODE" = 200 ] && [ "$O_CODE" = 200 ]; then pass "prices answer (tracker and Orchestrator pass-through)"
else fail "prices: tracker HTTP $P_CODE, Orchestrator pass-through HTTP $O_CODE"; fi
if [ "$P_CODE" = 200 ]; then
  BODY="$P_BODY"; n="$(jqb '.items | length')"
  if [ "${n:-0}" = 0 ]; then info "no open position (nothing to price)"
  else
    while IFS='|' read -r sym age delayed; do
      if [ "$delayed" = false ] && [ "$age" != null ] && awk "BEGIN{exit !($age <= ${DEMO_CHECK_MAX_AGE:-5})}"; then
        pass "$sym live price age ${age}s"
      else soft "$sym price age=${age}s delayed=$delayed"; fi
    done < <(jqb '.items[] | "\(.tradingsymbol)|\(.age_seconds)|\(.delayed)"')
  fi
fi
get "$SIG/health" 5
if [ "$CODE" != 200 ]; then fail "signal engine /health HTTP $CODE"
elif [ "$(jqb '(.collector // {}) | has("watch")')" = true ]; then
  pass "signal engine watch leases: $(jqb '.collector.watch | "\(.subscribed)/\(.cap) refused \(.refused)"') ws=$(jqb '.collector.ws.state')"
# 9 Oct 2026 (live): this build's /health reports the stream at the top level (ws.state, last_tick_age_s), not collector.watch
elif [ "$(jqb '.ws.state // ""')" = connected ] && [ "$(jqb '(.last_tick_age_s // 999) < 30')" = true ]; then
  pass "signal engine live stream: ws connected, last tick $(jqb '.last_tick_age_s')s, ticking $(jqb '.symbols.ticking // "-"')"
else soft "signal engine has no live price stream yet (ws=$(jqb '.ws.state // .collector.ws.state // "unknown"'), last tick $(jqb '.last_tick_age_s // "-"')s): the Kite stream connects at the session start"; fi
get "$ATH/broker/kite/status" 8
if [ "$CODE" = 200 ] && [ "$(jqb '.tokenValid')" = true ]; then pass "Kite token valid"
else fail "Kite token not valid (HTTP $CODE tokenValid=$(jqb '.tokenValid')): user logs in on the live machine"; fi

# ── 6. Ban list + NIFTY context ──────────────────────────────────────────────────────────────────────────────────────
section "6. Ban list, NIFTY context"
get "$ORCH/api/orchestrator/ban-list/state" 8; chk="$(jqb '.check')"
case "$CODE:$chk" in
  200:PASS) pass "ban list loaded for $(jqb '.today') ($(jqb '.list.count') names, $(jqb '.list.source'))" ;;
  200:N/A)  info "ban list N/A: $(jqb '.reason')" ;;
  200:WARN) warn "ban list: $(jqb '.reason') (user 9 Oct 2026: previous trading day's list used until today's loads)" ;;
  *)        fail "ban list HTTP $CODE check=$chk $(jqb '.reason // empty')" ;;
esac
get "$ORCH/api/orchestrator/nifty-context" 8
if [ "$CODE" != 200 ]; then fail "nifty-context HTTP $CODE"
elif [ "$(jqb '.available')" = true ] || { [ "$(jqb '.stale')" = false ] && [ "$(jqb '.age_seconds | type')" = number ]; }; then
  pass "NIFTY context present (age $(jqb '.age_seconds')s stale=$(jqb '.stale'))"   # 9 Oct: the card has no 'available' field
else soft "NIFTY context not available: $(jqb '.reason')"; fi

# ── 7. Alert sound policy ────────────────────────────────────────────────────────────────────────────────────────────
section "7. Alert sounds"
get "$ORCH/api/orchestrator/desk/day-policy" 8
if [ "$CODE" = 200 ] && [ "$(jqb '.new_idea_sound.valid')" = true ]; then
  until_="$(jqb '.new_idea_sound.until_ist')"
  if [ "$until_" = "14:45" ]; then pass "new-idea sound $(jqb '.new_idea_sound.mode') until 14:45, exits always sound"
  else warn "new-idea sound until $until_ (expected 14:45)"; fi
else fail "day-policy HTTP $CODE valid=$(jqb '.new_idea_sound.valid') $(jqb '.new_idea_sound.reason // empty')"; fi

printf '\nResult: %s FAIL, %s WARN (session %s)\n' "$FAILS" "$WARNS" "$SESSION"
[ "$FAILS" -eq 0 ]
