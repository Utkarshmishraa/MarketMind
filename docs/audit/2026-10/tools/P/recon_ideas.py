"""P: try to reproduce the stored 'reasons' / levels of 4 ideas from stored daily bars + ideas.yaml (read-only)."""
import sqlite3,json,sys
from datetime import datetime,date
sys.path.insert(0,"/opt/marketmind/mia")
from orchestrator.ideas.series import Bar,IST
from orchestrator.ideas import equity,options
from orchestrator.ideas.params import load_params
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True); c.row_factory=sqlite3.Row
params=load_params(); print("current ideas.yaml config_version",params["config_version"])
def bars(sym,upto):
    rows=c.execute("select * from idea_daily_bars where symbol=? and session<=? order by session",(sym,upto)).fetchall()
    return [Bar(datetime.combine(date.fromisoformat(r["session"]),datetime.min.time(),IST),r["open"],r["high"],r["low"],r["close"],r["volume"]) for r in rows]
print("daily bars session range",c.execute("select min(session),max(session),count(distinct symbol) from idea_daily_bars").fetchone()[:])
for sym,prev in (("AARTIPHARM","2026-09-22"),("BANKBARODA","2026-10-01"),("360ONE","2026-09-25"),("BEL","2026-10-01")):
    b=bars(sym,prev); 
    if not b: print(sym,"NO DAILY BARS"); continue
    ctx=equity.daily_contexts(sym,b)[-1]
    print("\n",sym,"prev session",ctx.session,"bars",len(b),"H",ctx.high,"L",ctx.low,"C",ctx.close,"hh20",ctx.hh20,"ema20 %.2f ema50 %.2f ema9 %.2f"%(ctx.ema20,ctx.ema50,ctx.ema9),"rsi %.1f"%ctx.rsi,"atr %.2f"%ctx.atr,"macd_hist %.3f"%ctx.macd_hist,"volratio",ctx.volume_ratio)
    if sym=="AARTIPHARM":
        s=equity.find_setups(ctx,params); print(" setups",[(x.family,x.side,x.trigger,x.score,x.reasons) for x in s])
        lv=equity.flash_levels("BUY",910.41,ctx,params); print(" flash_levels(entry 910.41) =",lv,"stored stop 851.65 target 939.8")
    if sym=="360ONE": print(" option_bias",options.option_bias(ctx))
