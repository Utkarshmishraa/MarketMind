"""G7: Athena /wealth regime definition (market_regime.py: ADX(ewm span 14)>25 and ATR%(ewm span 14)>=2% on ^NSEI 90 calendar days)
replayed over 10 years of NIFTY daily (90-calendar-day window as yfinance period='90d'). Distribution, flicker, agreement with gate."""
import collections, datetime as dt, pickle
import numpy as np, pandas as pd
from common import *
ks, a = daily()
df = pd.DataFrame(a, columns=["Open", "High", "Low", "Close"], index=pd.to_datetime(ks))
def adx_series(high, low, close, period=14):
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    dp = high.diff(); dn = -low.diff()
    dp = dp.where((dp > dn) & (dp > 0), 0.0); dn = dn.where((dn > dp) & (dn > 0), 0.0)
    dip = 100 * dp.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    din = 100 * dn.ewm(span=period, adjust=False).mean() / atr.replace(0, float("nan"))
    dx = 100 * (dip - din).abs() / (dip + din).replace(0, float("nan"))
    return dx.ewm(span=period, adjust=False).mean(), atr
out = []
for i in range(80, len(df), 1):
    end = df.index[i]; w = df[(df.index > end - pd.Timedelta(days=90)) & (df.index <= end)]
    if len(w) < 20: out.append("NA"); continue
    adx, atr = adx_series(w.High, w.Low, w.Close)
    t = adx.iloc[-1] > 25; v = atr.iloc[-1] / w.Close.iloc[-1] >= 0.02
    out.append("TRENDING_HIGH" if t and v else "TRENDING_LOW" if t else "RANGING_HIGH" if v else "RANGING_LOW")
out = np.array(out); idx = np.arange(80, len(df))
print("Athena regime distribution (daily, 10y):", dict(collections.Counter(out)))
runs = []; cur = out[0]; ln = 1
for x in out[1:]:
    if x == cur: ln += 1
    else: runs.append(ln); cur = x; ln = 1
runs.append(ln); print(f"changes={len(runs)-1} per100={100*(len(runs)-1)/len(out):.2f} median_run={np.median(runs):.0f} mean_run={np.mean(runs):.1f}")
atrp = []
for i in range(80, len(df)):
    end = df.index[i]; w = df[(df.index > end - pd.Timedelta(days=90)) & (df.index <= end)]
    atrp.append(adx_series(w.High, w.Low, w.Close)[1].iloc[-1] / w.Close.iloc[-1])
atrp = np.array(atrp); print(f"ATR% (ewm14/close) percentiles over 10y: p50={100*np.percentile(atrp,50):.2f}% p95={100*np.percentile(atrp,95):.2f}% p99={100*np.percentile(atrp,99):.2f}% max={100*atrp.max():.2f}% ; share >= 2%: {100*(atrp>=0.02).mean():.1f}%")
L = pickle.load(open(os.path.join(DATA, "g2_labels.pkl"), "rb")); gate = dict(zip(L["ks"], L["sys"]))
g = np.array([gate[ks[i]] for i in range(80, len(df))])
tr = np.array([("TREND" if x.startswith("TRENDING") else "RANGE") for x in out]); gt = np.array([("RANGE" if x == "RANGE" else "TREND" if x != "UNAVAILABLE" else "NA") for x in g])
m = gt != "NA"; po = (tr[m] == gt[m]).mean(); pe = sum((tr[m] == l).mean() * (gt[m] == l).mean() for l in ("TREND", "RANGE"))
print(f"agreement Athena(ADX>25) vs gate trend/range same session: raw={po:.3f} kappa={(po-pe)/(1-pe):.3f}")
# the same-session label vs next-session abs move: Athena's DECAY/score table assumes TRENDING_LOW good, RANGING_HIGH bad (score 68..35)
ret = np.abs(np.diff(np.log(a[:, 3]), prepend=np.nan))[80:]; rr = (a[80:, 1] - a[80:, 2]) / a[80:, 0]
for l in sorted(set(out)):
    mm = out == l; mm1 = np.append(mm[:-1], False); x = rr[np.append(False, mm[:-1])]
    print(f"  {l:14s} n={mm.sum():5d} next-session range mean={1e4*x.mean() if len(x) else float('nan'):.0f}bp")
