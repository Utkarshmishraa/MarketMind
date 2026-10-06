import sqlite3,json
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
o=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
for r in o.execute("select observed_at,received_at,status,upstream_source,instrument,substr(payload_json,1,300) from observations where source='ZERODHA' order by (julianday(received_at)-julianday(observed_at)) desc limit 3"): print(r)
print(o.execute("select count(*),sum((julianday(received_at)-julianday(observed_at))*86400>3600),sum(observed_at<'2000') from observations where source='ZERODHA'").fetchone())
print([tuple(x) for x in o.execute("select status,count(*) from observations group by 1")])
# decisions: decision created_at vs observation freshness
print(o.execute("select count(*) from decisions d where json_extract(payload_json,'$.provider_agreement') is not null").fetchone())
print("agree true count",o.execute("select count(*) from decision_evidence where json_extract(payload_json,'$.provider_agreement')=1").fetchone())
