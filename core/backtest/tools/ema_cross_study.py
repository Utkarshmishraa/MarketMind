"""EMA 9/20 vs 9/21 crossover: a controlled, pre-registered study on NIFTY 50 and NIFTY BANK (owner request, 4 Nov 2026).
RESEARCH ONLY: nothing here changes a live rule, card or setting; no Kite call; reads the backtest cache read-only.

No new engine. The signal and the underlying walk are the user-strategy replay (``strategy_lab.user_replay.evaluate``
on a closed ``strategy_lab.user_spec`` spec): indicators on COMPLETED bars only (causal), the first signal of a session
enters at the NEXT bar's open, stop = STOP_ATR x ATR(14) of the signal bar = 1 R, target = TARGET_R R, stop first on a
bar touching both, else out at the close of the bar ending at the plan exit (``session_times``). Every variant uses IDENTICAL stops, targets and
exits; only the slow EMA (20 / 21) and one filter at a time change. The option leg is the backtest's MODELLED premium
(``backtest.core.engine``: the at-the-money contract of the nearest modelled expiry at least MIN_DAYS_TO_EXPIRY days
out, Black-Scholes with the VIX_PATH IV, dated lot) with the backtest's costs (``option_charges.backtest_costs``: the
paper ledger's 0.9 % slippage per side plus dated statutory charges), 1 lot. MODELLED, never a real option price.

Variants (VARIANTS, in order; the first is the unfiltered baseline): instrument x timeframe (5m, 15m from complete
5-minute buckets) x side (CE: EMA9 crosses above the slow EMA; PE: crosses below) x slow EMA (20, 21) x filter
(NONE; TREND close beyond EMA(50) the trade's way; MOMENTUM RSI(14) > 55 for CE / < 45 for PE; REGIME the NIFTY 50
daily trend as of the previous close agrees, backtest.core.engine.regime_labeller, TREND_UP for CE / TREND_DOWN for
PE). Every variant is a trial (``VARIANTS`` for backtest.trial_ledger register).

Windows (pre-registered in backtest/studies/ema_cross_preregistration.json): the S2 holdout and its embargo
(backtest.splits.embargoed_split, the latest 25 % of sessions) are dropped BEFORE any indicator is computed and are
never read. Inside development: SELECTION window 2016-10-18..2021-12-31 (walk-forward by calendar year), and an
OUT-OF-SAMPLE window 2022-01-01..end of development, never examined before for these families.

    python -m backtest.tools.ema_cross_study --out <dir>      (MIA_BACKTEST_DATA_DIR = the backtest data root)
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from shared.contracts.kite_names import INDEX_SPOT_NAMES

ROOTS = ("NIFTY", "BANKNIFTY")
INSTRUMENTS = {INDEX_SPOT_NAMES[root]: root for root in ROOTS}   # spot index name -> option root (kite_names)
TIMEFRAMES = ("5m", "15m")
SIDES = ("CE", "PE")
SLOW = (20, 21)
FILTERS = ("NONE", "TREND", "MOMENTUM", "REGIME")
STOP_ATR, TARGET_R = 1.0, 2.0
LAST_ENTRY_BEFORE_EXIT = timedelta(minutes=45)   # the last signal bar closes this long before the exit time
MIN_DAYS_TO_EXPIRY = 2


def session_times() -> tuple[str, str, str]:
    """(entry_from, entry_until, exit_by) of every variant: the user-strategy bounds' earliest entry
    (research_strategies.yaml), today's plan exit (early_exit.yaml through shared.session: 15:15 in the current era, applied
    to every replayed session so all variants and eras share one exit) and 45 minutes before it."""
    import shared.session
    from backtest.core import engine
    from shared.contracts.session_date import ist_today
    from strategy_lab.user_spec import load_bounds
    today = ist_today()
    exit_at = shared.session.resolve_time(engine.load_params()["plan_exit"]["spec"], today)
    until = (datetime.combine(today, exit_at) - LAST_ENTRY_BEFORE_EXIT).time()
    return load_bounds().earliest_entry, until.strftime("%H:%M"), exit_at.strftime("%H:%M")
SELECTION_END, OOS_FROM = "2021-12-31", "2022-01-01"
VARIANTS = [f"{i}|{tf}|{side}|EMA9/{slow}|{flt}" for flt in FILTERS for i in INSTRUMENTS for tf in TIMEFRAMES
            for side in SIDES for slow in SLOW]
LABEL = "RESEARCH · MODELLED option premium (Black-Scholes, VIX_PATH IV) · development sessions only · UNPROVEN"


def spec_for(instrument: str, tf: str, side: str, slow: int, flt: str):
    """The closed user-strategy spec of one variant (REGIME is a post-filter, not a spec condition)."""
    from strategy_lab.user_spec import parse_spec
    cross = {"kind": "compare_indicator", "left": {"indicator": "ema", "length": 9},
             "op": "crosses_above" if side == "CE" else "crosses_below",
             "right": {"indicator": "ema", "length": slow}}
    conditions = [cross]
    if flt == "TREND":
        conditions.append({"kind": "compare_indicator", "left": {"indicator": "close"}, "op": ">" if side == "CE" else "<",
                           "right": {"indicator": "ema", "length": 50}})
    elif flt == "MOMENTUM":
        conditions.append({"kind": "compare_value", "left": {"indicator": "rsi", "length": 14},
                           "op": ">" if side == "CE" else "<", "value": 55 if side == "CE" else 45})
    return parse_spec({"name": f"EMA9 {slow} {flt}", "instrument": instrument, "direction": side, "timeframe": tf,
                       **dict(zip(("entry_from", "entry_until", "exit_by"), session_times())),
                       "conditions": conditions, "stop_atr": STOP_ATR, "target_r": TARGET_R})


def candles(bars5: list, tf: str) -> list:
    """user_replay Candles of ``tf`` from cached 5-minute bars; a 15-minute bar only from its three 5-minute bars."""
    from backtest.core.data import resample
    from strategy_lab.user_replay import Candle
    if tf == "5m":
        return [Candle(b.ts, b.open, b.high, b.low, b.close, float(b.volume or 0)) for b in bars5]
    count: dict = defaultdict(int)
    for b in resample(bars5, 5):   # 5-minute buckets on the session clock, then counted per 15-minute bucket
        count[b.ts - timedelta(minutes=(b.ts.minute - 15) % 15)] += 1
    return [Candle(b.ts, b.open, b.high, b.low, b.close, float(b.volume or 0)) for b in resample(bars5, 15)
            if count.get(b.ts) == 3]


def development_windows(sessions: list[str]) -> dict:
    """S2 development (holdout + embargo dropped), cut into the selection and out-of-sample windows."""
    from backtest.splits import embargoed_split
    split = embargoed_split(sessions)
    dev = sorted(split["development"])
    return {"development": set(dev), "range": [dev[0], dev[-1]] if dev else None,
            "holdout_from": (sorted(split["holdout"]) or [None])[0], "embargo": len(split.get("embargo") or []),
            "selection": {s for s in dev if s <= SELECTION_END}, "oos": {s for s in dev if s >= OOS_FROM}}


class OptionLeg:
    """The MODELLED at-the-money option of a trade, priced with the backtest's own premium model and costs."""

    def __init__(self, ctx, underlying: str, symbol: str) -> None:
        from backtest.core import engine
        self.e, self.ctx, self.u = engine, ctx, underlying
        self.daily = ctx.cache.daily(symbol)
        self.days = [b.session for b in self.daily]
        catalogue = ctx.cache.contracts().get(underlying) or []
        self.current_lot = catalogue[0].lot_size if catalogue else None

    def _price(self, contract, vol, spot: float, at: datetime) -> float:
        bar = self.e.Bar(at, spot, spot, spot, spot, 0)
        return self.e.premium_bars([bar], contract, vol, self.ctx.rate, 0)[0].close

    def price(self, trade, side: str) -> dict | None:
        from bisect import bisect_left
        import option_charges
        from shared.contracts.strikes import atm_strike
        e, model = self.e, self.ctx.model
        session = date.fromisoformat(trade.session)
        before = self.daily[:bisect_left(self.days, session)]
        found = e.modelled_iv(before, *e.iv_inputs(self.ctx, session), model) if len(before) > 30 else None
        if found is None or self.current_lot is None:
            return None
        vol = found[0]
        expiry = next((x for x in e.modelled_expiries(self.u, session, model) if (x - session).days >= MIN_DAYS_TO_EXPIRY),
                      None)
        if expiry is None:
            return None
        step = e.strike_step(self.u, session, before[-1].close, trade.entry, model)[0]
        lot, lot_basis = e.dated_lot(self.u, expiry, model, self.current_lot)
        contract = e.Contract(f"{self.u}{expiry:%y%b%d}ATM{side}~MODEL", 1, self.u, expiry,
                              atm_strike(trade.entry, step), side, lot)
        t0, t1 = datetime.fromisoformat(trade.entry_at), datetime.fromisoformat(trade.exit_at)
        p0, p1 = self._price(contract, vol, trade.entry, t0), self._price(contract, vol, trade.exit, t1)
        pstop = self._price(contract, vol, trade.stop, t0)
        if not (p0 > pstop > 0):
            return None
        dated, _ = option_charges.schedule_for(self.ctx.costs, session)
        cost = option_charges.costs_for(p0, p1, lot, 1, dated, None, None, contract.tradingsymbol)
        if cost["total"] is None:
            return None
        risk = (p0 - pstop) * lot
        net = (p1 - p0) * lot - cost["total"]
        return {"premium_entry": round(p0, 2), "premium_exit": round(p1, 2), "premium_stop": round(pstop, 2),
                "lot": lot, "lot_basis": lot_basis, "expiry": expiry.isoformat(), "strike": contract.strike,
                "iv_source": found[1], "cost_rupees": cost["total"], "net_rupees": round(net, 2),
                "risk_rupees": round(risk, 2), "net_r": round(net / risk, 4), "cost_r": round(cost["total"] / risk, 4)}


def metrics(rows: list[dict]) -> dict:
    """Every number the report shows, from labelled rows (net_r / net_rupees after costs)."""
    from strategy_lab.stats import bootstrap_ci
    if not rows:
        return {"trades": 0}
    rows = sorted(rows, key=lambda r: r["entry_at"])
    r = [x["net_r"] for x in rows]
    wins, losses = [x for x in r if x > 0], [x for x in r if x <= 0]
    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = -sum(losses) / len(losses) if losses else 0.0
    rupees = [x["net_rupees"] for x in rows]
    peak = cum = dd = 0.0
    streak = longest = 0
    for x in rupees:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
        streak = streak + 1 if x <= 0 else 0
        longest = max(longest, streak)
    pos, neg = sum(x for x in rupees if x > 0), -sum(x for x in rupees if x <= 0)
    lo, hi = bootstrap_ci([SimpleNamespace(session=x["session"], r=x["net_r"]) for x in rows])
    by_session: dict = defaultdict(list)
    for x in rows:
        by_session[x["session"]].append(x["net_r"])
    hold = [(datetime.fromisoformat(x["exit_at"]) - datetime.fromisoformat(x["entry_at"])).total_seconds() / 60
            for x in rows]
    return {"trades": len(rows), "sessions": len(by_session), "win_rate": round(len(wins) / len(r), 4),
            "breakeven_win_rate": round(avg_l / (avg_w + avg_l), 4) if avg_w + avg_l > 0 else None,
            "avg_win_r": round(avg_w, 4), "avg_loss_r": round(-avg_l, 4),
            "mean_net_r": round(sum(r) / len(r), 4), "total_net_r": round(sum(r), 2),
            "mean_net_r_ci95": [lo, hi], "net_rupees_total": round(sum(rupees)), "net_rupees_mean": round(sum(rupees) / len(rupees)),
            "profit_factor": round(pos / neg, 3) if neg > 0 else None, "max_drawdown_rupees": round(dd),
            "longest_losing_streak": longest, "holding_minutes_median": round(median(hold), 1),
            "cost_per_trade_rupees": round(sum(x["cost_rupees"] for x in rows) / len(rows), 1),
            "cost_per_trade_r": round(sum(x["cost_r"] for x in rows) / len(rows), 4),
            "mfe_r_mean": round(sum(x["mfe_r"] for x in rows) / len(rows), 3),
            "mae_r_mean": round(sum(x["mae_r"] for x in rows) / len(rows), 3),
            "underlying_gross_r_mean": round(sum(x["underlying_r"] for x in rows) / len(rows), 4),
            "outcomes": {o: sum(1 for x in rows if x["outcome"] == o) for o in ("TARGET", "STOP", "TIME")}}


def by_key(rows: list[dict], key) -> dict:
    groups: dict = defaultdict(list)
    for x in rows:
        groups[key(x)].append(x["net_r"])
    return {str(k): {"n": len(v), "mean_net_r": round(sum(v) / len(v), 4)} for k, v in sorted(groups.items(), key=str)}


def run(out: Path) -> dict:
    from backtest.core import data_root, engine, load_config
    from backtest.core.data import Cache
    from strategy_lab.user_replay import evaluate
    config = load_config()
    root = data_root(config)
    cache = Cache(root, config)
    ctx = engine.Context(config, cache)
    regime = engine.regime_labeller(ctx)
    report = {"label": LABEL, "rules": {"stop_atr": STOP_ATR, "target_r": TARGET_R,
                                        **dict(zip(("entry_from", "entry_until", "exit_by"), session_times())),
                                        "min_days_to_expiry": MIN_DAYS_TO_EXPIRY,
                                        "slippage_source": ctx.costs.get("slippage_source")},
              "windows": None, "variants": {}}
    rows_out = out / "ema_cross_trades.jsonl"
    with rows_out.open("w", encoding="utf-8") as sink:
        for symbol, underlying in INSTRUMENTS.items():
            bars5 = cache.bars("5minute", symbol)
            leg = OptionLeg(ctx, underlying, symbol)
            windows = development_windows(sorted({b.ts.date().isoformat() for b in bars5}))
            report["windows"] = report["windows"] or {k: (v if not isinstance(v, set) else
                                                          [min(v), max(v), len(v)] if v else None)
                                                      for k, v in windows.items()}
            dev5 = [b for b in bars5 if b.ts.date().isoformat() in windows["development"]]   # holdout never read
            for tf in TIMEFRAMES:
                series = candles(dev5, tf)
                for side in SIDES:
                    for slow in SLOW:
                        for flt in FILTERS:
                            name = f"{symbol}|{tf}|{side}|EMA9/{slow}|{flt}"
                            spec = spec_for(symbol, tf, side, slow, "NONE" if flt == "REGIME" else flt)
                            rows = []
                            for t in evaluate(spec, series):
                                label = regime(date.fromisoformat(t.session))
                                if flt == "REGIME" and label != ("TREND_UP" if side == "CE" else "TREND_DOWN"):
                                    continue
                                priced = leg.price(t, side)
                                if priced is None:
                                    continue
                                part = "selection" if t.session in windows["selection"] else "oos"
                                row = {"variant": name, "part": part, "session": t.session, "entry_at": t.entry_at,
                                       "exit_at": t.exit_at, "outcome": t.outcome, "underlying_r": t.r,
                                       "mfe_r": t.mfe_r, "mae_r": t.mae_r, "regime": label, **priced}
                                rows.append(row)
                                sink.write(json.dumps(row) + "\n")
                            sel = [x for x in rows if x["part"] == "selection"]
                            years = by_key(sel, lambda x: x["session"][:4])
                            vals = [v["mean_net_r"] for v in years.values()]
                            report["variants"][name] = {
                                "selection": metrics(sel), "oos": metrics([x for x in rows if x["part"] == "oos"]),
                                "by_regime_selection": by_key(sel, lambda x: x["regime"]),
                                "walk_forward_years": years,
                                "positive_years": round(sum(v > 0 for v in vals) / len(vals), 3) if vals else None,
                                "worst_year": min(vals) if vals else None}
    (out / "ema_cross_report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = run(out)
    print(json.dumps({k: report["variants"][k]["selection"].get("mean_net_r") for k in report["variants"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
