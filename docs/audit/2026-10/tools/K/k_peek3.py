import sqlite3, json
c = sqlite3.connect("file:/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3?mode=ro", uri=True)
rid, created, p = c.execute("select id, created_at, payload_json from decisions where created_at >= '2026-10-05T05:00' order by created_at limit 1").fetchone()
p = json.loads(p)
def walk(d, path=""):
    if isinstance(d, dict):
        for k, v in d.items():
            if any(s in k.lower() for s in ("regime", "ema", "timestamp", "as_of", "candle")):
                print(path + "/" + k, str(v)[:120])
            walk(v, path + "/" + k)
walk(p)
e = c.execute("select payload_json from decision_evidence where decision_id=?", (rid,)).fetchone()
if e: walk(json.loads(e[0]), "EVID")
print(c.execute("select captured_at, regime, substr(payload_json,1,200) from regime_snapshots limit 2").fetchall())
