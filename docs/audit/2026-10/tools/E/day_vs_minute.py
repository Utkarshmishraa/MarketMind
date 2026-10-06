import json,glob,os,collections,statistics as st,datetime as dt
D="/opt/marketmind/mia/replay_lab/data"
rows=[]
for f in sorted(glob.glob(D+"/minute_history/minute/*.json")):
    j=json.load(open(f))
    if j["kind"]!="STOCK": continue
    dp=D+"/universe/day/"+os.path.basename(f)
    if not os.path.exists(dp): continue
    day={r[0][:10]:r for r in json.load(open(dp))["candles"]}
    by=collections.defaultdict(list)
    for r in j["candles"]: by[r[0][:10]].append(r)
    for d,b in by.items():
        if d not in day: rows.append((j["symbol"],d,"NO_DAY")); continue
        x=day[d]; last=b[-1][4]; first=b[0][1]
        rows.append((j["symbol"],d,(x[4]-last)/last*100,(x[1]-first)/first*100,(x[2]-max(r[2] for r in b))/x[2]*100,(x[3]-min(r[3] for r in b))/x[3]*100,(x[5]-sum(r[5] for r in b))/x[5]*100))
def summ(name,sel):
    r=[x for x in rows if len(x)>3 and sel(x[1])]
    if not r: print(name,"none");return
    for i,l in ((2,"close_vs_last1m%"),(3,"open_vs_first1m%"),(4,"dayhigh_vs_max1mhigh%"),(5,"daylow_vs_min1mlow%"),(6,"dayvol_vs_sum1mvol%")):
        v=[abs(x[i]) for x in r]; v.sort()
        print(f"{name} n={len(r)} {l}: median_abs={st.median(v):.4f} p95={v[int(.95*len(v))]:.4f} max={v[-1]:.3f} share>0.1%={sum(a>0.1 for a in v)/len(v):.3f}")
summ("PRE-CAS (Jul)",lambda d:d<"2026-08-03"); summ("POST-CAS",lambda d:d>="2026-08-03")
print("no day row:",sum(1 for x in rows if x[2]=="NO_DAY"))
# worst
r=[x for x in rows if len(x)>3 and x[1]>="2026-08-03"]; r.sort(key=lambda x:-abs(x[2])); print(r[:5])
r=[x for x in rows if len(x)>3 and x[1]<"2026-08-03"]; r.sort(key=lambda x:-abs(x[2])); print(r[:5])
for name,sel in (("PRE",lambda d:d<"2026-08-03"),("POST",lambda d:d>="2026-08-03")):
    r=[abs(x[2]) for x in rows if len(x)>3 and sel(x[1])]
    print(name,"pdc_mismatch share >0.3%:",round(sum(a>0.3 for a in r)/len(r),4),">1%:",round(sum(a>1 for a in r)/len(r),4),"n",len(r))
