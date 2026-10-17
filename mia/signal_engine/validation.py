"""T-301: cost-aware walk-forward validation of the signal-engine family (R-088 / T-225 certification ideas).

``python -m signal_engine.validation [--out docs/reviews/2026-10/13-engine-validation.md] [--data-dir D] [--symbols A B]``

This is a STANDALONE REPORT. It does not add the family to ``strategies.yaml`` (that would change the backtest gate's
cache version), does not touch the gate, and changes no engine or trading value. It re-uses:

* the replay of ``signal_engine.replay_report`` (same indicators, rules, state machine, outcome measurement) for the three
  pre-filter variants off / on / on_tag (T-312),
* ``mia/config/costs.yaml`` (``equity_intraday`` for the underlying, the option block for the MODELLED premium leg),
* ``mia/config/validation.yaml`` (holdout fraction, calibration sessions: a calibration session never enters the holdout),
* ``mia/config/backtest.yaml`` (``equity.notional_rupees`` sizing; the ``modelled`` Black-Scholes / expiry-calendar block).

FIXED UP FRONT (before any number was looked at; nothing is tuned afterwards)
-----------------------------------------------------------------------------
* Signals: exactly the committed engine rules; trade = enter at the trigger 5m close on the underlying, stop at the engine's
  invalidation (R = |entry - stop|), exit at +1R or +1.5R (two reported variants), a 1m bar touching stop and target = stop,
  time exit 14:30 at the last 1m close. CE signal = long the underlying, PE signal = short (intraday cash proxy).
* Costs: ``equity_intraday`` block of costs.yaml (brokerage, STT, exchange charge, SEBI fee, stamp duty, GST, slippage per
  side as % of value), applied to ``floor(notional / entry)`` units; cost in R = total cost / (units x R). Index rows use the
  same block as a proxy (an index is not tradable in cash): labelled as such.
* Folds: the chronological development sessions are cut into ``--folds`` contiguous blocks, each reported out of sample
  (nothing is fitted, so the walk-forward answers "is the result stable through time", not "does tuning generalise").
  The final ``holdout_fraction`` of sessions (validation.yaml) is HELD OUT and reported once, separately.
* Statistics: n, hit rate to 1R / 1.5R with the Wilson 95% interval, mean gross R, mean cost R, mean NET R with a
  session-clustered bootstrap 95% interval (whole sessions resampled), break-even hit rate p* = (1 + cost) / (target + 1),
  one-sided bootstrap p-value of "net expectancy <= 0", Holm and Bonferroni across the compared cells.
* Option leg: Black-Scholes premium of the at-the-money contract of the first modelled expiry after the session (realised-
  volatility IV proxy exactly as backtest.yaml ``modelled``), entry at the trigger close, exit at the underlying's exit
  level and time. MODELLED, never real premiums; flat brokerage per lot is NOT included (lot size unknown here).
No order APIs, no credentials, no Kite call; decision support only.
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import math
import os
import random
import sys
import time as _time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional, Sequence

import yaml

import market_schedule

from .bars import to_ist
from .config import DEFAULT_CONFIG, MIA_ROOT, load_config
from .replay_report import (TARGETS_R, TIME_EXIT, VARIANTS, fingerprint, find_data_dir, run_symbol_variants, wilson)
from .warmup import load_minute_history

DEFAULT_OUT = "docs/reviews/2026-10/13-engine-validation.md"
BOOTSTRAP_SAMPLES = 2000
BOOTSTRAP_SEED = 20261006
CI_LEVEL = 0.95
ALPHA = 0.05
DEFAULT_FOLDS = 4
INDEX_NAMES = {"NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE", "NIFTY MID SELECT", "NIFTY NEXT 50"}
CONFIG_DIR = MIA_ROOT / "config"


# --- costs (mirror of the backtest engine's equity_costs; parity is unit-tested) -------------------------------------
def equity_costs(entry: float, exit_price: float, quantity: int, side: str, block: dict) -> dict:
    buy_value, sell_value = (entry * quantity, exit_price * quantity) if side == "BUY" else (exit_price * quantity, entry * quantity)
    turnover = buy_value + sell_value
    brk = block.get("brokerage") or {}
    pct, cap = float(brk.get("pct_per_order", 0.0)), float(brk.get("cap_rupees_per_order", 0.0))

    def per_order(value: float) -> float:
        fee = value * pct / 100.0
        return min(fee, cap) if cap > 0 else fee
    brokerage = per_order(buy_value) + per_order(sell_value)
    stt = (sell_value * float(block.get("stt_sell_pct", 0.0)) + buy_value * float(block.get("stt_buy_pct", 0.0))) / 100.0
    exchange = turnover * float(block.get("nse_txn_pct", 0.0)) / 100.0
    sebi = turnover * float(block.get("sebi_rupees_per_crore", 0.0)) / 1e7
    stamp = buy_value * float(block.get("stamp_buy_pct", 0.0)) / 100.0
    dp = float(block.get("dp_rupees_per_sell", 0.0))
    gst = (brokerage + exchange + sebi) * float(block.get("gst_pct", 0.0)) / 100.0
    slippage = turnover * float(block.get("slippage_pct_per_side", 0.0)) / 100.0
    statutory = brokerage + stt + exchange + sebi + stamp + dp + gst
    return {"brokerage": brokerage, "stt": stt, "exchange": exchange, "sebi": sebi, "stamp": stamp, "gst": gst,
            "slippage": slippage, "statutory_and_broker": statutory, "total": statutory + slippage}


def cost_in_r(entry: float, r_price: float, gross_r: float, side: str, block: dict, notional: float) -> tuple[float, float, int]:
    """(cost in R, cost in rupees, units) of one round trip on the underlying (``side`` CE = long, PE = short)."""
    units = max(1, int(notional // entry))
    s = 1 if side == "CE" else -1
    exit_price = entry + s * gross_r * r_price
    c = equity_costs(entry, exit_price, units, "BUY" if side == "CE" else "SELL", block)["total"]
    return c / (units * r_price), c, units


# --- option leg (MODELLED) -------------------------------------------------------------------------------------------------
def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot: float, strike: float, years: float, vol: float, rate: float, side: str) -> float:
    """Black-Scholes premium (mirror of the idea engine's bs_price; parity is unit-tested)."""
    if years <= 0 or vol <= 0:
        return max(spot - strike, 0.0) if side == "CE" else max(strike - spot, 0.0)
    root = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + vol * vol / 2) * years) / root
    d2 = d1 - root
    disc = strike * math.exp(-rate * years)
    return spot * _ncdf(d1) - disc * _ncdf(d2) if side == "CE" else disc * _ncdf(-d2) - spot * _ncdf(-d1)


def _expiry_weekday(day: date, model: dict) -> int:
    rules = sorted(model.get("expiry_weekday") or [{"from": "2000-01-01", "weekday": 1}], key=lambda r: r["from"])
    wd = rules[0]["weekday"]
    for r in rules:
        if day >= date.fromisoformat(str(r["from"])):
            wd = r["weekday"]
    return int(wd)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _weekly_active(underlying: str, day: date, model: dict) -> bool:
    dated = model.get("weekly_expiries")
    if dated is not None:
        for rng in (dated or {}).get(underlying) or []:
            stop = date.fromisoformat(str(rng["to"])) if rng.get("to") else None
            if day >= date.fromisoformat(str(rng["from"])) and (stop is None or day <= stop):
                return True
        return False
    return underlying in set(model.get("weekly_expiry_underlyings") or [])


def _previous_trading_day(day: date, holidays: dict | None = None) -> date:
    """Mirror of the backtest engine's previous_trading_day (T-377: expiry on a holiday moves to the previous trading day)."""
    if holidays is None:
        holidays = market_schedule.load().holidays
    while day.weekday() >= 5 or day.isoformat() in (holidays.get(day.year) or ()):
        day -= timedelta(days=1)
    return day


def modelled_expiries(underlying: str, session: date, model: dict, months: int = 3,
                      holidays: dict | None = None) -> list[date]:
    """Mirror of the backtest engine's modelled_expiries (parity unit-tested)."""
    out = set()
    year, month = session.year, session.month
    for _ in range(months + 1):
        out.add(_last_weekday(year, month, _expiry_weekday(date(year, month, 1), model)))
        month, year = (1, year + 1) if month == 12 else (month + 1, year)
    day = session
    for _ in range(42):
        if day.weekday() == _expiry_weekday(day, model) and _weekly_active(underlying, day, model):
            out.add(day)
        day += timedelta(days=1)
    return sorted(e for e in {_previous_trading_day(d, holidays) for d in out} if e >= session)


def atm_strike(spot: float, step: float) -> float:
    """T-967: mirror of insight_data.options.atm_strike (the one ATM rule: an exact midpoint goes to the higher strike;
    Python round() is half-to-even). The engine imports no other service, so the rule is mirrored and parity-tested."""
    from decimal import ROUND_HALF_UP, Decimal

    units = (Decimal(repr(float(spot))) / Decimal(repr(float(step)))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return float(units * Decimal(repr(float(step))))


def nice_step(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = 10 ** math.floor(math.log10(value))
    for m in (1, 2, 2.5, 5, 10):
        if value <= m * exponent * 1.25:
            return m * exponent
    return 10 * exponent


def realised_vol(closes: Sequence[float], model: dict) -> Optional[float]:
    n = int(model.get("realised_vol_lookback_sessions", 20))
    cl = list(closes)[-(n + 1):]
    if len(cl) < max(5, n // 2):
        return None
    rets = [math.log(b / a) for a, b in zip(cl, cl[1:]) if a > 0 and b > 0]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    vol = math.sqrt(var * float(model.get("sessions_per_year", 252))) * float(model.get("realised_vol_multiplier", 1.0))
    return min(max(vol, float(model.get("iv_floor", 0.1))), float(model.get("iv_cap", 1.2)))


_PER_UNIT_SCALE = 100_000   # notional units: per-unit charges from the one formula without paise rounding mattering


def option_costs(entry: float, exit_price: float, cfg: dict, symbol: str | None = None) -> float | None:
    """Per-unit round-trip cost of buying at ``entry`` and selling at ``exit_price`` (costs.yaml option block, fallback
    slippage, WITHOUT the flat per-lot brokerage). Charges come from the one formula ``option_charges.charges``
    (T-955: SENSEX/BANKEX take the BSE rate; a missing rate gives None, never 0), evaluated on a notional
    ``_PER_UNIT_SCALE`` units so the contract-note paise rounding does not distort a per-unit figure."""
    import option_charges

    out = option_charges.charges(entry * _PER_UNIT_SCALE, exit_price * _PER_UNIT_SCALE, cfg, 0, None, symbol)
    if out is None:
        return None
    slip = cfg.get("slippage") or {}
    floor = float(slip.get("min_rupees_per_unit_per_side", 0.0))
    slippage = sum(max(px * float(slip.get("fallback_pct_of_premium_per_side", 0.0)) / 100.0, floor)
                   for px in (entry, exit_price))
    return out["total"] / _PER_UNIT_SCALE + slippage


class OptionModel:
    """Expiry calendar / strike grid / IV proxy of backtest.yaml ``engine.modelled`` (local mirrors of the backtest helpers)."""

    def __init__(self, bt_cfg: dict, opt_costs: dict):
        self.model = dict(bt_cfg["engine"]["modelled"])
        self.rate = float(self.model["risk_free_rate"])
        self.step_pct = float(self.model.get("fallback_strike_step_pct", 1.0))
        self.index_names = {v: k for k, v in (bt_cfg.get("fetch", {}).get("index_symbols") or {}).items()}
        self.costs = dict(opt_costs)

    def underlying_name(self, symbol: str) -> str:
        return self.index_names.get(symbol, symbol)

    def trade(self, symbol: str, session: date, daily_closes: Sequence[float], entry_ts: datetime, side: str, entry: float,
              exit_price: float, minutes: float) -> Optional[dict]:
        vol = realised_vol(daily_closes, self.model)
        if vol is None or entry <= 0:
            return None
        expiries = [e for e in modelled_expiries(self.underlying_name(symbol), session, self.model) if e > session]
        if not expiries:
            return None
        step = nice_step(entry * self.step_pct / 100.0)
        strike = atm_strike(entry, step)   # T-967: the one ATM rule (an exact midpoint goes to the higher strike)
        opt = "CE" if side == "CE" else "PE"
        close = market_schedule.option_expiry_at(expiries[0])     # T-360: schedule (15:30, XD-007)
        t0 = max((close - entry_ts).total_seconds() / (365 * 86400), 1e-6)
        t1 = max((close - (entry_ts + timedelta(minutes=minutes))).total_seconds() / (365 * 86400), 1e-6)
        p0 = bs_price(entry, strike, t0, vol, self.rate, opt)
        p1 = bs_price(exit_price, strike, t1, vol, self.rate, opt)
        if p0 <= 0.05:                                              # below one tick: no sensible fill
            return None
        cost = option_costs(p0, max(p1, 0.0), self.costs, self.underlying_name(symbol))   # T-955: BSE fee for SENSEX
        if cost is None:                                            # charges unknown: no fabricated net
            return None
        return {"p0": p0, "p1": p1, "net_pct": 100.0 * (p1 - p0 - cost) / p0, "gross_pct": 100.0 * (p1 - p0) / p0}


# --- config / split (mirrors of the outcomes cost loader and the splits module; no cross-service import) -------------------
def load_costs(path: Optional[Path] = None) -> dict:
    raw = Path(path or CONFIG_DIR / "costs.yaml").read_bytes()
    cfg = yaml.safe_load(raw) or {}
    cfg["config_version"] = hashlib.sha256(raw).hexdigest()[:12]
    return cfg


def load_validation(path: Optional[Path] = None) -> dict:
    return yaml.safe_load(Path(path or CONFIG_DIR / "validation.yaml").read_text(encoding="utf-8")) or {}


def calibration_sessions(validation: dict) -> list[str]:
    return sorted(str(s)[:10] for s in (validation.get("split") or {}).get("calibration_sessions") or [])


def chronological_split(sessions: Sequence[str], validation: dict) -> tuple[list, list]:
    """Mirror of the splits module: newest ceil(n x holdout_fraction) sessions are holdout candidates; calibration sessions
    among them move to development (a looked-at session is never holdout)."""
    frac = float(validation["split"]["holdout_fraction"])
    ordered = sorted(set(sessions))
    n = len(ordered)
    if n < 2:
        return ordered, []
    k = min(max(math.ceil(n * frac - 1e-9), 1), n - 1)
    dev, hold = ordered[: n - k], ordered[n - k:]
    seen = set(calibration_sessions(validation))
    dev += [s for s in hold if s in seen]
    return dev, [s for s in hold if s not in seen]


# --- statistics ------------------------------------------------------------------------------------------------------------
def bootstrap_mean(rows: Sequence[tuple[str, float]], key: str, samples: int = BOOTSTRAP_SAMPLES, seed: int = BOOTSTRAP_SEED,
                   level: float = CI_LEVEL) -> dict:
    """Session-clustered bootstrap of the mean: whole sessions are resampled (ratio of sums). Seeded by ``seed`` and the cell
    key. ``p`` = share of resampled means <= 0 (one-sided test of 'expectancy <= 0'; floor 1/(samples+1))."""
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for sess, v in rows:
        sums[sess] += v
        counts[sess] += 1
    order = sorted(sums)
    if not order:
        return {"lo": None, "hi": None, "p": None}
    s = [sums[k] for k in order]
    c = [counts[k] for k in order]
    rng = random.Random(int(hashlib.sha256(f"{seed}|{key}".encode()).hexdigest()[:16], 16))
    n = len(order)
    means = []
    for _ in range(samples):
        tot = cnt = 0
        for _i in range(n):
            j = rng.randrange(n)
            tot += s[j]
            cnt += c[j]
        means.append(tot / cnt)
    means.sort()
    a = (1.0 - level) / 2.0
    lo, hi = means[int(a * (samples - 1))], means[int((1.0 - a) * (samples - 1))]
    p = (sum(1 for m in means if m <= 0) + 1) / (samples + 1)
    return {"lo": lo, "hi": hi, "p": p}


def holm(pvals: dict, alpha: float = ALPHA) -> dict:
    """Holm step-down: {key: (adjusted p, rejected)}. Keys with p None are not tested."""
    items = sorted(((k, p) for k, p in pvals.items() if p is not None), key=lambda kv: kv[1])
    m = len(items)
    out, running, stop = {}, 0.0, False
    for i, (k, p) in enumerate(items):
        adj = min(1.0, (m - i) * p)
        running = max(running, adj)
        out[k] = (running, (not stop) and running <= alpha)
        stop = stop or running > alpha
    return out


def bonferroni(pvals: dict, alpha: float = ALPHA) -> dict:
    m = sum(1 for p in pvals.values() if p is not None)
    return {k: (min(1.0, p * m), min(1.0, p * m) <= alpha) for k, p in pvals.items() if p is not None}


def cell_stats(rows: Sequence[dict], target: float, key: str, samples: int = BOOTSTRAP_SAMPLES) -> dict:
    """Statistics of one (variant, target, period) cell. Rows are trade dicts from ``build_trades``."""
    t = str(target)
    use = [r for r in rows if t in r["t"]]
    n = len(use)
    hits = sum(1 for r in use if r["t"][t]["hit"])
    lo, hi = wilson(hits, n)
    nets = [(r["session"], r["t"][t]["net_r"]) for r in use]
    boot = bootstrap_mean(nets, key, samples)
    gross = sum(r["t"][t]["gross_r"] for r in use) / n if n else None
    cost = sum(r["t"][t]["cost_r"] for r in use) / n if n else None
    be = (1.0 + cost) / (target + 1.0) if cost is not None else None
    return {"n": n, "sessions": len({r["session"] for r in use}), "hits": hits, "hit": hits / n if n else None, "wilson_lo": lo,
            "wilson_hi": hi, "gross_r": gross, "cost_r": cost, "net_r": (sum(v for _, v in nets) / n) if n else None,
            "ci_lo": boot["lo"], "ci_hi": boot["hi"], "p": boot["p"], "breakeven": be,
            "rupees": (sum(r["t"][t]["rupees"] for r in use) / n) if n else None}


def option_stats(rows: Sequence[dict], target: float, key: str, samples: int = BOOTSTRAP_SAMPLES) -> dict:
    t = str(target)
    use = [r for r in rows if r["t"].get(t, {}).get("opt")]
    vals = [(r["session"], r["t"][t]["opt"]["net_pct"]) for r in use]
    boot = bootstrap_mean(vals, key, samples)
    n = len(vals)
    return {"n": n, "gross_pct": (sum(r["t"][t]["opt"]["gross_pct"] for r in use) / n) if n else None,
            "net_pct": (sum(v for _, v in vals) / n) if n else None, "ci_lo": boot["lo"], "ci_hi": boot["hi"],
            "wins": sum(1 for _, v in vals if v > 0)}


# --- trade table -----------------------------------------------------------------------------------------------------------
def build_trades(signals: Iterable[dict], block: dict, notional: float, option: Optional[OptionModel] = None,
                 symbol: str = "", daily_closes: Optional[dict] = None, is_index: bool = False) -> list[dict]:
    """One row per measurable signal: ``t[target] = {hit, gross_r, cost_r, net_r, rupees, opt}`` (gross R from the replay's
    outcome measurement, costs from costs.yaml; the option leg only when ``option`` is given)."""
    out = []
    for sig in signals:
        o = sig["outcome"]
        if o["status"] != "OK":
            continue
        entry, r_price, side = float(sig["entry"]), float(o["r_price"]), sig["side"]
        sess = sig["session"]
        row = {"session": sess, "symbol": sig["symbol"], "side": side, "index": is_index, "t": {}}
        for tgt in TARGETS_R:
            tt = o["targets"][str(tgt)]
            g = float(tt["r"])
            c_r, c_rs, units = cost_in_r(entry, r_price, g, side, block, notional)
            cell = {"hit": tt["outcome"] == "TARGET", "gross_r": g, "cost_r": c_r, "net_r": g - c_r,
                    "rupees": (g * r_price * units) * 1.0 - c_rs, "opt": None}
            if option is not None and daily_closes is not None:
                d = date.fromisoformat(sess)
                prior = [c for k, c in sorted(daily_closes.items()) if k < d]
                s = 1 if side == "CE" else -1
                try:
                    cell["opt"] = option.trade(symbol, d, prior, datetime.fromisoformat(sig["close_ts"]), side, entry,
                                               entry + s * g * r_price, float(tt["minutes"]))
                except Exception:                                    # a malformed row must not stop the report
                    cell["opt"] = None
            row["t"][str(tgt)] = cell
        out.append(row)
    return out


def make_folds(dev_sessions: Sequence[str], k: int) -> list[list[str]]:
    dev = sorted(dev_sessions)
    k = max(1, min(k, len(dev)))
    size, extra = divmod(len(dev), k)
    out, i = [], 0
    for j in range(k):
        n = size + (1 if j < extra else 0)
        out.append(dev[i:i + n])
        i += n
    return [f for f in out if f]


# --- report ----------------------------------------------------------------------------------------------------------------
def _pct(x: Optional[float], d: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def _num(x: Optional[float], d: int = 3) -> str:
    return "n/a" if x is None else f"{x:+.{d}f}"


def _table(head: Sequence[str], rows: Sequence[Sequence]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def _row(label: str, st: dict) -> list:
    ci = f"[{_num(st['ci_lo'])}, {_num(st['ci_hi'])}]" if st["ci_lo"] is not None else "n/a"
    return [label, st["n"], st["sessions"], f"{_pct(st['hit'])} [{_pct(st['wilson_lo'])} - {_pct(st['wilson_hi'])}]",
            _pct(st["breakeven"]), _num(st["gross_r"]), _num(st["cost_r"]).lstrip("+"), _num(st["net_r"]), ci,
            "n/a" if st["rupees"] is None else f"{st['rupees']:+.0f}"]


CELL_HEAD = ["Cell", "n", "Sessions", "Hit rate [Wilson 95%]", "Break-even rate", "Gross R", "Cost R", "Net R", "Net R bootstrap 95%",
             "Net Rs / trade"]


def verdict_line(name: str, st: dict) -> str:
    if st["n"] == 0:
        return f"{name}: no trades."
    sign = "NEGATIVE" if st["net_r"] < 0 else "positive"
    ci = ("the interval is entirely below zero" if st["ci_hi"] < 0 else
          "the interval includes zero (not distinguishable from no edge)" if st["ci_lo"] <= 0 else "the interval is above zero")
    return f"{name}: mean net R {_num(st['net_r'])} ({sign}) after costs, n={st['n']}; {ci}."


def build_report(*, cells: dict, dev: list[str], hold: list[str], folds: list[list[str]], variants: Sequence[tuple],
                 costs_cfg: dict, notional: float, n_symbols: int, n_signals: dict, opt_stats: dict, opt_available: bool,
                 opt_skipped: dict, args_line: str, data_dir: str, data_fp: str, yaml_sha: str, costs_sha: str, cfg_hash: str,
                 elapsed_s: float, samples: int, calibration: Sequence[str], stocks_only: dict) -> str:
    out: list[str] = []
    w = out.append
    names = [v[0] for v in variants]
    eq = costs_cfg["equity_intraday"]
    w("# Signal engine: cost-aware walk-forward validation (T-301) - REPLAY, UNPROVEN, observe-only\n")
    w("> **Status: REPLAY data on a few weeks of one market regime. Not live recommendations. The family stays UNPROVEN and "
      "observe-only (not in `strategies.yaml`, backtest gate unchanged). Every rule and cost value was fixed before the numbers "
      "were read; nothing was tuned. The option leg is MODELLED, never real premiums.**\n")
    w("## 1. Verdict (computed from the data below)\n")
    for t in TARGETS_R:
        for v in names:
            w(f"- {verdict_line(f'`{v}` to {t:g}R, development', cells[('dev', v, t)])}")
    w("")
    for t in TARGETS_R:
        for v in names:
            w(f"- {verdict_line(f'`{v}` to {t:g}R, HELD-OUT final period', cells[('hold', v, t)])}")
    neg = [(p, v, t) for (p, v, t), st in cells.items() if st["n"] and st["net_r"] < 0]
    w(f"\nIn {len(neg)} of {len(cells)} cells the mean net R after costs is negative"
      + (" - **after-cost expectancy is negative; there is no evidence of a tradable edge.**" if neg else "."))
    w("The family remains UNPROVEN; this report is evidence for a human and approves nothing.\n")
    w("## 2. Rules and cost model (fixed up front)\n")
    w("- **Signals:** the committed `mia/config/signal_engine.yaml` rules, replayed by `signal_engine.replay_report` "
      f"(config hash `{cfg_hash}`), for the three pre-filter variants: "
      + "; ".join(f"`{v[0]}` = {v[1]}" for v in variants) + ".")
    w("- **Trade (underlying):** enter at the trigger 5m close; stop at the engine's invalidation, R = |entry - stop|; exit at +1R "
      "or +1.5R (reported separately); a 1m bar touching stop and target counts as the stop; unresolved trades are closed at "
      f"the last 1m close before {TIME_EXIT:%H:%M} IST. CE signal = long, PE signal = short (intraday cash proxy for the "
      "option the family would buy). Signals with no later bar or R <= 0 are excluded.")
    w(f"- **Costs (underlying), `costs.yaml` `equity_intraday`, as_of `{costs_cfg.get('as_of')}`, file hash `{costs_sha}`:** brokerage "
      f"{eq['brokerage']['pct_per_order']}% per order capped at Rs {eq['brokerage']['cap_rupees_per_order']} x "
      f"{eq['brokerage']['orders_per_round_trip']} orders, STT {eq['stt_sell_pct']}% on sell value, NSE exchange charge "
      f"{eq['nse_txn_pct']}%, SEBI Rs {eq['sebi_rupees_per_crore']}/crore, stamp duty {eq['stamp_buy_pct']}% on buy value, "
      f"GST {eq['gst_pct']}% on brokerage + exchange + SEBI, slippage/spread {eq['slippage_pct_per_side']}% of value per side. "
      "costs.yaml records that the equity block was recalled, not re-fetched, and its slippage is an UNCALIBRATED estimate; "
      "verify both before relying on these numbers.")
    w(f"- **Sizing for costs:** floor(Rs {notional:,.0f} / entry) units (`backtest.yaml` `equity.notional_rupees`); cost in R = "
      "total cost / (units x R). Index rows (NIFTY ...) use the same block as a proxy because an index is not tradable in cash; "
      "a futures vehicle would cost less. Results for single stocks only are in section 4.")
    w("- **Walk-forward:** nothing is fitted (all parameters are the committed ones), so the folds test stability through time. "
      f"Development sessions are cut into {len(folds)} contiguous out-of-sample blocks; the final {len(hold)} sessions are held "
      f"out (`validation.yaml` holdout fraction; calibration sessions {', '.join(calibration) or 'none'} can never be holdout) and "
      "are evaluated once.")
    w(f"- **Intervals:** Wilson 95% for hit rates; session-clustered bootstrap ({samples} resamples, whole sessions, seed "
      f"{BOOTSTRAP_SEED}) for mean net R. Signals of one session are correlated (one market), so even clustered intervals are "
      "optimistic about independence across days.")
    w("- **Break-even hit rate:** p* = (1 + mean cost R) / (target + 1), assuming a win pays the target and a loss costs 1R "
      "(time exits make this approximate).\n")
    w("## 3. Data and split\n")
    w(f"- {n_symbols} symbol files; sessions with signals possible: {len(dev) + len(hold)} "
      f"({(dev + hold)[0] if dev + hold else 'n/a'} to {(dev + hold)[-1] if dev + hold else 'n/a'}).")
    w(f"- Development: {len(dev)} sessions ({dev[0] if dev else 'n/a'} to {dev[-1] if dev else 'n/a'}); held out: {len(hold)} sessions "
      f"({hold[0] if hold else 'n/a'} to {hold[-1] if hold else 'n/a'}).")
    w("- Folds: " + "; ".join(f"F{i + 1} {f[0]} to {f[-1]} ({len(f)})" for i, f in enumerate(folds)) + ".")
    w("- Signals per variant (measurable): " + ", ".join(f"`{k}` {v}" for k, v in n_signals.items()) + ".\n")
    w("## 4. Results after costs\n")
    for t in TARGETS_R:
        w(f"### Target {t:g}R\n")
        rows = []
        for v in names:
            rows.append(_row(f"`{v}` development (all folds)", cells[("dev", v, t)]))
            for i in range(len(folds)):
                rows.append(_row(f"`{v}` fold F{i + 1}", cells[(f"F{i + 1}", v, t)]))
            rows.append(_row(f"`{v}` HELD OUT", cells[("hold", v, t)]))
        w(_table(CELL_HEAD, rows) + "\n")
    w("### Single stocks only (index proxy rows removed), 1R target\n")
    w(_table(CELL_HEAD, [_row(f"`{v}` {p}", stocks_only[(p, v)]) for v in names for p in ("development", "held out")]) + "\n")
    w("### Break-even comparison\n")
    rows = []
    for t in TARGETS_R:
        for v in names:
            for p, lab in (("dev", "development"), ("hold", "held out")):
                st = cells[(p, v, t)]
                if st["n"]:
                    verdict = ("hit-rate interval entirely ABOVE break-even" if st["wilson_lo"] > st["breakeven"] else
                               "interval entirely BELOW break-even" if st["wilson_hi"] < st["breakeven"] else
                               "interval contains break-even")
                    rows.append([f"`{v}` {t:g}R {lab}", _pct(st["hit"]), f"{_pct(st['wilson_lo'])} - {_pct(st['wilson_hi'])}",
                                 _pct(st["breakeven"]), verdict])
    w(_table(["Cell", "Observed hit rate", "Wilson 95%", "Break-even rate", "Comparison"], rows) + "\n")
    w("## 5. Multiple testing\n")
    w(f"Six hypotheses 'net expectancy <= 0' were compared (3 pre-filter variants x 2 targets), once on development and once on "
      f"the held-out period. One-sided session-clustered bootstrap p-values, Holm step-down and Bonferroni adjusted over m = 6 "
      f"(alpha {ALPHA}). A cell 'rejects' only if its adjusted p <= alpha AND its mean net R is positive.\n")
    rows = []
    for p, lab in (("dev", "development"), ("hold", "held out")):
        pv = {(v, t): cells[(p, v, t)]["p"] for v in names for t in TARGETS_R}
        h, b = holm(pv), bonferroni(pv)
        for (v, t), raw in pv.items():
            if raw is None:
                continue
            pos = cells[(p, v, t)]["net_r"] > 0
            rows.append([f"`{v}` {t:g}R {lab}", _num(cells[(p, v, t)]["net_r"]), f"{raw:.4f}", f"{h[(v, t)][0]:.4f}",
                         f"{b[(v, t)][0]:.4f}", "REJECTED (edge)" if (h[(v, t)][1] and pos) else "not rejected"])
    w(_table(["Cell", "Net R", "Raw p", "Holm p", "Bonferroni p", "H0 'expectancy <= 0'"], rows) + "\n")
    w("## 6. Option leg (MODELLED, not real premiums)\n")
    if not opt_available:
        w("The option model could not be loaded in this environment (`backtest.yaml` `engine.modelled` is missing or malformed): "
          "the option leg is UNAVAILABLE here.\n")
    else:
        w("Black-Scholes premium of the at-the-money contract (strike grid and expiry calendar from `backtest.yaml` `modelled`, "
          "first expiry after the session, IV = realised-volatility proxy x multiplier from that block), bought at the trigger "
          "close and sold when the underlying reaches its exit level (or at 14:30). Option costs: `costs.yaml` option block "
          "without the flat brokerage (Rs 20 x 2 + GST per lot is extra and depends on the lot size, which is not modelled "
          "here). It misses IV change, skew, spread beyond the configured slippage and expiry-day gamma. Descriptive, "
          "outside the multiple-testing family.\n")
        rows = []
        for t in TARGETS_R:
            for v in names:
                for p, lab in (("dev", "development"), ("hold", "held out")):
                    st = opt_stats[(p, v, t)]
                    rows.append([f"`{v}` {t:g}R {lab} MODELLED", st["n"], f"{_num(st['gross_pct'], 2)}%", f"{_num(st['net_pct'], 2)}%",
                                 "n/a" if st["ci_lo"] is None else f"[{_num(st['ci_lo'], 2)}%, {_num(st['ci_hi'], 2)}%]"])
        w(_table(["Cell", "n", "Gross % of premium", "Net % of premium", "Net bootstrap 95%"], rows) + "\n")
        if opt_skipped:
            w("Signals without a modelled option (no volatility history, no expiry or premium below one tick): "
              + ", ".join(f"`{k}` {v}" for k, v in opt_skipped.items()) + ".\n")
    w("## 7. Limitations\n")
    for line in (
            "A few weeks of one regime; autocorrelated signals; the held-out period is short, so its intervals are wide and a "
            "'not rejected' there is weak evidence either way.",
            "The underlying proxy is not the traded instrument: real option premiums, spreads and IV changes are not observed "
            "(MODELLED only), and index rows use an equity cost proxy.",
            "costs.yaml slippage is an uncalibrated estimate and the equity tariff was recalled, not re-fetched.",
            "No parameter was optimised, so there is no in-sample/out-of-sample gap to measure; the folds only show stability.",
            "Reference screenshots and replay results are comparison evidence, not verified broker executions.",
            "Selection among variants and targets is controlled by Holm/Bonferroni only for the six compared cells, not for "
            "the earlier design choices of the engine."):
        w(f"- {line}")
    w("\n## 8. Reproducibility\n")
    w("```")
    w(args_line)
    w("```")
    w(f"- signal_engine.yaml sha256 `{yaml_sha}`; costs.yaml `{costs_sha}`; data `{data_dir}` fingerprint `{data_fp}`; elapsed "
      f"{elapsed_s:.0f}s.\n")
    w("**The signal family stays UNPROVEN and observe-only. This report changes no engine value, no gate and no config.**")
    return "\n".join(out).rstrip() + "\n"


def _daily_closes(bars) -> dict:
    last: dict = {}
    for b in sorted(bars, key=lambda x: x.ts_open):
        last[to_ist(b.ts_open).date()] = b.c
    return last


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--data-dir")
    ap.add_argument("--config")
    ap.add_argument("--symbols", nargs="*")
    ap.add_argument("--folds", type=int, default=DEFAULT_FOLDS)
    ap.add_argument("--bootstrap-samples", type=int, default=BOOTSTRAP_SAMPLES)
    args = ap.parse_args(argv)

    from .replay_report import variant_configs
    t0 = _time.monotonic()
    cfg = load_config(args.config)
    cfgs = variant_configs(cfg)
    costs = load_costs()
    bt = yaml.safe_load((CONFIG_DIR / "backtest.yaml").read_text(encoding="utf-8"))
    notional = float(bt["engine"]["equity"]["notional_rupees"])
    block = costs["equity_intraday"]
    option: Optional[OptionModel] = None
    try:
        option = OptionModel(bt, costs)
    except Exception:
        option = None
    data_dir = find_data_dir(args.data_dir)
    files = sorted(data_dir.glob("*.json"))
    if args.symbols:
        want = {s.upper().replace(" ", "_") for s in args.symbols}
        files = [f for f in files if f.stem.upper() in want]
    if not files:
        raise SystemExit("no symbol files selected")
    from .collector import _history_header
    trades: dict = {name: [] for name in cfgs}
    warm_any: set = set()
    opt_skipped: dict = {name: 0 for name in cfgs}
    n_symbols = 0
    for f in files:
        bars = load_minute_history(f, date(2100, 1, 1))
        if not bars:
            continue
        n_symbols += 1
        hdr = _history_header(f) or {}
        is_index = hdr.get("kind") == "INDEX" or bars[0].symbol in INDEX_NAMES
        closes = _daily_closes(bars)
        for name, res in run_symbol_variants(f.stem, bars, cfgs, None).items():
            warm_any.update(res.warm_sessions)
            rows = build_trades(res.signals, block, notional, option, bars[0].symbol, closes, is_index)
            opt_skipped[name] += sum(1 for r in rows if option is not None and r["t"][str(TARGETS_R[0])]["opt"] is None)
            trades[name].extend(rows)
    sessions = sorted(warm_any)
    validation = load_validation()
    calib = calibration_sessions(validation)
    dev, hold = chronological_split(sessions, validation)
    folds = make_folds(dev, args.folds)
    periods = {"dev": set(dev), "hold": set(hold), **{f"F{i + 1}": set(fs) for i, fs in enumerate(folds)}}
    cells, opt_cells, stocks_only = {}, {}, {}
    S = args.bootstrap_samples
    for name in cfgs:
        for per, ses in periods.items():
            rows = [r for r in trades[name] if r["session"] in ses]
            for t in TARGETS_R:
                cells[(per, name, t)] = cell_stats(rows, t, f"{per}|{name}|{t}", S)
                if per in ("dev", "hold"):
                    opt_cells[(per, name, t)] = option_stats(rows, t, f"opt|{per}|{name}|{t}", S)
        for per, lab in (("dev", "development"), ("hold", "held out")):
            rows = [r for r in trades[name] if r["session"] in periods[per] and not r["index"]]
            stocks_only[(lab, name)] = cell_stats(rows, 1.0, f"stock|{per}|{name}", S)
    yaml_path = Path(args.config or os.environ.get("MIA_SIGNAL_ENGINE_CONFIG") or DEFAULT_CONFIG)
    cmd = ("python -m signal_engine.validation --out " + args.out + (f" --data-dir \"{args.data_dir}\"" if args.data_dir else "")
           + (" --symbols " + " ".join(args.symbols) if args.symbols else "") + f" --folds {args.folds}")
    text = build_report(
        cells=cells, dev=dev, hold=hold, folds=folds, variants=VARIANTS, costs_cfg=costs, notional=notional,
        n_symbols=n_symbols, n_signals={k: len(v) for k, v in trades.items()}, opt_stats=opt_cells, opt_available=option is not None,
        opt_skipped={k: v for k, v in opt_skipped.items() if v}, args_line="cd /mnt/d/Projects/MarketMind/mia && "
        "/opt/marketmind/mia/.venv/bin/" + cmd, data_dir=str(data_dir).replace("\\", "/"), data_fp=fingerprint(files),
        yaml_sha=hashlib.sha256(yaml_path.read_bytes()).hexdigest()[:16], costs_sha=costs["config_version"], cfg_hash=cfg.hash,
        elapsed_s=_time.monotonic() - t0, samples=S, calibration=calib, stocks_only=stocks_only)
    out = Path(args.out)
    if not out.is_absolute():
        out = MIA_ROOT.parent / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {out} ({', '.join(f'{k}: {len(v)}' for k, v in trades.items())} measurable signals, {_time.monotonic() - t0:.0f}s)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
