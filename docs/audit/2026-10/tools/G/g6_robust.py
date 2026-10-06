"""G6: (a) does the live gate label (NIFTY daily history = 308 bars in idea_daily_bars) equal the 10-year-history label?
(b) parameter sensitivity of the gate trend label to +-10-25% changes of its UNCALIBRATED thresholds (selection.yaml regime)."""
import copy, datetime as dt, collections
import numpy as np, yaml
from common import *
from orchestrator.ideas.series import Bar
from replay_lab.selection import regime as R
CFG = yaml.safe_load(open(os.path.join(H, "../../../../../mia/config/selection.yaml")))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ks, a = daily()
bars = [Bar(dt.datetime(k.year, k.month, k.day, tzinfo=IST), *map(float, r), 0.0) for k, r in zip(ks, a)]
n = len(bars); START = n - 1000
def labels(cfg, window=None, rng=range(START, n)):
    out = []
    for i in rng:
        b = bars[max(0, i - window):i] if window else bars[:i]
        out.append(R.trend(b, cfg)["trend"])
    return np.array(out)
base = labels(CFG)
w308 = labels(CFG, 308)
print(f"(a) label on last-308-bar history vs full history over the last 1000 sessions: differs on {100*(base!=w308).mean():.2f}% of sessions")
w100 = labels(CFG, 100); print(f"    last-100-bar history: differs on {100*(base!=w100).mean():.2f}%")
print("(b) sensitivity of the label (share of sessions whose label changes vs baseline), last 1000 sessions:")
for key, vals in (("adx_trend_min", (16, 18, 22, 25)), ("slope_min_atr", (0.15, 0.2, 0.3, 0.4)), ("ema_period", (15, 25)), ("slope_sessions", (3, 8)), ("adx_period", (10, 20))):
    for v in vals:
        c = copy.deepcopy(CFG); c["regime"][key] = v
        lb = labels(c); d = collections.Counter(lb)
        print(f"   {key}={v}: changed {100*(lb!=base).mean():5.1f}%  dist {dict(d)}")
print("baseline dist:", dict(collections.Counter(base)))
