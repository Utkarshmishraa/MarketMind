import json,glob,collections,datetime as dt,sys
d=sys.argv[1]
miss=collections.defaultdict(collections.Counter)  # day -> minute-of-day missing -> count symbols
ex={}
for f in sorted(glob.glob(d+"/*.json")):
    j=json.load(open(f)); 
    if j["kind"]!="STOCK": continue
    by=collections.defaultdict(set)
    for r in j["candles"]:
        t=dt.datetime.strptime(r[0],"%Y-%m-%dT%H:%M:%S%z"); by[t.date()].add(t.strftime("%H:%M"))
    for day,s in by.items():
        for m in range(375):
            hh=(9*60+15+m); k="%02d:%02d"%(hh//60,hh%60)
            if k not in s: miss[day][k]+=1
for day in sorted(miss)[:3]+sorted(miss)[-3:]:
    ks=sorted(miss[day]); print(day,len(ks),"distinct missing minutes; first",ks[:3],"last",ks[-3:], "counts", miss[day][ks[0]])
# summarize across days: which minute ranges
agg=collections.Counter()
for day in miss:
    for k,v in miss[day].items(): agg[k]+=v
ks=sorted(agg); print("agg distinct",len(ks),ks[:5],ks[-5:])
# per symbol-day gaps excluding the structural 15 
import itertools
