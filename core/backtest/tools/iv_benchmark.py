"""T-2735 point 2: how far the MODELLED option premium is from the RECORDED one, before and after the IV model change.

For every REAL_OPTION trade of the backtest trades file (real Kite 1-minute option bars of a listed contract), the same
contract is priced by the MODELLED layer's Black-Scholes premium (``backtest.core.engine.premium_bars``) from the
underlying's own 1-minute bars, once with the old constant IV (``realised_vol``: 20-session realised vol x
``realised_vol_multiplier``, REALISED_PROXY) and once with the configured ``iv_model`` (``modelled_iv``, VIX_PATH), and
compared with the recorded premium minute by minute from the entry to the plan exit:

* level error: model close / recorded close - 1 at each matched minute (median absolute and median signed);
* return error: the model's premium return from the entry minute to the last matched minute minus the recorded one,
  per trade, in percent of the entry premium (what moves a trade's R): median absolute, mean signed, and the share
  of trades where the model's return is higher (optimistic for a long premium).

Read-only on the cache (data root), writes only ``--out``. RESEARCH: no setting changes; an UNCALIBRATED model's
error report, nothing more.

    python -m backtest.tools.iv_benchmark --trades <trades.jsonl> [--root DATA] --out <file.json>
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from statistics import median

import shared.session
from backtest.core import data_root, engine, load_config
from backtest.core.data import Cache, by_session, nse_symbol

Contract, IST = engine.Contract, engine.IST   # the engine's own contract / time zone (no direct ideas import here)


def _stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "median_abs": round(median(abs(v) for v in values), 4),
            "median": round(median(values), 4), "mean": round(sum(values) / len(values), 4),
            "share_positive": round(sum(1 for v in values if v > 0) / len(values), 3)}


def benchmark(rows: list[dict], cache: Cache, config: dict) -> dict:
    """The error report over ``rows`` (REAL_OPTION trade rows); see the module docstring."""
    ctx = engine.Context(config, cache)
    model = ctx.model
    variants = {"old": {**model, "iv_model": {"kind": "REALISED_PROXY"}}, "new": model,
                # the configured level without the spot path: separates the two parts of the change
                "new_level_only": {**model, "iv_model": {**(model.get("iv_model") or {}), "spot_elasticity": 0.0}}}
    level: dict[str, list[float]] = {}
    ret: dict[str, list[float]] = {}
    skipped: dict[str, int] = {}
    minute_memo: dict[str, dict] = {}
    real = sorted((r for r in rows if r.get("layer") == engine.REAL_OPTION), key=lambda r: (r["symbol"], r["session"]))
    for row in real:
        session = date.fromisoformat(row["session"])
        underlying = row["symbol"]
        name = nse_symbol(underlying, config)
        if name not in minute_memo:
            minute_memo.clear()   # one underlying's minute history in memory at a time
            minute_memo[name] = by_session(cache.bars("minute", name))
        spot_bars = minute_memo[name].get(session) or []
        option = [b for b in cache.option_minutes(row["contract"]) if b.session == session]
        daily = [b for b in cache.daily(name) if b.session < session]
        if not spot_bars or not option or len(daily) < 30:
            skipped["no bars"] = skipped.get("no bars", 0) + 1
            continue
        contract = Contract(row["contract"], 1, underlying, date.fromisoformat(row["expiry"]), float(row["strike"]),
                            row["side"], int(row.get("lot_size") or 1))
        cut_at = shared.session.resolve_time(ctx.labelling["plan_exit_spec"], session)
        entry_at = datetime.fromisoformat(row["entry_at"])
        stop = datetime.combine(session, cut_at, IST) if cut_at else None
        recorded = {b.ts: b.close for b in option if b.ts >= entry_at and (stop is None or b.ts < stop)}
        spot = [b for b in spot_bars if b.ts in recorded]
        if len(spot) < 2:
            skipped["no matched minutes"] = skipped.get("no matched minutes", 0) + 1
            continue
        market, vix = engine.iv_inputs(ctx, session)
        for name_, spec in variants.items():
            found = engine.modelled_iv(daily, market, vix, spec)
            if found is None:
                skipped[f"no iv {name_}"] = skipped.get(f"no iv {name_}", 0) + 1
                break
            priced = engine.premium_bars(spot, contract, found[0], ctx.rate, 1)
            pairs = [(p.close, recorded[s.ts]) for p, s in zip(priced, spot) if recorded[s.ts] > 0 and p.close > 0]
            if len(pairs) < 2:
                break
            (m0, r0), (m1, r1) = pairs[0], pairs[-1]
            for key in (name_, f"{name_}|{row['side']}"):
                level.setdefault(key, []).extend(m / r - 1 for m, r in pairs)
                ret.setdefault(key, []).append(100 * ((m1 / m0 - 1) - (r1 / r0 - 1)))
    return {"trades": len(ret.get("new", [])), "skipped": skipped,
            "level_error": {k: _stats(v) for k, v in level.items()},
            "return_error_pct_points": {k: _stats(v) for k, v in ret.items()},
            "old": "constant IV = realised_vol x realised_vol_multiplier (REALISED_PROXY)",
            "new": f"iv_model {json.dumps(model.get('iv_model'), sort_keys=True)}"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trades", required=True)
    parser.add_argument("--root")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    config = load_config()
    root = Path(args.root) if args.root else data_root(config)
    rows = []
    with open(args.trades, encoding="utf-8") as handle:
        for line in handle:
            if '"REAL_OPTION"' in line:
                rows.append(json.loads(line))
    report = benchmark(rows, Cache(root, config), config)
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
