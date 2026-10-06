import sqlite3,json
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True); c.row_factory=sqlite3.Row
print("ideas by mode/family/status")
for r in c.execute("select mode,family,status,count(*),min(opened_session),max(opened_session) from ideas group by 1,2,3"): print(tuple(r))
print("events by type/mode")
for r in c.execute("select mode,type,count(*),sum(detected_at is null),sum(bar_time is null) from idea_events group by 1,2"): print(tuple(r))
print("inbox status"); 
for r in c.execute("select source,category,status,count(*),sum(decision_snapshot is not null) from notification_inbox group by 1,2,3"): print(tuple(r))
print("engine_signals")
for r in c.execute("select * from engine_signals"): print({k:(str(r[k])[:900]) for k in r.keys()})
print("scans");
for r in c.execute("select scan_id,created_at,as_of,mode,config_version,length(payload_json) from idea_scans"): print(tuple(r))
print("outcomes",c.execute("select count(*) from idea_outcomes").fetchone()[0])
print("operational events top")
for r in c.execute("select service,event,count(*) from operational_events group by 1,2 order by 3 desc limit 15"): print(tuple(r))
print(c.execute("select min(timestamp),max(timestamp) from operational_events").fetchone()[:])
print("ai",[dict(r) for r in c.execute("select decision_id,status,model_used,error_code,substr(request_json,1,600) rq,substr(result_json,1,500) rs from ai_validations")])
