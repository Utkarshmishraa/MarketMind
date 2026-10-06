import json,gzip,glob,os,collections,math,sys,datetime as dt
D="/opt/marketmind/mia/replay_lab/data/backtest"
iv=sys.argv[1]; jump_thr=float(sys.argv[2]) if len(sys.argv)>2 else 0.2
exp=375 if iv=="minute" else (75 if iv=="5minute" else None)
tot=collections.Counter(); bad=collections.defaultdict(list); daycnt=collections.defaultdict(collections.Counter)
for sd in sorted(glob.glob(f"{D}/{iv}/*/")):
    sym=os.path.basename(sd.rstrip("/")); rows=[]
    for f in sorted(glob.glob(sd+"*.json.gz")):
        try: rows+=json.load(gzip.open(f,"rt"))["candles"]
        except Exception as e: bad["unreadable"].append((sym,f,str(e)[:60]))
    tot["syms"]+=1; tot["bars"]+=len(rows); prev=None; pts=None; perday=collections.Counter()
    for r in rows:
        ts,o,h,l,c,v=r[:6]
        if None in (o,h,l,c,v) or any(isinstance(x,float) and not math.isfinite(x) for x in (o,h,l,c)): tot["null"]+=1; bad["null"].append((sym,ts)); continue
        if min(o,h,l,c)<=0: tot["nonpos"]+=1; bad["nonpos"].append((sym,ts,o,h,l,c,v))
        if h<max(o,c)-1e-9 or l>min(o,c)+1e-9: tot["ohlc_bad"]+=1; bad["ohlc"].append((sym,ts,o,h,l,c))
        if v<0: tot["negvol"]+=1
        if pts is not None:
            if ts==pts: tot["dup"]+=1; bad["dup"].append((sym,ts))
            elif ts<pts: tot["nonmono"]+=1; bad["nonmono"].append((sym,ts))
        pts=ts
        if prev and c>0 and prev>0 and iv=="day" and abs(c/prev-1)>jump_thr: tot["jump"]+=1; bad["jump"].append((sym,ts,prev,c,round((c/prev-1)*100,1)))
        if prev and c>0 and prev>0 and iv!="day" and ts[:10]==pts[:10] and abs(c/prev-1)>0.08: tot["jump_intraday>8%"]+=1; bad["jumpi"].append((sym,ts,prev,c))
        prev=c; perday[ts[:10]]+=1
    if exp:
        for d,n in perday.items(): daycnt[d][n]+=1
print(iv,dict(tot))
for k,v in bad.items(): print(" ",k,len(v)); [print("    ",x) for x in v[:25]]
if exp:
    agg=collections.Counter()
    for d,cn in daycnt.items():
        for n,k in cn.items(): agg[n]+=k
    print("bars-per-sym-day distribution (top)",agg.most_common(12))
