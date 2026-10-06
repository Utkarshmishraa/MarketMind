import sqlite3,json,sys,collections
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True); c.row_factory=sqlite3.Row
def keys(d,depth=0,pre=""):
    out=[]
    if isinstance(d,dict):
        for k,v in d.items():
            out.append(pre+k)
            if depth<2: out+=keys(v,depth+1,pre+k+".")
    return out
print("== decisions by token/ time range")
for r in c.execute("select decision,count(*),min(created_at),max(created_at) from decisions group by 1"): print(tuple(r))
r=c.execute("select * from decisions order by id desc limit 1").fetchone()
print("== sample decision id",r["id"])
d=json.loads(r["payload_json"]); print(json.dumps(d,indent=1)[:3500])
e=c.execute("select payload_json from decision_evidence where decision_id=?",(d["decision_id"],)).fetchone()
print("== evidence keys", list(json.loads(e[0]).keys()) if e else None)
if e:
    ev=json.loads(e[0]); print(keys(ev)[:150]); print(len(e[0]))
print("== evidence missing:", c.execute("select count(*) from decisions d left join decision_evidence e on e.decision_id=json_extract(d.payload_json,'$.decision_id') where e.decision_id is null").fetchone()[0])
print("== cfg snapshots")
for r in c.execute("select snapshot_id,session_date,captured_at,sha256,kind,length(files_json) from config_snapshots"): print(tuple(r))
print("== decisions per config_version")
for r in c.execute("select json_extract(payload_json,'$.configuration_version'),json_extract(payload_json,'$.methodology_version'),min(created_at),max(created_at),count(*) from decisions group by 1,2"): print(tuple(r))
