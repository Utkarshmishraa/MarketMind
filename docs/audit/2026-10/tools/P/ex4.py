import sqlite3,json,sys
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True); c.row_factory=sqlite3.Row
def show(title,idea_id):
    r=c.execute("select * from ideas where idea_id=?",(idea_id,)).fetchone()
    p=json.loads(r["payload_json"]); print("\n#####",title,idea_id,r["family"],r["status"],r["symbol"],r["opened_session"])
    print("IDEA payload keys:",list(p.keys())); 
    print(json.dumps({k:p[k] for k in p if k not in("realised_legs","exit_state")},default=str)[:1500])
    for e in c.execute("select * from idea_events where idea_id=? order by at",(idea_id,)):
        d=json.loads(e["detail_json"])
        print(" EVENT",e["type"],e["at"],e["price"],"bar",e["bar_time"],"det",e["detected_at"]," msg:",e["message"][:160])
        print("   detail keys",list(d.keys()))
        if e["type"] in("IDEA","NEW_IDEA","ACTIVATED","WATCHLIST"): print("   DETAIL",json.dumps(d,default=str)[:2200])
    for i in c.execute("select event_id,category,status,payload_json,decision_snapshot,history_json from notification_inbox where json_extract(payload_json,'$.idea_id')=? limit 3",(idea_id,)):
        print(" INBOX",i["event_id"],i["category"],i["status"],"payload keys",list(json.loads(i["payload_json"]).keys()),"snap",i["decision_snapshot"],"hist",i["history_json"][:300])
import sys
ids={}
q=lambda sql: c.execute(sql).fetchone()[0]
ids["staged option activated->target"]=q("select idea_id from ideas where family='STAGED_BREAKOUT' and status='CLOSED' order by updated_at limit 1 offset 5")
ids["staged expired watchlist"]=q("select idea_id from ideas where family='STAGED_BREAKDOWN' and status='EXPIRED' limit 1")
ids["equity breakout closed"]=q("select idea_id from ideas where family='BREAKOUT' and status='CLOSED' order by updated_at desc limit 1")
ids["intraday breakdown option"]=q("select idea_id from ideas where family='INTRADAY_BREAKDOWN' and status='CLOSED' order by updated_at desc limit 1")
for t,i in ids.items(): show(t,i)
r=c.execute("select event_id,payload_json from notification_inbox where category='INDEX_PLAN'").fetchone()
print("\n##### INDEX_PLAN",r["event_id"],r["payload_json"][:2500])
r=c.execute("select event_id,payload_json,decision_note,history_json from notification_inbox where status='APPROVED'").fetchone()
print("\n##### APPROVED personal",r["event_id"],r["payload_json"][:1500],r["history_json"][:600])
