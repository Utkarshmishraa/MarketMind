"""T-4336 stage 3, study S3 (the modelled option price against real NSE closes) and S3b (the booking floor). RESEARCH, read-only.

The method is fixed in ``core/backtest/studies/t4336s3_modelled_premium_preregistration.json`` (committed first).

* S3: for clean liquid option closes of the F&O end-of-day store (2025 on), the backtest's own Black-Scholes premium (``engine.modelled_iv``
  and ``option_facts.bs_price``, the live model) under each one-at-a-time variant of the model's parameters is compared with the real
  close: mean absolute log error per date, paired against the current parameters (cluster bootstrap over dates), selection 2025,
  confirmation 2026. Real prices only, never a trade outcome.
* S3b: the stored MODELLED trades cut by their entry premium in ticks (only higher floors than the booking floor can be tried).

    python -m backtest.tools.calibration_model --root <data root> --out <folder> [--per-day 250] [--register --evaluated-at YYYY-MM-DD]

No Kite call, no setting change: the variants live in copies of the config dict.
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from bisect import bisect_left
from datetime import date
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

from backtest.tools import calibration_common as cc, calibration_sweep as sweep  # noqa: E402

PREREG = CORE / "backtest" / "studies" / "t4336s3_modelled_premium_preregistration.json"
MODULE = "backtest.tools.calibration_model"
SELECTION_END = "2025-12-31"
INDEXES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
VARIANTS = [("current", None, None)] + [(f"{k} {v}", k, v) for k, vals in (
    ("spot_elasticity", (0.0, 1.5, 3.5)), ("ratio_floor", (0.7, 0.9)), ("ratio_cap", (2.0, 3.0)), ("iv_floor", (0.08, 0.12)),
    ("iv_cap", (1.0, 1.5)), ("realised_vol_multiplier", (1.0, 1.3))) for v in vals]
BOOKING = {"backtest.booking": ("entry_ticks", 20, [30, 40, 60, 100])}
TICK = 0.05
FAMILIES = ("INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60", "TRIAL_BANKNIFTY_ST30", "TRIAL_NIFTY_GAPDOWN_GO")


def variant_model(model: dict, key: str | None, value) -> dict:
    out = copy.deepcopy(model)
    if key in ("spot_elasticity", "ratio_floor", "ratio_cap"):
        out.setdefault("iv_model", {})[key] = value
    elif key is not None:
        out[key] = value
    return out


def sample_points(store, first: str, last: str | None, rate: float, per_day: int, seed: int = cc.SEED):
    """Per date up to ``per_day`` clean points of the pre-registered kind, drawn with a seed of the date."""
    from backtest.tools.fo_iv import surface
    import math
    for day in store.dates(first, last):
        rows = store.day(day)
        spot = {(r["symbol"], r["expiry"], r["strike"], r["option_type"]): r.get("underlying") for r in rows}
        keep = []
        for p in surface(rows, rate)["points"]:
            s = spot.get((p["symbol"], p["expiry"], p["strike"], p["option_type"]))
            days = (date.fromisoformat(p["expiry"]) - date.fromisoformat(p["trade_date"])).days
            if p["flags"] or p["iv"] is None or not s or not p["price"] or p["price"] < 2.0 or not 2 <= days <= 45:
                continue
            if abs(math.log(p["strike"] / s)) >= 0.15:
                continue
            keep.append({**p, "spot": s})
        random.Random(f"{seed}-{day}").shuffle(keep)
        yield day, keep[:per_day]


def run_s3(root: Path, per_day: int, boot: int, db: Path | None = None, last: str | None = None) -> dict:
    import market_rates
    from backtest.core import engine, load_config
    from backtest.core.data import Cache, nse_symbol
    from backtest.tools.fo_bhavcopy import Store, default_paths
    from shared.contracts.option_facts import bs_price
    config = load_config()
    cache = Cache(Path(root), config)
    store = Store(db or default_paths()[1])
    base = engine.modelled_settings(config)
    rate = float(base.get("risk_free_rate", 0.0))
    fetch = config.get("fetch") or {}
    market = cache.daily(nse_symbol("NIFTY", config))
    vix = cache.daily(fetch["vix_symbol"]) if fetch.get("vix_symbol") else []
    models = [variant_model(base, k, v) for _, k, v in VARIANTS]
    daily: dict[str, tuple[list, list]] = {}

    def before(bars: list, days: list, day: date) -> list:
        return bars[:bisect_left(days, day)]
    market_days, vix_days = [b.session for b in market], [b.session for b in vix]
    dates: list[str] = []
    cells = {"STOCK": [], "INDEX": []}   # per kind: per date [variants] sums of |ln| and counts, plus signed level errors of the current model
    signed = {"STOCK": [], "INDEX": []}
    unpriced = 0
    first = store.dates("2025-01-01", last)
    last_day = first[-1] if first else None
    for day, points in sample_points(store, "2025-01-01", last, market_rates.risk_free_rate(), per_day):
        d = date.fromisoformat(day)
        sums = {k: np.zeros(len(models)) for k in cells}
        cnts = {k: 0 for k in cells}
        sig = {k: [] for k in cells}
        memo: dict = {}
        m_before, v_before = before(market, market_days, d), before(vix, vix_days, d)
        for p in points:
            kind = "INDEX" if p["symbol"] in INDEXES else "STOCK"
            symbol = nse_symbol(p["symbol"], config)
            if symbol not in daily:
                bars = cache.daily(symbol)
                daily[symbol] = (bars, [b.session for b in bars])
            bars, days = daily[symbol]
            row = np.full(len(models), np.nan)
            for i, model in enumerate(models):
                key = (i, symbol)
                if key not in memo:
                    memo[key] = engine.modelled_iv(before(bars, days, d), m_before, v_before, model)
                found = memo[key]
                if found is None:
                    continue
                vol, _ = found
                sigma = vol(p["spot"]) if callable(vol) else vol
                row[i] = bs_price(p["spot"], p["strike"], p["years"], sigma, rate, p["option_type"])
            if np.isnan(row).any() or (row <= 0).any():
                unpriced += 1
                continue
            sums[kind] += np.abs(np.log(row / p["price"]))
            cnts[kind] += 1
            sig[kind].append(row[0] / p["price"] - 1.0)
        for k in cells:
            cells[k].append((day, sums[k], cnts[k]))
            signed[k] += sig[k]
        dates.append(day)
        if len(dates) % 25 == 0:
            print(f"S3: {len(dates)} dates, up to {day}", file=sys.stderr, flush=True)
    result = {"dates": len(dates), "first": dates[0] if dates else None, "last": last_day, "unpriced": unpriced, "per_day": per_day, "kinds": {}}
    for kind, cell in cells.items():
        cell = [c for c in cell if c[2] > 0]
        out = {"points": sum(c[2] for c in cell), "median_level_error_current": float(np.median(signed[kind])) if signed[kind] else None}
        for span in ("selection", "confirmation"):
            part = [c for c in cell if (c[0] <= SELECTION_END) == (span == "selection")]
            out[span] = paired_mae(part, boot)
        out["decision"] = decide_mae(out["selection"], out["confirmation"], [n for n, _, _ in VARIANTS])
        result["kinds"][kind] = out
    return result


def paired_mae(cell: list, boot: int) -> dict:
    """The mean absolute log error per variant and each variant's paired difference to variant 0, cluster bootstrap over dates."""
    if len(cell) < 2:
        return {"dates": len(cell), "variants": []}
    tot = np.array([c[1] for c in cell]).T        # [variants, dates]
    cnt = np.array([c[2] for c in cell], dtype=float)
    draws = np.random.default_rng(cc.SEED).integers(0, len(cell), size=(boot, len(cell)))
    num, den = tot[:, draws].sum(axis=2), cnt[draws].sum(axis=1)
    means = num / den
    rows = []
    for v in range(tot.shape[0]):
        row = {"mean_abs_log_error": float(tot[v].sum() / cnt.sum())}
        if v:
            d = means[v] - means[0]
            p = min(1.0, 2.0 * min(float((d >= 0).mean()), float((d <= 0).mean())))
            row.update({"diff": float(tot[v].sum() / cnt.sum() - tot[0].sum() / cnt.sum()), "diff_ci95": [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))], "p": max(p, 1.0 / boot)})
        rows.append(row)
    return {"dates": len(cell), "points": int(cnt.sum()), "variants": rows}


def decide_mae(sel: dict, con: dict, names: list[str], margin: float = 0.01, half: float = 0.005, flat: float = 0.01, min_dates: int = 30) -> dict:
    if sel.get("dates", 0) < min_dates or not sel.get("variants") or not con.get("variants"):
        return {"verdict": "INSUFFICIENT", "why": f"fewer than {min_dates} dates on the selection span"}
    adj = cc.holm_adjusted([v.get("p", 1.0) for v in sel["variants"][1:]])
    passing = [k for k in range(1, len(names))
               if sel["variants"][k]["diff"] <= -margin and adj[k - 1] < cc.ALPHA
               and con["variants"][k]["diff"] <= -half and con["variants"][k]["p"] < cc.ALPHA]
    if passing:
        k = min(passing, key=lambda j: abs(sel["variants"][j]["diff"]))   # the smallest change
        return {"verdict": "CHANGE_PROPOSED", "variant": names[k], "why": "lower error on both spans (Holm on the selection span)"}
    inside = all(max(abs(v["diff_ci95"][0]), abs(v["diff_ci95"][1])) <= flat for v in sel["variants"][1:] + con["variants"][1:])
    if inside:
        return {"verdict": "FLAT", "why": f"every variant's paired difference lies inside +-{flat} in log error on both spans"}
    return {"verdict": "KEPT", "why": "no variant lowered the error on both spans after the Holm correction"}


def booking_rows(root: Path) -> list[dict]:
    out = []
    for fam in FAMILIES:
        dev, _ = cc.development_rows(list(cc.read_rows(Path(root) / "backtest" / "trades.jsonl.gz", layers={"MODELLED"}, families={fam})))
        out += [{"session": r["session"], "r": r["r"], "entry_ticks": float(r["entry"]) / TICK, "t1": r.get("outcome") == "T1_BEFORE_STOP", "span": r["span"]} for r in dev]
    return out


def run_s3b(root: Path) -> dict:
    rows = booking_rows(root)
    sessions = sorted({r["session"] for r in rows})
    sp = cc.split_sessions(sessions)
    sel, con = set(sp["selection"]), set(sp["confirmation"])
    out = sweep.run_sweep([r for r in rows if r["session"] in sel], sp["selection"], [r for r in rows if r["session"] in con], sp["confirmation"], BOOKING)
    out["trades"] = len(rows)
    out["premium_ticks_quantiles"] = {q: float(np.quantile([r["entry_ticks"] for r in rows], q)) for q in (0.01, 0.05, 0.25, 0.5)}
    return out


def run(root: Path, per_day: int = 250, boot: int = cc.BOOT, db: Path | None = None, last: str | None = None) -> dict:
    return {"study": "T-4336 stage 3 S3 and S3b: the modelled premium against real closes, and the booking floor",
            "label": "RESEARCH: REAL_PRICES (NSE closes) against MODELLED (Black-Scholes), never pooled; nothing here changes a setting",
            "prereg": PREREG.name, "prereg_sha256": cc.prereg_digest(PREREG), "holdout_read_trade_outcomes": False,
            "S3": run_s3(root, per_day, boot, db, last), "S3b": run_s3b(root)}


def ledger_rows(evaluated_at: str) -> list[dict]:
    version = cc.prereg_digest(PREREG)[:12]
    names = [n for n, _, _ in VARIANTS[1:]] + [f"booking floor {v} ticks" for v in BOOKING["backtest.booking"][2]]
    return cc.ledger_rows(cc.TICKET, MODULE, "MODELLED", evaluated_at, version, names, "MODELLED_PREMIUM")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--db", type=Path)
    ap.add_argument("--per-day", type=int, default=250)
    ap.add_argument("--boot", type=int, default=cc.BOOT)
    ap.add_argument("--last", help="the last date read (a smoke test)")
    a = ap.parse_args(argv)
    result = run(a.root, a.per_day, a.boot, a.db, a.last)
    cc.write_json(a.out / "t4336s3_modelled_premium.json", result)
    for kind, v in result["S3"]["kinds"].items():
        print("S3", kind, json.dumps(v["decision"]), v["points"], "points")
    print("S3b", json.dumps(result["S3b"]["verdicts"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
