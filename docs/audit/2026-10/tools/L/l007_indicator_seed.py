"""L-007: ideas/series.py (used by daily_contexts -> idea setups/levels) seeds EMA/Wilder smoothing with the FIRST value,
orchestrator/indicators.py and signal_engine/indicators.py seed with the SMA of the first `period` values (the standard
Wilder/TradingView convention). Quantifies the gap on a deterministic random walk, versus history length.
Run: PYTHONPATH=<checkout>/mia python l007_indicator_seed.py"""
import random, math
from datetime import datetime, timezone, timedelta
from orchestrator.ideas.series import Bar, atr as atr_ideas, rsi as rsi_ideas, ema as ema_ideas
from signal_engine.indicators import atr_ref, rsi_ref, ema_ref

random.seed(7)
n = 400
close = [1000.0]
for _ in range(n - 1): close.append(close[-1] * (1 + random.gauss(0, 0.012)))
high = [c * (1 + abs(random.gauss(0, 0.006))) for c in close]
low = [c * (1 - abs(random.gauss(0, 0.006))) for c in close]
open_ = [close[0]] + close[:-1]
t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
import inspect
fields = [f for f in inspect.signature(Bar).parameters]
def mk(i):
    kw = dict(ts=t0 + timedelta(days=i), open=open_[i], high=high[i], low=low[i], close=close[i], volume=1000.0)
    return Bar(**{k: v for k, v in kw.items() if k in fields})
bars = [mk(i) for i in range(n)]
a_i = atr_ideas(bars, 14); a_r = atr_ref(high, low, close, 14)
r_i = rsi_ideas(close, 14); r_r = rsi_ref(close, 14)
e_i = ema_ideas(close, 20); e_r = ema_ref(close, 20)
print("bars  ATR14 ideas   ATR14 ref   dATR%   RSI ideas  RSI ref  EMA20 ideas  EMA20 ref   dEMA%")
for k in (20, 40, 60, 100, 200, 399):
    print(f"{k+1:4d}  {a_i[k]:10.3f} {a_r[k]:10.3f} {100*(a_i[k]/a_r[k]-1):7.2f}  {r_i[k]:9.2f} {r_r[k]:8.2f}  {e_i[k]:10.3f} {e_r[k]:10.3f} {100*(e_i[k]/e_r[k]-1):7.3f}")
# RSI None-when-no-losses behaviour
mono = [100 + i for i in range(30)]
print("RSI on a monotonically rising series, last value: ideas =", rsi_ideas(mono)[-1], " ref =", round(rsi_ref(mono)[-1], 2))
