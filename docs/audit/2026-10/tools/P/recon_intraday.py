import json,glob,os
from datetime import datetime,timezone,timedelta
root="/opt/marketmind/mia/replay_lab/data"
p=f"{root}/minute_history/minute/BANKBARODA.json"
d=json.load(open(p)); print({k:d[k] for k in d if k!="candles"}, "n",len(d["candles"]), d["candles"][0], d["candles"][-1])
c=d["candles"]
def ts(x): return x[0] if isinstance(x,list) else x.get("ts") or x.get("time") or x.get("date")
day=[x for x in c if str(ts(x)).startswith("2026-10-05")]
print("5 Oct bars",len(day), day[0] if day else None)
# VWAP using typical price volume weighted until 09:45 (bars opening <09:45 -> closed at 09:45)
import re
def fields(x):
    if isinstance(x,list): return x
    return [x.get(k) for k in ("ts","open","high","low","close","volume")]
num=0;den=0;hi=None
for x in day:
    t,o,h,l,cl,v=fields(x)[:6]
    hhmm=str(t)[11:16]
    if hhmm<"09:15" : continue
    if hhmm>="09:45": break
    tp=(h+l+cl)/3; num+=tp*v; den+=v
print("VWAP(typical) through 09:44 bar = %.2f stored reason 235.92"%(num/den))
num=0;den=0
for x in day:
    t,o,h,l,cl,v=fields(x)[:6]; hhmm=str(t)[11:16]
    if hhmm<"09:15": continue
    if hhmm>="09:45": break
    num+=cl*v; den+=v
print("VWAP(close) = %.2f"%(num/den))
for x in day:
    t=str(fields(x)[0])
    if t[11:16] in ("09:44","09:45","09:46"): print(x)
# option bars?
print(glob.glob(root+"/**/*BANKBARODA26OCT237.5CE*",recursive=True)[:3])
print(os.listdir(root+"/history")[:10], os.listdir(root+"/universe")[:10], os.listdir(root+"/backtest")[:10])
