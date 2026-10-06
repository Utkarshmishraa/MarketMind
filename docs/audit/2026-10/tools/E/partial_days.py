import json,gzip,glob,os,collections
D="/opt/marketmind/mia/replay_lab/data"
c=collections.defaultdict(collections.Counter); ex={}
for sd in sorted(glob.glob(D+"/backtest/minute/*/")):
    sym=os.path.basename(sd.rstrip("/")); n=collections.Counter(); first={}; last={}
    for f in glob.glob(sd+"*.json.gz"):
        for r in json.load(gzip.open(f,"rt"))["candles"]:
            d=r[0][:10]; n[d]+=1; first.setdefault(d,r[0][11:16]); last[d]=r[0][11:16]; first[d]=min(first[d],r[0][11:16])
    for d,k in n.items():
        if k<370: c[d][k]+=1; ex.setdefault((d,k),(sym,first[d],last[d]))
for d in sorted(c): print(d,dict(c[d]), [ex[(d,k)] for k in c[d]][:2])
meta=json.load(open(D+"/backtest/minute/ABB/meta.json")); print(meta)
