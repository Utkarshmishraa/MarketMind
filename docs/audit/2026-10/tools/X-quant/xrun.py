"""X-quant: 10-year re-run of the MODELLED 5m option families under the LIVE exit policy (same-session exit,
ctx.horizon = 1) with an optional IV-proxy multiplier. Copy of tools/J/rerun.py's loading logic with combinable
factors. Imports production code ON PURPOSE (reproduction harness, writes nothing but stdout); statistics are
computed by tools/X-quant/x1_long_history.py (own code).
Run (root, read-only): MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data \
  /opt/marketmind/mia/.venv/bin/python xrun.py <horizon> <vol_mult> <every> > out.jsonl
"""
import json, sys
sys.path.insert(0, "/mnt/d/Projects/MarketMind/mia")
from replay_lab.backtest import load_config, data_root  # noqa: E402
from replay_lab.backtest import engine as E  # noqa: E402
from replay_lab.backtest.data import Cache  # noqa: E402

horizon = int(sys.argv[1]); vol = float(sys.argv[2]); every = int(sys.argv[3])
config = load_config()
config.setdefault("engine", {})["families"] = ["STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"]
cache = Cache(data_root(config), config)
ctx = E.Context(config, cache)
ctx.horizon = horizon
ctx.model = {**ctx.model, "realised_vol_multiplier": vol}
regime = E.regime_labeller(ctx)
universe = cache.underlyings()[::every]
n = 0
for u in universe:
    for t in E.modelled_trades(ctx, u, "5minute", regime):
        print(json.dumps(t, default=str, separators=(",", ":"))); n += 1
print(f"# horizon={horizon} vol={vol} underlyings={len(universe)} trades={n}", file=sys.stderr)
