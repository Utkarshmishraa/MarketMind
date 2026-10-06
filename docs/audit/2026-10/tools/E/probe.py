import json,gzip,sys,glob
sym=sys.argv[1]; pre=sys.argv[2:]
D="/opt/marketmind/mia/replay_lab/data"
def bt(sym,iv,year):
    try: return json.load(gzip.open(f"{D}/backtest/{iv}/{sym}/{year}.json.gz","rt"))["candles"]
    except Exception as e: return []
for p in pre:
    print("backtest/day",[r for r in bt(sym,"day",p[:4]) if r[0].startswith(p)][:6])
for src in ("universe/day","minute_history/day"):
    try:
        j=json.load(open(f"{D}/{src}/{sym}.json")); print(src,[r for r in j["candles"] if any(r[0].startswith(p) for p in pre)][:6])
    except Exception as e: print(src,"x",e)
j=json.load(open(f"{D}/minute_history/minute/{sym}.json")); 
for p in pre:
    b=[r for r in j["candles"] if r[0].startswith(p)]
    if b: print("minute",p,"first",b[0],"last",b[-1],"n",len(b))
