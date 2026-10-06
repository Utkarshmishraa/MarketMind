"""Agent J probe: structure of the backtest artefacts (read-only)."""
import json, sys, collections, sqlite3
D = "/opt/marketmind/mia/replay_lab/data/backtest"
rows = [json.loads(l) for l in open(f"{D}/trades.jsonl")]
keys = collections.Counter(k for r in rows for k in r)
print("rows", len(rows)); print("keys", dict(keys))
print("layer|interval", collections.Counter(f"{r['layer']}|{r['interval']}" for r in rows))
print("family", collections.Counter((r['layer'], r['family'], r['side']) for r in rows))
print("outcome", collections.Counter(r['outcome'] for r in rows))
s = sorted({r['session'] for r in rows}); print("sessions", len(s), s[0], s[-1])
st = json.load(open(f"{D}/stats.json"))
print("stats keys", list(st.keys()))
for k in ("schema","generated_at","config_version","holdout_fraction","split","layers"):
    print(k, json.dumps(st.get(k))[:1500])
for k in st:
    if k not in ("universe","regime","symbols","layers","split"): print("meta", k, json.dumps(st[k])[:400])
print("gate_report", open(f"{D}/gate_report.json").read())
c = sqlite3.connect(f"file:{D}/gate.sqlite3?mode=ro", uri=True)
for (n, sql) in c.execute("select name, sql from sqlite_master where type='table'"):
    cnt = c.execute(f"select count(*) from {n}").fetchone()[0]; print("TABLE", n, cnt, sql[:300])
