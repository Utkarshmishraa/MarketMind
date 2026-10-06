import json,gzip,glob,os,collections,datetime as dt
D="/opt/marketmind/mia/replay_lab/data"
tot=collections.Counter(); gaps=[]; jumps=[]; overlap=[]; nonpos=[]; zerovolmove=[]
cal=json.load(open("/mnt/d/Projects/MarketMind/mia/config/market_calendar.json"))
for sd in sorted(glob.glob(D+"/backtest/day/*/")):
    sym=os.path.basename(sd.rstrip("/")); own={}
    for f in glob.glob(sd+"*.json.gz"):
        for r in json.load(gzip.open(f,"rt"))["candles"]: own[r[0]]=r
    ex={}
    p=f"{D}/universe/day/{sym}.json"
    if os.path.exists(p):
        for r in json.load(open(p))["candles"]: ex[r[0]]=r
    for k in set(own)&set(ex):
        a,b=own[k],ex[k]
        if abs(a[4]-b[4])/max(b[4],1e-9)>0.002: overlap.append((sym,k,a[4],b[4]))
        tot["overlap_days"]+=1
    m={**ex,**own}; rows=[m[k] for k in sorted(m)]
    tot["syms"]+=1; tot["bars"]+=len(rows)
    prev=None
    for r in rows:
        if min(r[1:5])<=0: tot["nonpos"]+=1; nonpos.append((sym,r[0],r[1:6])); 
        if prev:
            d0=dt.date.fromisoformat(prev[0][:10]); d1=dt.date.fromisoformat(r[0][:10]); gap=(d1-d0).days
            if gap>10: gaps.append((sym,prev[0][:10],r[0][:10],gap))
            if prev[4]>0 and r[4]>0 and abs(r[4]/prev[4]-1)>0.25: jumps.append((sym,r[0][:10],prev[4],r[4],round((r[4]/prev[4]-1)*100,1)))
        prev=r
    # recent (2026) only jump count
print(dict(tot),"gaps>10d:",len(gaps),"jumps>25%:",len(jumps),"overlap_close_diff>0.2%:",len(overlap))
print("nonpos syms",sorted({x[0] for x in nonpos}),nonpos[:3])
print("gap sample",gaps[:15]); 
print("jumps in 2026:",[j for j in jumps if j[1]>="2026-01-01"][:40])
print("jumps by year",collections.Counter(j[1][:4] for j in jumps))
print("overlap sample",overlap[:10])
