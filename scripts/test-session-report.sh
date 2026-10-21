#!/usr/bin/env bash
# Tests for `marketmind session report` (scripts/session_report.py) on a fixture study folder. No root, no network.
#   bash scripts/test-session-report.sh
# The fixture databases use the real schemas: IdeaStore.initialize() (ideas, idea_events, notification_inbox) and
# the schema SQL of trade_tracker/personal_trades.py and orchestrator/operations.py (read from the source with ast,
# so no service dependencies are needed). Covers every aggregate of the T-230 handoff step 4 that the study holds,
# the privacy guard (no personal quantity/avg_price/pnl/price/tradingsymbol, scrubbed free text, refusal on a
# forbidden field), read-only use of the study (sha256 unchanged, no -wal/-shm), `latest`, live extras labelling
# and the scoreboard fallbacks.
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
PY="$HERE/session_report.py"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { printf '\033[32m[PASS]\033[0m %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '\033[31m[FAIL]\033[0m %s\n' "$1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

D=2026-10-05
STUDY_ROOT="$T/study"; S="$STUDY_ROOT/testhost-$D"
mkdir -p "$S/db" "$S/files/recorder/$D" "$S/files/insight_archive/$D" "$S/files/batch_scheduler" \
         "$S/logs/incidents" "$S/logs/verify"
cat > "$S/manifest.json" <<EOF
{"format": "marketmind-session/1", "hostname": "testhost", "session_date": "$D", "created_at": "${D}T16:05:00+05:30",
 "git_commit": "0123456789abcdef", "journal": "9 lines, 1 credential-like values redacted", "missing": [], "files": []}
EOF
echo '{"imported_at": "2026-10-05T16:10:00+05:30"}' > "$S/import.json"

PYTHONPATH="$REPO/mia" python3 - "$S" "$REPO/mia" "$D" <<'PY' || { echo "fixture build failed"; exit 1; }
import ast, json, sqlite3, sys
from pathlib import Path
S, MIA, D = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
from orchestrator.ideas.store import IdeaStore

def schema(source: Path, marker: str) -> str:
    """The CREATE TABLE script string in a module's source (no import of its service dependencies)."""
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and marker in node.value:
            return node.value
    raise SystemExit(f"schema {marker} not found in {source}")

orch = S / "db" / "orchestrator.sqlite3"
IdeaStore(orch, "LIVE").initialize()
c = sqlite3.connect(orch)
c.executescript(schema(MIA / "orchestrator" / "side_stores.py", "CREATE TABLE IF NOT EXISTS operational_events"))   # T-567 moved it; the orch db here is the pre-move bundle layout session_report still reads
j = lambda v: json.dumps(v, sort_keys=True)
def idea(i, family, kind, status, opened, expiry=None):
    payload = {"idea_id": i, "family": family, "contract": {"label": f"{i} CE", "expiry": expiry} if expiry else None}
    c.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session, entry_at,"
              " updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (i, "LIVE", kind, "MIAIDEA" + i.upper(), "BUY", family, "OPTION", status, opened, f"{opened}T09:30:00+05:30",
               f"{D}T10:00:00+00:00", j(payload)))
n = 0
def ev(i, etype, hhmm, day=D, gate=None):
    global n; n += 1
    detail = {"backtest_gate": gate} if gate else {}
    c.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
              " VALUES (?,?,?,?,?,?,?,?)",
              (f"e{n}", i, "LIVE", etype, f"{day}T{hhmm}:00+05:30", 100.0, j(detail), "m"))
HOLD = {"verdict": "HOLD", "code": "NO_CACHE", "mode": "shadow"}
OK = {"verdict": "ELIGIBLE", "code": "ELIGIBLE", "mode": "shadow"}
idea("a1", "STAGED_BREAKOUT", "OPTION", "ACTIVE", D, "2026-10-27")
ev("a1", "WATCHLIST", "10:55"); ev("a1", "IDEA", "11:24"); ev("a1", "IDEA_EXPIRED", "15:00")
ev("a1", "ACTIVATED", "12:31", gate=HOLD)                       # recorded after the premature expiry (RC5)
idea("b1", "STAGED_BREAKOUT", "OPTION", "TARGET_HIT", D, "2026-10-27")
ev("b1", "IDEA", "10:00"); ev("b1", "ACTIVATED", "10:05", gate=OK); ev("b1", "TARGET_1_HIT", "11:00")
idea("c1", "BREAKOUT", "EQUITY", "STOP_HIT", D)
ev("c1", "NEW_IDEA", "09:40", gate=HOLD); ev("c1", "STOP_HIT", "10:40")
idea("d1", "STAGED_BREAKOUT", "OPTION", "ACTIVE", "2026-09-20", "2026-09-29")   # contract expired, still ACTIVE
ev("d1", "ACTIVATED", "10:00", day="2026-09-20")
idea("e1", "STAGED_REVERSAL", "OPTION", "EXPIRED", D, "2026-10-27")
ev("e1", "ACTIVATED", "10:10"); ev("e1", "IDEA_EXPIRED", "15:00")             # both events, normal order
idea("f1", "STAGED_BREAKDOWN", "OPTION", "STOP_HIT", D, "2026-10-27")
ev("f1", "IDEA", "10:20"); ev("f1", "STOP_HIT", "10:50")                       # outcome without ACTIVATED (bug signal)

def inbox(eid, cat, status, event_at, payload, decided=None, note=None):
    c.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol, test, title,"
              " message, payload_json, status, decided_at, decision_note, segment) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (eid, event_at, event_at, "IDEAS", cat, None, 0, "t", "m", j(payload), status, decided, note, "FNO"))
inbox("i1", "OPTION_IDEA", "PENDING_APPROVAL", f"{D}T06:01:00+00:00", {"idea_id": "a1"})
inbox("i2", "STOCK_IDEA", "PENDING_APPROVAL", "2026-09-15T05:00:00+00:00", {"idea_id": "old"})
inbox("i3", "OPTION_IDEA", "APPROVED", f"{D}T04:40:00+00:00", {"idea_id": "b1"}, f"{D}T04:45:00+00:00",
      "OVERRIDE of risk gate BLOCK (daily loss): user reason")
personal = {"tradingsymbol": "PRIVSYM26OCT999CE", "quantity": 750, "price": 123.45, "kind": "OPTION"}
for k, t in enumerate(("PERSONAL_OPENED", "STOP_NEAR", "PERSONAL_CLOSED")):
    inbox(f"p{k}", "PERSONAL_TRADE", "PENDING_APPROVAL", f"{D}T0{5 + k}:00:00+00:00", {**personal, "event_type": t})
inbox("p9", "PERSONAL_TRADE", "APPROVED", f"{D}T05:30:00+00:00", {**personal, "event_type": "PERSONAL_OPENED"},
      f"{D}T05:31:00+00:00")
def op(eid, ts, service, event, level, fields=None):
    body = {"event_id": eid, "timestamp": ts, "service": service, "event": event,
            "data": {"level": level, "fields": fields or {}}}
    c.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)", (eid, ts, service, event, j(body)))
op("o1", f"{D}T10:32:05+00:00", "TRACKER", "insight_archive_verify_failed", "ERROR", {"date": D})
op("o2", f"{D}T10:33:05+00:00", "TRACKER", "insight_archive_verify_failed", "ERROR", {"date": D})
op("o3", f"{D}T10:30:17+00:00", "BATCH_SCHEDULER", "batch_job_start", "INFO", {"job": "backtest_fetch", "session": "2026-10-01", "attempt": 1})
op("o4", f"{D}T10:31:00+00:00", "BATCH_SCHEDULER", "batch_job_failed", "ERROR", {"job": "market_events"})
op("o5", f"{D}T03:00:00+00:00", "SERVER", "kite_token_expired", "WARNING")
op("o6", f"{D}T03:01:00+00:00", "SERVER", "http_request", "INFO")
op("o7", "2026-10-04T10:00:00+00:00", "SERVER", "old_error", "ERROR")                # previous day: excluded
c.commit(); c.close()

from trade_tracker.personal_migrations import ensure_personal_schema   # T-494: the Tracker's numbered migrations
ensure_personal_schema(S / "db" / "tracker.sqlite3")                     # make the real tables (no service imports)
t = sqlite3.connect(S / "db" / "tracker.sqlite3")
pos = {"tradingsymbol": "PRIVSYM26OCT999CE", "quantity": 750, "avg_price": 123.45, "pnl": -4321.5, "ltp": 118.2}
for pid, status, opened, closed in (("q1", "CLOSED", f"{D}T04:00:00+00:00", f"{D}T06:00:00+00:00"),
                                    ("q2", "OPEN", f"{D}T05:00:00+00:00", None),
                                    ("q3", "OPEN", "2026-10-03T05:00:00+00:00", None)):
    t.execute("INSERT INTO personal_positions VALUES (?,?,?,?,?,?,?,?)",
              (pid, f"key-{pid}", status, opened, opened, closed, opened, j({**pos, "id": pid})))
for k, (etype, at) in enumerate((("PERSONAL_OPENED", f"{D}T04:00:00+00:00"), ("PERSONAL_OPENED", f"{D}T05:00:00+00:00"),
                                 ("TRAIL_MOVED", f"{D}T05:30:00+00:00"), ("PERSONAL_CLOSED", f"{D}T06:00:00+00:00"),
                                 ("PERSONAL_OPENED", "2026-10-03T05:00:00+00:00"))):
    t.execute("INSERT INTO personal_events VALUES (?,?,?,?,?,0)", (f"pe{k}", "q1", etype, at, j({**pos, "type": etype})))
t.commit(); t.close()
PY
printf '{"type":"SESSION_START"}\n{"type":"SCAN"}\n{"type":"SCAN"}\n' > "$S/files/recorder/$D/session_log.jsonl"
echo '{"rows": 1}' > "$S/files/insight_archive/$D/manifest.json"
echo '{"version": 1, "jobs": {"backtest_fetch": {"2026-10-01": {"status": "RUNNING", "attempts": 1}}}}' \
  > "$S/files/batch_scheduler/state.json"
printf '# Incident\n\n- When: x\n- Summary: After-close batch run failed for PRIVSYM26OCT999CE.\n' \
  > "$S/logs/incidents/20261005-153916-mia-batches-batch-failed.md"
printf '# MarketMind verify\n\n**PASS**\n\n| Result | Check | Detail |\n|---|---|---|\n| PASS | a | b |\n\n| WARN | a | b |\n| WARN | c | d |\n' \
  > "$S/logs/verify/20261005-160000.md"
printf '# MarketMind verify\n\n**FAIL — 1 check(s)**\n\n| Result | Check | Detail |\n|---|---|---|\n| FAIL | a | b |\n' \
  > "$S/logs/verify/20261005-170000.md"
cat > "$S/logs/journal.txt" <<'EOF'
2026-10-05T09:00:00.000000+05:30 testhost systemd[1]: Started mia-orchestrator.service - MIA Orchestrator.
2026-10-05T11:00:00.000000+05:30 testhost systemd[1]: mia-orchestrator.service: Main process exited, code=exited, status=1/FAILURE
2026-10-05T11:00:00.100000+05:30 testhost systemd[1]: mia-orchestrator.service: Failed with result 'exit-code'.
2026-10-05T11:00:05.000000+05:30 testhost systemd[1]: mia-orchestrator.service: Scheduled restart job, restart counter is at 1.
2026-10-05T11:00:06.000000+05:30 testhost systemd[1]: Started mia-orchestrator.service - MIA Orchestrator.
2026-10-05T11:10:00.000000+05:30 testhost python[123]: ERROR personal sync failed for PRIVSYM26OCT999CE qty 750 access_token=abc-secret-1
2026-10-05T11:11:00.000000+05:30 testhost python[123]: ERROR personal sync failed for PRIVSYM26OCT999CE qty 900 access_token=abc-secret-2
2026-10-05T11:12:00.000000+05:30 testhost python[124]: Traceback (most recent call last):
2026-10-05T11:13:00.000000+05:30 testhost python[124]: INFO all good
EOF
before="$(cd "$S" && find . -type f -print0 | sort -z | xargs -0 sha256sum)"
export SESSION_STUDY_ROOT="$STUDY_ROOT" SESSION_MIA_DIR="$T/no-mia" SESSION_LIVE=0
OUT="$T/out"
python3 "$PY" "$S" --out "$OUT" > "$T/run.log" 2>&1; rc=$?
check "report exits 0" "[ $rc -eq 0 ]" || cat "$T/run.log"
check "writes REPORT.md and summary.json" "[ -s '$OUT/REPORT.md' ] && [ -s '$OUT/summary.json' ]"
check "prints STUDY= and OUT= for the one-click script" "grep -qx 'STUDY=testhost-$D' '$T/run.log' && grep -qx 'OUT=$OUT' '$T/run.log'"
after="$(cd "$S" && find . -type f -print0 | sort -z | xargs -0 sha256sum)"
check "study copy unchanged (sha256 of every file) and no -wal/-shm created" "[ \"\$before\" = \"\$after\" ] && ! ls '$S/db' | grep -qE -- '-(wal|shm)$'"

check "aggregates match the fixture" "python3 - '$OUT/summary.json' <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
ib, idx, g, p, o, j, f = (s[k] for k in ('inbox', 'ideas', 'backtest_gate', 'personal', 'operations', 'journal', 'files'))
assert s['manifest']['git_commit'] == '0123456789abcdef' and s['session_date'] == '2026-10-05'
assert ib['by_category_status_today'] == {'OPTION_IDEA': {'APPROVED': 1, 'PENDING_APPROVAL': 1},
                                          'PERSONAL_TRADE': {'APPROVED': 1, 'PENDING_APPROVAL': 3}}, ib['by_category_status_today']
assert ib['by_category_status_all_time']['STOCK_IDEA'] == {'PENDING_APPROVAL': 1}
assert ib['pending_older_than_today'] == {'STOCK_IDEA': 1}
assert ib['approvals_today'] == [{'category': 'OPTION_IDEA', 'family': 'STAGED_BREAKOUT', 'count': 1},
                                 {'category': 'PERSONAL_TRADE', 'family': 'personal', 'count': 1}], ib['approvals_today']
assert ib['personal_trade_events_today'] == {'PERSONAL_CLOSED': 1, 'PERSONAL_OPENED': 2, 'STOP_NEAR': 1}
assert ib['gate_overrides_all_time'] == {'risk_gate_block': 1}
fam = idx['today_by_family']
assert fam['STAGED_BREAKOUT'] == {'new': 2, 'entered': 2, 'activated': 2, 'expired': 1, 'target': 1, 'stop': 0}, fam
# Finding 2: a non-staged family enters on NEW_IDEA (no ACTIVATED by design); its stop is not an orphan outcome.
assert fam['BREAKOUT'] == {'new': 1, 'entered': 1, 'activated': 0, 'expired': 0, 'target': 0, 'stop': 1}, fam
assert idx['outcome_without_entry_all_time'] == {'count': 1, 'example_idea_ids': ['f1']}, idx['outcome_without_entry_all_time']
assert fam['STAGED_REVERSAL']['expired'] == 1
pe = idx['premature_expiry']
assert pe['both_events_all_time'] == 2 and pe['activated_recorded_after_expired_all_time'] == 1 and pe['example_idea_ids'] == ['a1'], pe
assert idx['contract_expired_but_active'] == {'count': 1, 'example_idea_ids': ['d1']}
assert g['by_verdict'] == {'ELIGIBLE': 1, 'HOLD': 2} and g['by_verdict_code'] == {'HOLD NO_CACHE': 2, 'ELIGIBLE ELIGIBLE': 1}
assert p['positions_opened_today'] == 2 and p['positions_closed_today'] == 1 and p['positions_open_at_export'] == 2
assert p['events_today'] == {'PERSONAL_CLOSED': 1, 'PERSONAL_OPENED': 2, 'TRAIL_MOVED': 1}, p
assert [(i['service'], i['event'], i['count']) for i in o['incidents_today']] == [
    ('BATCH_SCHEDULER', 'batch_job_failed', 1), ('TRACKER', 'insight_archive_verify_failed', 2)], o['incidents_today']
assert o['batch_alerts_today'] == {'batch_job_failed': 1} and o['kite_token_events_today'] == {'kite_token_expired': 1}
assert o['backtest_fetch_events_today'][0]['event'] == 'batch_job_start'
u = j['units']['mia-orchestrator']
assert u == {'exit_nonzero': 1, 'failed': 1, 'auto_restart': 1}, u
assert j['starts_by_description'] == {'mia-orchestrator.service - MIA Orchestrator': 2}, j['starts_by_description']
assert j['distinct_errors'] == 2 and j['errors'][0]['count'] == 2, j['errors']
assert f['recorder']['rows'] == 3 and f['insight_archive']['files'] == 1
assert f['batch_jobs']['backtest_fetch']['status'] == 'RUNNING'
v = f['verify_reports']
assert v['count'] == 2 and v['by_result'] == {'PASS': 1, 'FAIL': 1} and v['not_passed'] == ['20261005-170000.md'], v
assert v['last'] == {'file': '20261005-170000.md', 'result': 'FAIL', 'readiness_warnings': 0}, v
PY"

check "PRIVACY: no forbidden field name anywhere in summary.json" "python3 - '$OUT/summary.json' <<'PY'
import json, sys
bad = {'quantity', 'qty', 'avg_price', 'pnl', 'price', 'pnl_pct', 'ltp', 'tradingsymbol', 'account_id', 'token'}
def walk(n):
    if isinstance(n, dict):
        for k, v in n.items():
            assert k.lower() not in bad, k
            walk(v)
    elif isinstance(n, list):
        for v in n: walk(v)
walk(json.load(open(sys.argv[1])))
PY"
check "PRIVACY: personal symbol, quantity, prices, P&L and tokens appear in neither file" \
  "! grep -qE 'PRIVSYM|123\.45|4321|118\.2|abc-secret|\b750\b|\b900\b' '$OUT/REPORT.md' '$OUT/summary.json'"
check "PRIVACY: journal/incident text scrubbed, not dropped" "grep -q '<personal>' '$OUT/REPORT.md' && grep -q 'access_token=<redacted>' '$OUT/REPORT.md'"
check "PRIVACY: assert_private refuses a forbidden field" "python3 - '$PY' <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location('sr', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
m.assert_private({'personal': {'events_today': {'X': 1}}})
for key in ('quantity', 'avg_price', 'pnl', 'price'):
    try:
        m.assert_private({'personal': {'rows': [{key: 1}]}})
    except ValueError:
        continue
    raise SystemExit(f'{key} not refused')
PY"
check "MIA idea ids are reported (allowed)" "grep -q 'a1' '$OUT/REPORT.md' && grep -q 'd1' '$OUT/REPORT.md'"
check "scoreboard: missing tool explained, not fatal" "grep -q 'Not run: scoreboard tool or Python not found' '$OUT/REPORT.md'"
check "T-251: unlabelled scoreboard is stated in the report and flagged for the 08:00 rerun" "grep -q 'OUTCOME LABELS MISSING' '$OUT/REPORT.md' && grep -q '\"labels_missing\": true' '$OUT/summary.json'"
check "no live section unless on the recording machine" "! grep -q 'Live at' '$OUT/REPORT.md' && grep -q 'Live checks not included' '$OUT/REPORT.md'"
check "R-090: Alert load section: counts by tier and hour, peak window, flood minutes (same tiering as the monitor)" "grep -q '## Alert load' '$OUT/REPORT.md' && python3 - '$OUT/summary.json' <<'PY'
import json, sys
al = json.load(open(sys.argv[1]))['alert_load']
assert al['available'], al
assert al['by_tier'] == {'critical': 0, 'action': 1, 'info': 3}, al['by_tier']
assert al['peak_window_count'] == 1 and al['flood_minutes'] == 0 and al['alert_rows'] == 4
assert sorted(al['by_hour']) and all(set(v) == {'critical', 'action', 'info'} for v in al['by_hour'].values())
PY"
check "risk gate: explains it is not stored, shows the override" "grep -q 'not stored' '$OUT/REPORT.md' && grep -q 'risk_gate_block' '$OUT/REPORT.md'"

# Live extras: a fake `marketmind` (read-only commands only) and the label with its time.
cat > "$T/marketmind" <<'EOF'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  "verify ") printf '\033[32m[PASS]\033[0m x\n[WARN] Replay catalogue — missing → run marketmind data bootstrap\nALL CHECKS PASSED · 1 machine readiness warning(s) — report: r\n' ;;
  "perms check") echo "perms: runtime data is owned by mia and not world-accessible" ;;
  "health ") printf '[PASS] MIA Server\nDeployed: abc\n' ;;
  "data status") echo "catalogue  1 files  newest 2026-10-05" ;;
  *) echo "unexpected $*" >&2; exit 9 ;;
esac
EOF
chmod +x "$T/marketmind"
SESSION_LIVE=1 SESSION_MARKETMIND_BIN="$T/marketmind" SESSION_NOW="2026-10-05T16:30:00+05:30" SESSION_ETC_DIR="$T/none" \
  python3 "$PY" latest --out "$T/live" --no-scoreboard > "$T/live.log" 2>&1; rc=$?
check "latest resolves the study; live run exits 0" "[ $rc -eq 0 ] && grep -qx 'STUDY=testhost-$D' '$T/live.log'" || cat "$T/live.log"
check "live extras labelled with their time" "grep -q 'Live at 2026-10-05T16:30:00+05:30' '$T/live/REPORT.md'"
check "live: verify summary + readiness warning + perms + health + data status" \
  "grep -q 'ALL CHECKS PASSED · 1 machine readiness' '$T/live/REPORT.md' && grep -q 'Replay catalogue' '$T/live/REPORT.md' && grep -q 'not world-accessible' '$T/live/REPORT.md' && grep -q 'MIA Server' '$T/live/REPORT.md' && grep -q 'catalogue  1 files' '$T/live/REPORT.md'"
check "live: backtest_fetch state reported even when unavailable" "grep -q 'backtest_fetch' '$T/live/REPORT.md'"

# Scoreboard against the repository's own tool when its dependencies are importable here (else skipped).
if PYTHONPATH="$REPO/mia" python3 -c 'import yaml, replay_lab.tools.scoreboard' 2>/dev/null; then
  SESSION_MIA_DIR="$REPO/mia" SESSION_MIA_PYTHON="$(command -v python3)" python3 "$PY" "$S" --out "$T/sb" > "$T/sb.log" 2>&1
  check "scoreboard runs on a copy of the study DB and its summary table is included" \
    "grep -q '| MIA notified |' '$T/sb/REPORT.md' && grep -q '\"ran\": true' '$T/sb/summary.json'" || { cat "$T/sb.log"; grep -A3 Scoreboard "$T/sb/REPORT.md"; }
  after2="$(cd "$S" && find . -type f -print0 | sort -z | xargs -0 sha256sum)"
  check "study still unchanged after the scoreboard" "[ \"\$before\" = \"\$after2\" ]"
else
  printf '\033[33m[SKIP]\033[0m scoreboard run (yaml / replay_lab not importable with python3 here)\n'
fi
python3 "$PY" "$T/nope" > /dev/null 2>&1; rc=$?
check "a folder without manifest.json is refused" "[ $rc -ne 0 ]"

echo; echo "session report tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
