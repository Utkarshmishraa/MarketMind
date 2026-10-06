import json,glob,collections
D="/opt/marketmind/mia/replay_lab/data/minute_history/minute"
c=collections.Counter(); ex=[]
for f in glob.glob(D+"/*.json"):
    j=json.load(open(f))
    if j["kind"]!="STOCK": continue
    prev=None
    for r in j["candles"]:
        if r[5]==0:
            c["zerovol"]+=1
            flat=r[1]==r[2]==r[3]==r[4]; c["flat"]+= flat
            c["open_eq_prev_close"]+= (prev is not None and r[1]==prev)
            if r[0][11:16]=="09:15": c["at_0915"]+=1
            if not flat and len(ex)<5: ex.append((j["symbol"],r))
        prev=r[4]
print(dict(c),ex)
