import json,sqlite3,sys
from datetime import datetime,date
sys.path.insert(0,"/opt/marketmind/mia")
from orchestrator.ideas.series import Bar,IST
from orchestrator.ideas import equity
from orchestrator.ideas.params import load_params
root="/opt/marketmind/mia/replay_lab/data"
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True); c.row_factory=sqlite3.Row
params=load_params()
rows=c.execute("select * from idea_daily_bars where symbol='AARTIPHARM' and session<='2026-09-22' order by session").fetchall()
daily=[Bar(datetime.combine(date.fromisoformat(r["session"]),datetime.min.time(),IST),r["open"],r["high"],r["low"],r["close"],r["volume"]) for r in rows]
ctx=equity.daily_contexts("AARTIPHARM",daily)[-1]
setup=equity.find_setups(ctx,params)[0]
d=json.load(open(f"{root}/universe/15minute/AARTIPHARM.json"))
print({k:d[k] for k in d if k!="candles"})
bars=[Bar(datetime.strptime(x[0],"%Y-%m-%dT%H:%M:%S%z"),*x[1:6]) for x in d["candles"] if x[0].startswith("2026-09-23")]
print(len(bars),bars[0])
t=equity.find_trigger(setup,bars,params,15)
print(t if isinstance(t,str) or t is None else (t.entry if hasattr(t,"entry") else t), getattr(t,"pace",None), getattr(t,"bar",None))
