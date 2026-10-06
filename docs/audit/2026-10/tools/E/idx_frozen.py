import json,glob,collections
D="/opt/marketmind/mia/replay_lab/data/minute_history/minute"
res={}
big=[]
for f in sorted(glob.glob(D+"/*.json")):
    j=json.load(open(f))
    if j["kind"]!="INDEX": continue
    fl=0; days=collections.defaultdict(list)
    for r in j["candles"]:
        d=r[0][:10]
        if d>="2026-08-03" and "15:15"<=r[0][11:16]<="15:28" and r[1]==r[2]==r[3]==r[4]: fl+=1
        days[d].append(r)
        if d>="2026-08-03" and r[0][11:16]=="15:29":
            prev=[x for x in days[d] if x[0][11:16]=="15:28"]
            if prev and prev[0][4]>0:
                mv=(r[4]/prev[0][4]-1)*100
                big.append((abs(mv),j["symbol"],d,round(mv,3)))
    res[j["symbol"]]=fl
print("frozen 15:15-15:28 flat bars by index (45 sessions x 14 = 630 max):",res)
big.sort(reverse=True)
import statistics
nifty=[b for b in big if b[1]=="NIFTY 50"]
print("NIFTY 50 15:29 bar close vs 15:28 close: median abs %",round(statistics.median(b[0] for b in nifty),3),"max",nifty[0],"n",len(nifty))
print("all indices median abs 15:29 move",round(statistics.median(b[0] for b in big),3),"top",big[:3])
