import json,glob,collections,datetime as dt
D="/opt/marketmind/mia/replay_lab/data/minute_history/minute"
miss=0; sd=0; sd_gap=0; idx_flat=0; idx_bars=0; stock_flat=0; stock_bars=0; per_sym=collections.Counter(); worst=[]
for f in glob.glob(D+"/*.json"):
    j=json.load(open(f)); by=collections.defaultdict(set); 
    for r in j["candles"]:
        by[r[0][:10]].add(r[0][11:16])
        if j["kind"]=="INDEX":
            idx_bars+=1
            if r[1]==r[2]==r[3]==r[4]: idx_flat+=1
        else:
            stock_bars+=1
            if r[1]==r[2]==r[3]==r[4]: stock_flat+=1
    for d,s in by.items():
        post=d>="2026-08-03" and j["kind"]=="STOCK"
        lastmin=14*60+14 if post else 15*60+29
        exp=[ "%02d:%02d"%((9*60+15+m)//60,(9*60+15+m)%60) for m in range(0,lastmin-(9*60+15)+1)]
        n=len([e for e in exp if e not in s]); sd+=1
        if n: sd_gap+=1; miss+=n; per_sym[j["symbol"]]+=n; worst.append((n,j["symbol"],d))
print("non-structural missing minutes",miss,"over sym-days",sd,"with gap",sd_gap,"=",round(100*sd_gap/sd,2),"%; missing share of expected minutes",round(100*miss/(sd*370),3),"%")
print("top symbols",per_sym.most_common(8)); worst.sort(reverse=True); print("worst",worst[:8])
print("index flat bars",idx_flat,"of",idx_bars,"; stock flat bars",stock_flat,"of",stock_bars,round(100*stock_flat/stock_bars,2),"%")
