"""T-3449 point 4: how far the MODELLED option premium (the backtest's own Black-Scholes model) is from REAL NSE closing
prices of 2025 onward, by moneyness, days to expiry and INDIA VIX level. RESEARCH, a measurement: no setting changes.

REAL side: the F&O end-of-day store (backtest.tools.fo_bhavcopy), liquid option rows only (``fo_iv``'s flags clean:
traded, above the tick floor, a forward found), UDiFF files (from 8 Jul 2024) because only they carry the underlying's
close (UndrlygPric) that the model is fed. MODELLED side: ``engine_model`` prices the same contract at that close the way
the MODELLED layer does (``engine.modelled_iv``: VIX_PATH level and spot path from daily closes BEFORE the session,
``option_facts.bs_price`` on the spot, the configured rate), with calendar days to the expiry close / 365.

Errors: level error = model / real - 1, and the IV gap = model IV - real IV (vol points), split by moneyness and days to
expiry (``iv_benchmark``'s buckets, the same as its intraday snapshot) and by the previous INDIA VIX close
(``vix_history.vix_regime``: LOW / NORMAL / HIGH). The two price sets are never pooled into one result.

    python -m backtest.tools.fo_model_check [--db <store>] [--from 2025-01-01] [--to YYYY-MM-DD] --out <file.json>
"""
from __future__ import annotations

import argparse
import json
from bisect import bisect_left
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

from backtest.tools.fo_iv import surface
from backtest.tools.iv_benchmark import _stats, dte_bucket, moneyness, moneyness_bucket
from backtest.tools.vix_history import vix_regime

FIRST = "2025-01-01"
LABEL = "REAL_PRICES (NSE closes) vs MODELLED (backtest Black-Scholes premium), never pooled"
ModelPrice = Callable[[dict], "tuple[float, float, str] | None"]   # point -> (premium, iv, basis)


def compare(points: Iterable[dict], model: ModelPrice, vix_before: Callable[[str], float | None]) -> dict:
    """Per bucket kind (moneyness, dte, vix) and bucket: level error and IV gap stats. ``points``: ``fo_iv`` points plus
    ``spot`` (the underlying close); ``model``: (model premium, model IV, its basis) or None."""
    level: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    gap: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    used, unpriced, bases = 0, 0, defaultdict(int)
    for p in points:
        if p["flags"] or not p.get("spot") or not p.get("price") or p.get("iv") is None:
            continue
        found = model(p)
        if found is None:
            unpriced += 1
            continue
        premium, model_iv, basis = found
        used += 1
        bases[basis] += 1
        vix = vix_before(p["trade_date"])
        keys = {"moneyness": moneyness_bucket(moneyness(p["spot"], p["strike"], p["option_type"])),
                "dte": dte_bucket(date.fromisoformat(p["trade_date"]), date.fromisoformat(p["expiry"])),
                "vix": vix_regime(vix) if vix else "NO_VIX"}
        for kind, bucket in keys.items():
            for name in (bucket, "ALL"):
                level[kind][name].append(premium / p["price"] - 1.0)
                gap[kind][name].append((model_iv - p["iv"]) * 100.0)
    return {"label": LABEL, "points": used, "not_modelled": unpriced, "model_basis": dict(bases),
            "level_error": {k: {b: _stats(v) for b, v in sorted(d.items())} for k, d in sorted(level.items())},
            "iv_gap_points": {k: {b: _stats(v) for b, v in sorted(d.items())} for k, d in sorted(gap.items())}}


def engine_model(cache, config: dict) -> ModelPrice:
    """The MODELLED layer's premium of one real point: ``engine.modelled_iv`` on the daily closes before its date."""
    from backtest.core import engine
    from backtest.core.data import nse_symbol
    from shared.contracts.option_facts import bs_price
    model = engine.modelled_settings(config)
    rate = float(model.get("risk_free_rate", 0.0))
    fetch = config.get("fetch") or {}
    market = cache.daily(nse_symbol("NIFTY", config))
    vix = cache.daily(fetch["vix_symbol"]) if fetch.get("vix_symbol") else []
    memo: dict[str, list] = {}

    def before(bars: list, day: date) -> list:
        return bars[:bisect_left([b.session for b in bars], day)]

    def price(p: dict):
        symbol = nse_symbol(p["symbol"], config)
        if symbol not in memo:
            memo[symbol] = cache.daily(symbol)
        day = date.fromisoformat(p["trade_date"])
        found = engine.modelled_iv(before(memo[symbol], day), before(market, day), before(vix, day), model)
        if found is None:
            return None
        vol, basis = found
        sigma = vol(p["spot"]) if callable(vol) else vol
        return bs_price(p["spot"], p["strike"], p["years"], sigma, rate, p["option_type"]), sigma, basis
    return price


def real_points(store, first: str, last: str | None, rate: float) -> list[dict]:
    """The store's UDiFF option points of [first, last] with their IV and the underlying close as ``spot``."""
    out = []
    for day in store.dates(first, last):
        rows = store.day(day)
        spot = {(r["symbol"], r["expiry"], r["strike"], r["option_type"]): r.get("underlying") for r in rows}
        for p in surface(rows, rate)["points"]:
            out.append({**p, "spot": spot.get((p["symbol"], p["expiry"], p["strike"], p["option_type"]))})
    return out


def main(argv: list[str] | None = None) -> int:
    import market_rates
    from backtest.core import data_root, load_config
    from backtest.core.data import Cache
    from backtest.tools.fo_bhavcopy import Store, default_paths
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=None)
    parser.add_argument("--from", dest="first", default=FIRST)
    parser.add_argument("--to", dest="last", default=None)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    config = load_config()
    root = data_root(config)
    if root is None:
        print(json.dumps({"error": "no backtest data root (set MIA_BACKTEST_DATA_DIR): the model needs the daily cache"}))
        return 1
    cache = Cache(root, config)
    store = Store(Path(args.db) if args.db else default_paths()[1])
    vix_bars = cache.daily((config.get("fetch") or {}).get("vix_symbol") or "INDIA VIX")
    days = [b.session for b in vix_bars]

    def vix_before(day: str) -> float | None:
        i = bisect_left(days, date.fromisoformat(day))
        return vix_bars[i - 1].close if i else None
    result = compare(real_points(store, args.first, args.last, market_rates.risk_free_rate()),
                     engine_model(cache, config), vix_before)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({"points": result["points"], "not_modelled": result["not_modelled"], "out": args.out}))
    return 0 if result["points"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
