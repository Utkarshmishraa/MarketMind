#!/usr/bin/env bash
# Tests for `marketmind session export|import|list` (scripts/session_transfer.py) on a temp tree. No root needed.
#   bash scripts/test-session-export.sh
# Covers: path discovery from mia.conf / env files / unit Environment=, a consistent copy of a WAL database that
# another process keeps writing during the export, secret exclusion and refusal, manifest + sha256, import into a
# study folder with 750/640 modes, tamper/traversal refusal, re-import refusal, list, live databases untouched.
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$HERE/session_transfer.py"
T="$(mktemp -d)"; WRITER=""
cleanup() { [ -n "$WRITER" ] && kill "$WRITER" 2>/dev/null; wait 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
pass=0; fail=0
ok()  { printf '\033[32m[PASS]\033[0m %s\n' "$1"; pass=$((pass+1)); }
bad() { printf '\033[31m[FAIL]\033[0m %s\n' "$1"; fail=$((fail+1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

D=2026-10-05; SECRET_VALUE="sEcReT-$RANDOM-zz9"
APP="$T/opt/mia"; ETC="$T/etc/mia"; UNITS="$T/systemd"; LOGS="$T/log/marketmind"; STUDY="$T/study"
mkdir -p "$APP/orchestrator/data" "$APP/trade_tracker/data" "$APP/config" "$APP/replay_lab/data/live_sessions/$D" \
         "$APP/athena/app/ai/data/session/$D" "$T/custom" "$T/insight/archive/$D" "$ETC" "$UNITS" \
         "$LOGS/incidents" "$LOGS/verify" "$T/state"
# Configuration as installed: APP_DIR in mia.conf, a relocated orchestrator DB and the batch state in the env file
# (next to a credential line that must never be copied or printed), the Insight cache in a unit's Environment=.
printf 'APP_DIR=%s\nMIA_USER=%s\n' "$APP" "$(id -un)" > "$ETC/mia.conf"
printf 'ORCHESTRATOR_DB_PATH=%s\nAIAD_CLIENT_TOKEN=%s\nBATCH_SCHEDULER_STATE=%s\n' \
  "$T/custom/orch.sqlite3" "$SECRET_VALUE" "$T/state/state.json" > "$ETC/orchestrator.env"
printf '[Service]\nEnvironment=INSIGHT_DATA_CACHE=%s\nEnvironmentFile=-/etc/mia/orchestrator.env\n' "$T/insight" \
  > "$UNITS/mia-insight-data.service"
printf 'settings:\n  state_file: orchestrator/data/batch_scheduler/state.json\n' > "$APP/config/batches.yaml"
printf 'KITE_ACCESS_TOKEN=%s\n' "$SECRET_VALUE" > "$APP/athena/app/ai/.env.local"
echo '{"jobs": {}}' > "$T/state/state.json"
echo '{"type":"SESSION_START"}' > "$APP/replay_lab/data/live_sessions/$D/session_log.jsonl"
echo '{"text":"odd fill"}' > "$APP/athena/app/ai/data/session/$D/notes.jsonl"
printf '\x89PNG fake' > "$APP/athena/app/ai/data/session/$D/liquide-0123456789abcdef.png"
echo '{"rows": 1}' > "$T/insight/archive/$D/manifest.json"
echo inc > "$LOGS/incidents/20261005-101500-mia-athena-down.md"
echo other-day > "$LOGS/incidents/20261004-101500-mia-athena-down.md"
echo verify > "$LOGS/verify/20261005-160000.md"
python3 - "$APP/trade_tracker/data/tracker.sqlite3" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA journal_mode=WAL")
c.execute("CREATE TABLE personal_positions(id INTEGER PRIMARY KEY, symbol TEXT)")
c.execute("INSERT INTO personal_positions(symbol) VALUES ('NIFTY25O0925000CE')"); c.commit(); c.close()
PY
export SESSION_ETC_DIR="$ETC" SESSION_UNIT_DIR="$UNITS" SESSION_LOG_DIR="$LOGS" SESSION_STUDY_ROOT="$STUDY" \
       SESSION_JOURNAL=0 SESSION_OWNER="$(id -un)"

# A live writer: WAL mode, no auto-checkpoint (committed rows stay in the -wal file), inserting while we export.
python3 - "$T/custom/orch.sqlite3" "$T/written" <<'PY' &
import os, sqlite3, sys, time
c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA wal_autocheckpoint=0")
c.execute("PRAGMA busy_timeout=30000")
c.execute("CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY, at TEXT, payload TEXT)"); c.commit()
n = 0
while True:
    c.execute("INSERT INTO decisions(at, payload) VALUES (datetime('now'), ?)", ("x" * 2000,)); c.commit(); n += 1
    open(sys.argv[2] + ".t", "w").write(str(n)); os.replace(sys.argv[2] + ".t", sys.argv[2]); time.sleep(0.005)
PY
WRITER=$!
for _ in $(seq 100); do n="$(cat "$T/written" 2>/dev/null)"; [ "${n:-0}" -ge 200 ] 2>/dev/null && break; sleep 0.1; done
check "writer keeps rows in the WAL file" "[ -s '$T/custom/orch.sqlite3-wal' ]"
before_rows="$(cat "$T/written")"
tracker_sha="$(sha256sum "$APP/trade_tracker/data/tracker.sqlite3" | cut -d' ' -f1)"

# ── export ───────────────────────────────────────────────────────────────────
OUT="$T/out/mia-$D.tgz"; mkdir -p "$T/out"
python3 "$PY" export --date "$D" "$OUT" > "$T/export.log" 2>&1; rc=$?
check "export exits 0" "[ $rc -eq 0 ]" || cat "$T/export.log"
check "writer still running during/after export" "kill -0 $WRITER"
check "export prints the personal-data note" "grep -q 'must not\|Do not share' '$T/export.log'"
check "credential value never printed" "! grep -q '$SECRET_VALUE' '$T/export.log'"
mkdir -p "$T/x"; tar -C "$T/x" -xzf "$OUT"
top="$(ls "$T/x")"; X="$T/x/$top"
check "archive top folder is <host>-<date>" "[ '$top' = '$(hostname | tr -c 'A-Za-z0-9._\n-' '-')-$D' ]"
check "orchestrator DB found via ORCHESTRATOR_DB_PATH" "[ -f '$X/db/orchestrator.sqlite3' ]"
check "tracker DB (personal trades) included" "[ -f '$X/db/tracker.sqlite3' ]"
check "copies carry no -wal/-shm" "! ls '$X/db' | grep -qE -- '-(wal|shm)$'"
copied="$(python3 -c "import sqlite3,sys; c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True); print(c.execute('select count(*) from decisions').fetchone()[0], c.execute('pragma integrity_check').fetchone()[0], c.execute('pragma journal_mode').fetchone()[0])" "$X/db/orchestrator.sqlite3")"
read -r crows cint cmode <<<"$copied"
check "WAL copy holds every row committed before export ($crows >= $before_rows)" "[ '$crows' -ge '$before_rows' ]"
check "copy passes integrity_check and is self-contained (journal_mode=delete)" "[ '$cint' = ok ] && [ '$cmode' = delete ]"
check "batch state from BATCH_SCHEDULER_STATE" "[ -f '$X/files/batch_scheduler/state.json' ]"
check "recorder log for the day" "[ -f '$X/files/recorder/$D/session_log.jsonl' ]"
check "Athena session notes + screenshot" "[ -f '$X/files/athena_session/$D/notes.jsonl' ] && [ -f '$X/files/athena_session/$D/liquide-0123456789abcdef.png' ]"
check "Insight archive via unit Environment=INSIGHT_DATA_CACHE" "[ -f '$X/files/insight_archive/$D/manifest.json' ]"
check "only that day's incidents and verify reports" "[ -f '$X/logs/incidents/20261005-101500-mia-athena-down.md' ] && [ ! -e '$X/logs/incidents/20261004-101500-mia-athena-down.md' ] && [ -f '$X/logs/verify/20261005-160000.md' ]"
check "no .env / token files in the archive" "! tar -tzf '$OUT' | grep -qiE '\.env|token|secret|credential'"
check "credential value appears nowhere in the archive" "! zcat '$OUT' | grep -aq '$SECRET_VALUE'"
check "manifest sha256 matches every file" "python3 - '$X' <<'PY'
import hashlib, json, pathlib, sys
x = pathlib.Path(sys.argv[1]); m = json.loads((x / 'manifest.json').read_text())
assert m['session_date'] == '$D' and m['contains_personal_data'] and m['hostname']
assert all(hashlib.sha256((x / f['path']).read_bytes()).hexdigest() == f['sha256'] for f in m['files'])
assert m['databases']['db/tracker.sqlite3']['tables']['personal_positions'] == 1
PY"
check "missing notifications DB reported, not fatal" "grep -q 'notifications.sqlite3' '$T/export.log'"
python3 "$PY" export --date "$D" "$OUT" > /dev/null 2>&1; rc=$?
check "export refuses to overwrite an existing file" "[ $rc -ne 0 ]"

# Exclusion: a secret-looking file or a symlink inside an exported folder is left out (listed by name only); the
# export still succeeds and the archive never contains it.
echo x > "$APP/replay_lab/data/live_sessions/$D/kite_token.json"
ln -s "$APP/athena/app/ai/.env.local" "$APP/athena/app/ai/data/session/$D/link"
python3 "$PY" export --date "$D" "$T/out/excluded.tgz" > "$T/refuse.log" 2>&1; rc=$?
check "secret-looking file and symlink left out, export still written" "[ $rc -eq 0 ] && [ -s '$T/out/excluded.tgz' ] && grep -q 'kite_token' '$T/refuse.log' && grep -q 'link (symlink)' '$T/refuse.log'"
check "excluded entries absent from the archive" "! tar -tzf '$T/out/excluded.tgz' | grep -qE 'kite_token|/link$'"
check "excluded entries named in the manifest" "tar -xzOf '$T/out/excluded.tgz' --wildcards '*/manifest.json' | grep -q kite_token"
rm -f "$T/out/excluded.tgz"
rm "$APP/replay_lab/data/live_sessions/$D/kite_token.json" "$APP/athena/app/ai/data/session/$D/link"

check "journal redaction masks credential-like values" "python3 - '$PY' <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location('st', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
line = 'kite access_token=abc123 Authorization: Bearer zzz \"api_secret\": \"qq\" AIAD_CLIENT_TOKEN=tt ok=1'
out = m.REDACT.sub(lambda g: g.group(1) + g.group(2) + '<redacted>', line)
assert not any(v in out for v in ('abc123', 'zzz', 'qq', '=tt')) and 'ok=1' in out, out
PY"

# ── import ───────────────────────────────────────────────────────────────────
python3 "$PY" import "$OUT" > "$T/import.log" 2>&1; rc=$?
check "import exits 0" "[ $rc -eq 0 ]" || cat "$T/import.log"
S="$STUDY/$top"
check "study folder created with verified files" "[ -f '$S/db/orchestrator.sqlite3' ] && [ -f '$S/import.json' ] && grep -q 'verified' '$T/import.log'"
check "study modes: dirs 750, files 640" "[ \"\$(find '$S' -type d ! -perm 750 | wc -l)\" -eq 0 ] && [ \"\$(find '$S' -type f ! -perm 640 | wc -l)\" -eq 0 ]"
check "import prints how to run the study tools on the copy" "grep -q -- '--orchestrator-db \$S/db/orchestrator.sqlite3' '$T/import.log' && grep -q 'MIA_ARCHIVE_DIR=\$S' '$T/import.log'"
check "live tracker DB untouched" "[ \"\$(sha256sum '$APP/trade_tracker/data/tracker.sqlite3' | cut -d' ' -f1)\" = '$tracker_sha' ]"
python3 "$PY" import "$OUT" > /dev/null 2>&1; rc=$?
check "re-import refused (existing study kept)" "[ $rc -ne 0 ] && [ -f '$S/import.json' ]"
python3 "$PY" list > "$T/list.log" 2>&1
check "list shows the study" "grep -q '$top' '$T/list.log' && grep -q '$D' '$T/list.log'"

# Tampered archive: one changed byte fails verification and leaves nothing behind.
rm -rf "$S"; printf 'changed' >> "$X/files/recorder/$D/session_log.jsonl"
tar -C "$T/x" -czf "$T/out/tampered.tgz" "$top"
python3 "$PY" import "$T/out/tampered.tgz" > "$T/tamper.log" 2>&1; rc=$?
check "tampered archive refused, nothing imported" "[ $rc -ne 0 ] && grep -q 'checksum mismatch' '$T/tamper.log' && [ ! -e '$S' ] && [ -z \"\$(ls -A '$STUDY')\" ]"
# Traversal / secret entries are refused before anything is extracted.
mkdir -p "$T/evil/$top"; cp "$X/manifest.json" "$T/evil/$top/"; echo k > "$T/evil/.env.local"
tar -C "$T/evil" -czf "$T/out/evil.tgz" "$top" .env.local
python3 "$PY" import "$T/out/evil.tgz" > /dev/null 2>&1; rc=$?
check "archive with extra top-level/.env entry refused" "[ $rc -ne 0 ] && [ -z \"\$(ls -A '$STUDY')\" ]"
python3 - "$T/out/trav.tgz" "$top" <<'PY'
import io, sys, tarfile
with tarfile.open(sys.argv[1], "w:gz") as t:
    for name in (f"{sys.argv[2]}/manifest.json", f"{sys.argv[2]}/../../escape.txt"):
        i = tarfile.TarInfo(name); i.size = 2; t.addfile(i, io.BytesIO(b"{}"))
PY
python3 "$PY" import "$T/out/trav.tgz" > /dev/null 2>&1; rc=$?
check "path traversal entry refused" "[ $rc -ne 0 ] && [ ! -e '$T/escape.txt' ] && [ ! -e '$STUDY/../escape.txt' ]"

kill "$WRITER" 2>/dev/null; wait "$WRITER" 2>/dev/null; WRITER=""
# T-251: --slim reduces the big tables of the STAGED copy only; the live database keeps every row.
python3 - "$T/custom/orch.sqlite3" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("CREATE TABLE IF NOT EXISTS decision_evidence(decision_id TEXT PRIMARY KEY, created_at TEXT, payload_json TEXT)")
c.execute("CREATE TRIGGER IF NOT EXISTS ev_no_del BEFORE DELETE ON decision_evidence BEGIN SELECT RAISE(ABORT,'immutable'); END")
for d, n in (("2026-09-20", 4), ("2026-10-05", 2)):
    for i in range(n): c.execute("INSERT OR IGNORE INTO decision_evidence VALUES (?,?,?)", (f"{d}-{i}", f"{d}T05:00:00+00:00", "x"))
c.commit(); c.close()
PY
python3 "$PY" export --slim --date "$D" "$T/out/slim.tgz" > "$T/slim.log" 2>&1; rc=$?
check "T-251: slim export succeeds" "[ $rc -eq 0 ]"
check "T-251: slim copy keeps only the session window; live DB keeps all rows" "python3 - '$T/out/slim.tgz' '$T/custom/orch.sqlite3' <<'PY'
import io, sqlite3, sys, tarfile, tempfile, os
tar = tarfile.open(sys.argv[1]); m = next(x for x in tar.getmembers() if x.name.endswith('db/orchestrator.sqlite3'))
f = tempfile.NamedTemporaryFile(delete=False); f.write(tar.extractfile(m).read()); f.close()
kept = sqlite3.connect(f.name).execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0]
live = sqlite3.connect(sys.argv[2]).execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0]
os.unlink(f.name); sys.exit(0 if (kept, live) == (2, 6) else 1)
PY"
echo; echo "session export tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
