"""Agent K: summarise LIVE ideas/events recorded in orchestrator.sqlite3 and replay.sqlite3 (read-only)."""
import sqlite3, json, collections
for label, path in (("LIVE-STORE", "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"),
                    ("REPLAY-STORE", "/opt/marketmind/mia/replay_lab/data/replay.sqlite3")):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    print("==", label)
    for r in c.execute("select mode, opened_session, family, count(*) from ideas group by 1,2,3 order by 2,1,3"):
        print("  ideas", r)
    for r in c.execute("select mode, substr(at,1,10), type, count(*), sum(void_reason is not null) from idea_events group by 1,2,3 order by 2,1,3"):
        print("  events", r)
    if label == "LIVE-STORE":
        for r in c.execute("select signal_id, session, symbol, side, bar_open, received_at, status, reason from engine_signals"):
            print("  engine_signal", r)
        for r in c.execute("select scan_id, created_at, as_of, mode, config_version from idea_scans"):
            print("  scan", r)
        for r in c.execute("select snapshot_id, session_date, captured_at, sha256, kind from config_snapshots"):
            print("  config", r)
