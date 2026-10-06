import sqlite3,json
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
o=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
for r in o.execute("select session,symbol,side,status,score,substr(row_json,1,900) from picks_rows limit 2"): print(r)
for r in o.execute("select event_id,event,substr(detail,1,300) from picks_events limit 2"): print(r)
S="/var/lib/mia/insight-data/snapshots.db"
s=sqlite3.connect(f"file:{S}?mode=ro",uri=True)
for (n,) in s.execute("select name from sqlite_master where type='table'"):
    print(n,s.execute(f'select count(*) from "{n}"').fetchone(), [x[1] for x in s.execute(f'pragma table_info("{n}")')][:12])
