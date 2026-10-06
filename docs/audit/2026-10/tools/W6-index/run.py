"""W6 (T-373): 10-year MODELLED index-option replay (NIFTY 50, NIFTY BANK) with the production engines, read-only.

Reproduction harness: imports the COMMITTED c2a4309 snapshot of mia (env W6_MIA, a `git archive` copy, so the
dirty working tree is not used); writes nothing except the JSONL stream on stdout (redirected by the caller to a
scratch file outside the repo). Statistics are computed by analyse.py (own code).

Live exit policy: ctx.horizon = 1 (same-session exit) AND every labelled bar at/after 15:15 IST is cut, so an open
trade is closed at the close of the 15:10-15:15 bar (HORIZON_CLOSE) — the 15:15 time exit. Ideas activated at or
after 15:15 are dropped (flag in the row). Pre-3-Aug-2026 sessions are continuous to 15:30 and post-3-Aug index
bars freeze after 15:15 (E-001): the 15:15 cut makes both regimes identical for exits.

Premium sensitivity (index premiums are modelled 10-30 % too low, J model_vs_real): variant ivK multiplies the
production IV proxy multiplier (1.15) by K, raising every premium roughly K-fold near the money (BS premium is
~linear in sigma for ATM); variant pxK multiplies every modelled premium (open/high/low/close) by K instead.
Usage: run.py <variant: iv1.0|iv1.2|iv1.5|px1.5> > out.jsonl
"""
import json, os, sys
from datetime import time, timedelta
sys.path.insert(0, os.environ["W6_MIA"])
from replay_lab.backtest import load_config, data_root  # noqa: E402
from replay_lab.backtest import engine as E  # noqa: E402
from replay_lab.backtest.data import Cache  # noqa: E402
from orchestrator.ideas.series import IST, Bar  # noqa: E402

variant = sys.argv[1]
kind, k = variant[:2], float(variant[2:])
UNDERLYINGS = ["NIFTY", "BANKNIFTY"]
CUT = time(15, 15)

config = load_config()
config.setdefault("engine", {})["families"] = ["STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"]
cache = Cache(data_root(config), config)
ctx = E.Context(config, cache)
ctx.horizon = 1
if kind == "iv":
    ctx.model = {**ctx.model, "realised_vol_multiplier": float(ctx.model.get("realised_vol_multiplier", 1.15)) * k}
elif kind == "px":
    _orig_pb = E.premium_bars

    def _scaled(underlying, contract, vol, rate, minutes):
        return [Bar(b.ts, round(b.open * k, 2), round(b.high * k, 2), round(b.low * k, 2), round(b.close * k, 2), b.volume)
                for b in _orig_pb(underlying, contract, vol, rate, minutes)]
    E.premium_bars = _scaled
else:
    raise SystemExit("variant")

_orig_label = E.label_option_trade


def _label_1515(entry, stop, targets, lot_size, bars, entry_at, costs, rules, lots=1, **kw):
    # keep bars that CLOSE at or before 15:15 IST (bar ts is the bar open; interval from rules)
    m = int((rules or {}).get("bar_interval_minutes", 5))
    keep = [b for b in bars if (b.ts.astimezone(IST) + timedelta(minutes=m)).time() <= CUT]
    return _orig_label(entry, stop, targets, lot_size, keep, entry_at, costs, rules, lots=lots, **kw)
E.label_option_trade = _label_1515

regime = E.regime_labeller(ctx)
rc = E.RegimeContext(ctx)
n = 0
for u in UNDERLYINGS:
    for t in E.modelled_trades(ctx, u, "5minute", regime):
        rc.annotate(t)
        t["variant"] = variant
        t["late_entry"] = E.datetime.fromisoformat(t["entry_at"]).astimezone(IST).time() >= CUT
        print(json.dumps(t, default=str, separators=(",", ":"))); n += 1
print(f"# variant={variant} underlyings={UNDERLYINGS} trades={n} root={cache.root}", file=sys.stderr)
