import json,os,sqlite3
root="/opt/marketmind/mia/replay_lab/data"
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
p=f"{root}/backtest/options_minute/BANKBARODA26OCT237.5CE.json"
d=json.load(open(p)); print({k:d[k] for k in d if k!="candles"},len(d["candles"]))
for x in d["candles"]:
    if x[0].startswith("2026-10-05T09:4") or x[0].startswith("2026-10-05T09:3"): print(x)
tot=cov=0;un=[]
for sid,payload in c.execute("select idea_id,payload_json from ideas where kind='OPTION'"):
    ts=(json.loads(payload).get("contract") or {}).get("tradingsymbol")
    if not ts: continue
    tot+=1
    ok=any(os.path.exists(f"{root}/{sub}/{ts}.json") for sub in ("backtest/options_minute",)) 
    cov+=ok
    if not ok: un.append(ts)
print("option ideas",tot,"with 1m option bars stored",cov,"missing sample",un[:5])
# underlying minute coverage
miss=0;n=0
for (s,) in c.execute("select distinct symbol from ideas where mode='LIVE'"):
    n+=1; 
    if not os.path.exists(f"{root}/minute_history/minute/{s}.json"): miss+=1
print("idea symbols",n,"without minute_history",miss)
