"""Agent J: re-run the MODELLED 5-minute backtest layer with the audited code (c2a4309 == working tree for mia/
orchestrator/ideas and mia/replay_lab) and with one-factor variants, WITHOUT writing anything.

This harness imports production code on purpose (it is a reproduction of production behaviour, not an oracle);
the statistics are computed by Agent J's own code (recompute.summ-like, below).
Run (root, read-only data): MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data \
  /opt/marketmind/mia/.venv/bin/python rerun.py <variant> [max_symbols]
Variants: baseline | causal_path (F-013 fix) | target_first | no_slippage | vol100 | vol130 | horizon1 | slip2x
Output: one JSON line per trade to stdout file tools/J/out_<variant>.jsonl (written by the shell, under tools/J).
"""
import json, os, sys
sys.path.insert(0, "/mnt/d/Projects/MarketMind/mia")
from replay_lab.backtest import load_config, data_root  # noqa: E402
from replay_lab.backtest import engine as E  # noqa: E402
from replay_lab.backtest.data import Cache  # noqa: E402
import orchestrator.ideas.staged as S  # noqa: E402

variant = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
START = sys.argv[3] if len(sys.argv) > 3 else ""          # ISO date: intraday bars before it are dropped (speed)
EVERY = int(sys.argv[4]) if len(sys.argv) > 4 else 1      # systematic sample of underlyings (every k-th)
config = load_config()
config.setdefault("engine", {})["families"] = ["STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"]
root = data_root(config)
cache = Cache(root, config)
if START:
    from datetime import date as _d
    _start = _d.fromisoformat(START)
    _orig_bars = Cache.bars

    def _bars(self, kind, symbol):
        return [b for b in _orig_bars(self, kind, symbol) if b.session >= _start]
    Cache.bars = _bars
ctx = E.Context(config, cache)

if variant == "causal_path":
    orig_find_watch = S.find_watch

    def causal_find_watch(symbol, prev, bars, side, params):
        w = orig_find_watch(symbol, prev, bars, side, params)
        index = symbol in S.INDEX_ROOTS or symbol.startswith("NIFTY")
        if w is None or index:
            return w
        a = S.find_breakout_at(prev, bars, side, params)
        if a is not None and a[0] < w.watch_at:
            return None          # live would have taken the immediate entry first (F-013)
        return w
    S.find_watch = causal_find_watch
elif variant == "target_first":
    ctx.labelling = {**ctx.labelling, "ambiguous_bar_rule": "target_first"}
elif variant == "no_slippage":
    ctx.costs = {**ctx.costs, "slippage": {"use_half_spread_when_quoted": True, "fallback_pct_of_premium_per_side": 0.0,
                                           "min_rupees_per_unit_per_side": 0.0}}
elif variant == "slip2x":
    s = dict(ctx.costs["slippage"]); s["fallback_pct_of_premium_per_side"] = 2 * float(s["fallback_pct_of_premium_per_side"])
    ctx.costs = {**ctx.costs, "slippage": s}
elif variant == "vol100":
    ctx.model = {**ctx.model, "realised_vol_multiplier": 1.0}
elif variant == "vol130":
    ctx.model = {**ctx.model, "realised_vol_multiplier": 1.3}
elif variant == "horizon1":
    ctx.horizon = 1
elif variant != "baseline":
    raise SystemExit(f"unknown variant {variant}")

regime = E.regime_labeller(ctx)
universe = cache.underlyings()
universe = universe[::EVERY]
if limit:
    universe = universe[:limit]
n = 0
for u in universe:
    for t in E.modelled_trades(ctx, u, "5minute", regime):
        print(json.dumps(t, default=str, separators=(",", ":")))
        n += 1
print(f"# variant={variant} underlyings={len(universe)} trades={n} root={root}", file=sys.stderr)
