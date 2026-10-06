import json,gzip,sys
sym=sys.argv[1]; day=sys.argv[2]; lo=sys.argv[3]; hi=sys.argv[4]
D="/opt/marketmind/mia/replay_lab/data"
def show(name,rows): print(name,[ (r[0][11:16],r[1],r[2],r[3],r[4],r[5]) for r in rows if r[0][:10]==day and lo<=r[0][11:16]<=hi])
try: show("backtest/minute",json.load(gzip.open(f"{D}/backtest/minute/{sym}/{day[:4]}.json.gz","rt"))["candles"])
except Exception as e: print("bt x",e)
for p in ("minute_history/minute","universe/minute"):
    try: show(p,json.load(open(f"{D}/{p}/{sym}.json"))["candles"])
    except Exception as e: print(p,"x",e)
