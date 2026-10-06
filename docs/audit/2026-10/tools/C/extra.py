"""Agent C extras: native Kite 5m vs aggregated 1m (NIFTY_50), live-vs-replay EMA200 seeding on 15m at the production history length."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import oracle as O
from datetime import timedelta
DATA = Path("/opt/marketmind/mia/replay_lab/data")
def L(p):
    d = json.loads(p.read_text()); return [(O.parse_ts(r[0]), *map(float, r[1:6])) for r in d["candles"]]
one = L(DATA/"minute_history/minute/NIFTY_50.json")
nat = {r[0]: r[1:] for r in L(DATA/"history/NIFTY_50_5minute.json")}
agg = {r[0]: r[1:6] for r in O.aggregate(one, 5)}
common = [k for k in nat if k in agg]
bad = sum(1 for k in common if any(abs(a-b) > 1e-9 for a, b in zip(nat[k][:4], agg[k][:4])))
print(f"NIFTY_50 native 5minute: native={len(nat)} agg={len(agg)} common={len(common)} only_native={len(set(nat)-set(agg))} only_agg={len(set(agg)-set(nat))} OHLC mismatches={bad}")
nat15 = {r[0]: r[1:] for r in L(DATA/"history/NIFTY_50_15minute.json")}
agg15 = {r[0]: r[1:6] for r in O.aggregate(one, 15)}
c15 = [k for k in nat15 if k in agg15]
print(f"NIFTY_50 native 15minute: common={len(c15)} OHLC mismatches={sum(1 for k in c15 if any(abs(a-b)>1e-9 for a,b in zip(nat15[k][:4], agg15[k][:4])))}")
# live (24+margin sessions of history) vs replay (all sessions) EMA200 on 15m: seed residual
r15 = O.aggregate(one, 15); c = [r[4] for r in r15]
full = O.ema_sma_seed(c, 200)
for sessions in (24, 28, 32, 40):
    n = sessions * 25
    errs = [abs(O.ema_sma_seed(c[t-n+1:t+1], 200)[-1] - full[t]) for t in range(max(n, 900), len(c), 5)]
    print(f"15m EMA200 seeded from {sessions} sessions ({n} bars) vs full-history: max={max(errs):.2f} mean={sum(errs)/len(errs):.2f} index pts (n={len(errs)})")
