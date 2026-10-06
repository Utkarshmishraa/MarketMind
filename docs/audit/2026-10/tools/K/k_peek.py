import json, sqlite3
D = "/opt/marketmind/mia/replay_lab/data"
j = json.load(open(f"{D}/minute_history/minute/RELIANCE.json"))
print({k: (v if k != "candles" else v[:2]) for k, v in j.items()} if isinstance(j, dict) else str(j)[:300])
import os; print(sorted(os.listdir(f"{D}/minute_history/minute"))[:8]); print(os.listdir(f"{D}/minute_history/day")[:5])
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
for t in ("WATCHLIST", "IDEA", "ACTIVATED", "IDEA_EXPIRED"):
    for r in c.execute("select e.event_id, i.symbol, i.family, e.at, e.price, e.detected_at, e.bar_time, e.void_reason, substr(e.detail_json,1,300) from idea_events e join ideas i using(idea_id) where e.mode='LIVE' and e.at like '2026-10-05%' and e.type=? limit 2", (t,)):
        print(t, r)
print(c.execute("select min(detected_at), max(detected_at) from idea_events where at like '2026-10-05%' and mode='LIVE'").fetchall())
print(c.execute("select substr(detected_at,1,10), count(*) from idea_events where mode='LIVE' group by 1").fetchall())
print(c.execute("select min(captured_at), max(captured_at) from regime_snapshots").fetchall())
print(c.execute("select min(created_at), max(created_at) from decisions").fetchall())
print(c.execute("select substr(created_at,1,10), count(*) from decisions group by 1").fetchall())
