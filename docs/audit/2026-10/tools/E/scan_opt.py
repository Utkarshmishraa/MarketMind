import json,glob,os,collections,math,datetime as dt
D="/opt/marketmind/mia/replay_lab/data"
for sub in ("universe/options_minute","backtest/options_minute"):
    files=sorted(glob.glob(f"{D}/{sub}/*.json")); tot=collections.Counter(); late=collections.Counter(); ex=collections.defaultdict(list); hours=collections.Counter()
    for f in files:
        try: j=json.load(open(f))
        except Exception as e: tot["unreadable"]+=1; continue
        tot["files"]+=1; pts=None
        for r in j["candles"]:
            tot["bars"]+=1; ts,o,h,l,c,v=r[:6]; hh=ts[11:16]; hours[hh[:2]]+=1
            if min(o,h,l,c)<=0: tot["nonpos"]+=1; ex["nonpos"].append((os.path.basename(f),ts,o,h,l,c,v))
            if h<max(o,c)-1e-9 or l>min(o,c)+1e-9: tot["ohlc_bad"]+=1; ex["ohlc"].append((os.path.basename(f),ts,o,h,l,c))
            if hh>="15:30": tot["bars_1530plus"]+=1
            if hh<"09:15": tot["bars_pre0915"]+=1
            if pts and ts<=pts: tot["nonmono_dup"]+=1
            pts=ts
            if len(r)>6 and r[6] is not None and r[6]<0: tot["neg_oi"]+=1
    print(sub,dict(tot),"hour hist",sorted(hours.items()))
    for k,v in ex.items(): print("  ",k,len(v),v[:5])
