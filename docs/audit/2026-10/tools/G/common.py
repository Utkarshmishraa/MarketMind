"""Agent G shared loaders. Data = read-only exports under tools/G/_data (made by a root script from
/opt/marketmind/mia/replay_lab/data/backtest/{day,5minute}/..). NOT imported by production."""
import json, os, sys, datetime as dt
import numpy as np
H = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(H, "_data")
sys.path.insert(0, os.path.abspath(os.path.join(H, "../../../../../mia")))  # production helper modules, read-only import

def _d(s): return dt.date.fromisoformat(s[:10])

def daily(name="nifty_day"):
    """sorted list of (date,o,h,l,c) deduped by date; merge hist day for 2025-26 coverage"""
    rows = json.load(open(f"{DATA}/{name}.json"))
    out = {}
    for r in rows: out[_d(r[0])] = (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
    if name == "nifty_day":
        for r in json.load(open(f"{DATA}/nifty_day_hist.json")): out.setdefault(_d(r[0]), tuple(float(x) for x in r[1:5]))
        for r in json.load(open(f"{DATA}/nifty_mh_day.json")) if os.path.exists(f"{DATA}/nifty_mh_day.json") else []:
            out.setdefault(_d(r[0]), tuple(float(x) for x in r[1:5]))
    ks = sorted(out)
    return ks, np.array([out[k] for k in ks])

def bars5():
    rows = json.load(open(f"{DATA}/nifty_5m.json"))
    t = [r[0] for r in rows]
    day = np.array([_d(x) for x in t]); hm = np.array([int(x[11:13]) * 60 + int(x[14:16]) for x in t])
    a = np.array([[float(x) for x in r[1:5]] for r in rows])
    return day, hm, a  # o,h,l,c

def cluster_ci(values, clusters, n=2000, seed=1):
    """mean with session-cluster bootstrap 95% CI"""
    values = np.asarray(values, float); clusters = np.asarray(clusters)
    u, inv = np.unique(clusters, return_inverse=True)
    s = np.bincount(inv, values); c = np.bincount(inv)
    rng = np.random.default_rng(seed); k = len(u)
    if k < 2: return values.mean(), np.nan, np.nan
    idx = rng.integers(0, k, (n, k)); m = s[idx].sum(1) / c[idx].sum(1)
    return values.mean(), *np.percentile(m, [2.5, 97.5])
