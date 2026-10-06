import json,glob,os,collections,datetime as dt,math,sys
D="/opt/marketmind/mia/replay_lab/data"
dirs=sys.argv[1:] or ["universe/day","history/day","minute_history/day","backtest/day"]
for sub in dirs:
    files=sorted(glob.glob(f"{D}/{sub}/*.json")); tot=collections.Counter(); bad=collections.defaultdict(list)
    for f in files:
        try: j=json.load(open(f))
        except Exception as e: bad["unreadable"].append((f,str(e))); continue
        c=j["candles"] if isinstance(j,dict) else j
        tot["files"]+=1; tot["bars"]+=len(c); prev=None; pt=None
        sym=os.path.basename(f)[:-5]
        for r in c:
            ts,o,h,l,cl,v=r[:6]
            if any(x is None or (isinstance(x,float) and not math.isfinite(x)) for x in (o,h,l,cl,v)): tot["null_nan"]+=1; bad["null_nan"].append((sym,ts)); continue
            if cl<=0 or o<=0 or h<=0 or l<=0: tot["nonpos"]+=1; bad["nonpos"].append((sym,ts,o,h,l,cl,v))
            if h<max(o,cl)-1e-9 or l>min(o,cl)+1e-9: tot["ohlc_bad"]+=1; bad["ohlc"].append((sym,ts,o,h,l,cl))
            if v<0: tot["negvol"]+=1
            if v==0 and "day" in sub: tot["zero_vol_day"]+=1; bad["zerovol"].append((sym,ts,o,h,l,cl))
            if pt is not None:
                if ts==pt: tot["dup"]+=1
                elif ts<pt: tot["nonmono"]+=1
            if prev and prev>0 and cl>0:
                chg=cl/prev-1
                if abs(chg)>0.2 and "day" in sub: tot["jump>20%"]+=1; bad["jump"].append((sym,ts,prev,cl,round(chg*100,1)))
            prev=cl; pt=ts
    print("==",sub,dict(tot))
    for k,v in bad.items():
        print("  ",k,len(v)); [print("     ",x) for x in v[:15]]
