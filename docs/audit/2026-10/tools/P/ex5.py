import sqlite3,json
T="/opt/marketmind/mia/trade_tracker/data/tracker.sqlite3"
c=sqlite3.connect(f"file:{T}?mode=ro",uri=True); c.row_factory=sqlite3.Row
r=c.execute("select * from personal_positions order by id desc limit 1").fetchone()
print({k:str(r[k])[:1500] for k in r.keys()})
r=c.execute("select * from personal_events order by at desc limit 1").fetchone(); print({k:str(r[k])[:700] for k in r.keys()})
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
o=sqlite3.connect(f"file:{O}?mode=ro",uri=True); o.row_factory=sqlite3.Row
r=o.execute("select * from notification_inbox where status='APPROVED'").fetchone()
print({k:str(r[k])[:900] for k in r.keys()})
print("mixed time formats sample")
for q in ("select created_at from decisions limit 1","select observed_at,received_at from observations limit 1","select at from idea_events limit 1","select received_at,event_at from notification_inbox limit 1","select timestamp from operational_events limit 1"): print(q,tuple(o.execute(q).fetchone()))
print("obs lag", [tuple(x) for x in o.execute("select source,avg((julianday(received_at)-julianday(observed_at))*86400),max((julianday(received_at)-julianday(observed_at))*86400),count(*) from observations group by 1")])
