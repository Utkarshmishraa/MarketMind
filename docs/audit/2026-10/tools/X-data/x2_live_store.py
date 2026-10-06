"""X: live idea store provenance check (read-only, sqlite mode=ro)."""
import sqlite3, collections, os, time
P = "/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
print("file mtime", time.ctime(os.path.getmtime(P)))
c = sqlite3.connect(f"file:{P}?mode=ro", uri=True)
tabs = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("tables:", tabs)
for t in tabs:
    if any(k in t for k in ("idea", "inbox", "scan", "alert", "notif", "approval", "decision", "engine_sig")):
        cols = [r[1] for r in c.execute(f"pragma table_info('{t}')")]
        n = c.execute(f"select count(*) from '{t}'").fetchone()[0]
        print(f"  {t} n={n} cols={cols}")
print("ideas by mode:", c.execute("select mode,count(*) from ideas group by 1").fetchall())
print("idea_events by mode:", c.execute("select mode,count(*) from idea_events group by 1").fetchall())
print("idea_scans:", c.execute("select mode, count(*), min(created_at), max(created_at), min(as_of), max(as_of) from idea_scans group by 1").fetchall())
