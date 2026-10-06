import json,os,sqlite3
root="/opt/marketmind/mia/replay_lab/data"
O="/opt/marketmind/mia/orchestrator/data/orchestrator.sqlite3"
c=sqlite3.connect(f"file:{O}?mode=ro",uri=True)
print(sorted(os.listdir(root+"/universe/15minute"))[:3], len(os.listdir(root+"/universe/15minute")))
for sub in ("universe/15minute","universe/5minute","universe/minute","minute_history/minute"):
    print(sub,len(os.listdir(f"{root}/{sub}")) if os.path.isdir(f"{root}/{sub}") else None)
tot=ok=0;miss=[]
for sym,ses in c.execute("select symbol,opened_session from ideas where kind='EQUITY' and mode='LIVE' and family in ('BREAKOUT','PULLBACK','INTRADAY_BREAKDOWN','INTRADAY_BREAKOUT')"):
    tot+=1
    cand=[f"{root}/universe/15minute/{sym}.json",f"{root}/universe/15minute/{sym}_15minute.json"]
    f=next((x for x in cand if os.path.exists(x)),None)
    if f: ok+=1
    else: miss.append(sym)
print("equity ideas",tot,"with stored 15m bars",ok,miss[:5])
