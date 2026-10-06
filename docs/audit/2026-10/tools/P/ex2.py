import sqlite3,json,sys
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
rows=c.execute("select decision_id,payload_json from decision_evidence where length(payload_json)>50000 order by created_at desc limit 1").fetchall()
ev=json.loads(rows[0][1]); a=ev["analysis"]
for k in ("underlying_candles",):
    for tf,v in a[k].items():
        print(tf,type(v), (len(v) if hasattr(v,'__len__') else v), (v[0] if isinstance(v,list) and v else (list(v.keys()) if isinstance(v,dict) else None)))
print(a["technical"])
print(a["broader_context"].keys() if isinstance(a["broader_context"],dict) else a["broader_context"])
print(json.dumps(a["insight_option_evidence"])[:800])
print(json.dumps(a["forecast"])[:1500])
print(ev["provider_agreement"], ev["observations"][:1])
