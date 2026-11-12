"""T-3411 (owner 12 Nov 2026): what Kite's continuous futures day history (T-3393, ``Cache.continuous_futures``) adds to the backtest.

RESEARCH ONLY, paper, not advice. Reads a data root READ ONLY (run it on a copied folder: ``--root``), writes one JSON body to ``--out``.

Three reads, each labelled:

* coverage: per underlying, the futures day bars the backtest held before (none of an expired contract) against the continuous series
  now; the expired monthly contracts its span covers (modelled monthly expiries, ``backtest.core.engine``); gaps against the NIFTY 50
  session calendar; zero-volume and zero-OI bars.
* roll steps: the futures-over-cash basis step on the roll day (Kite's series switches contract on the first session after the monthly
  expiry) against every other day, and the months whose largest step near the expiry is not on the modelled roll day (a calendar the
  model may have wrong: UNVERIFIED, a lead only).
* before / after (pre-registered: ``studies/t3411_continuous_futures_before_after_preregistration.json``): research_rules.yaml day rules,
  unchanged (``oscillator_rules.trades``), on the cash / index day bars (BEFORE), on the stored futures bars (AFTER_RAW) and on the same
  bars ratio back-adjusted at each roll day (AFTER_ADJUSTED), development sessions only (the research holdout is never read).
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path

SPOT_OF_INDEX = {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FIN SERVICE", "MIDCPNIFTY": "NIFTY MID SELECT"}
CALENDAR = "NIFTY 50"
ADJUSTED_LABEL = "SPOT_REFERENCED_RATIO_ADJUSTED"
NEAR_EXPIRY_SESSIONS = 3          # the window (sessions each side of the modelled roll day) where a misplaced roll step is looked for
ANOMALY_STEP_PCT = 1.0            # a non-roll day whose basis moved more than this (%): listed as a basis anomaly (data-quality lead)
CORPORATE_ACTION_STEP_PCT = 10.0  # a basis step this large is no market move: an unadjusted split / bonus in the futures series
FIT_TOLERANCE_PCT = 0.05          # pre-registered: control mean net RAW vs ADJUSTED within this -> usable as stored
RULES = {
    "XO_SMA_50_200": {"signal": "cross", "fast": "sma:50", "slow": "sma:200"},
    "OSC_RSI_30_70": {"signal": "level", "series": "rsi:14", "long_up": 30, "short_down": 70},
    "CONTROL_EVERY3": {"signal": "control", "every": 3},
}
SERIES = ("BEFORE", "AFTER_RAW", "AFTER_ADJUSTED")


# ------------------------------------------------------------------------------------------------- calendar

def monthly_expiries(underlying: str, first: date, last: date, model: dict, holidays: dict | None = None) -> list[date]:
    """The modelled monthly expiries of ``underlying`` from ``first``'s month to ``last``'s month (holiday -> previous trading day)."""
    from backtest.core.engine import expiry_weekday, last_weekday, previous_trading_day
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        wd = expiry_weekday(date(y, m, 1), model, underlying, "monthly")
        out.append(previous_trading_day(last_weekday(y, m, wd), holidays))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def roll_days(sessions: list[date], expiries: list[date]) -> list[date]:
    """The first held session strictly after each expiry (Kite's continuous series has switched contract by then)."""
    out = []
    for e in expiries:
        nxt = next((s for s in sessions if s > e), None)
        if nxt is not None and (not out or out[-1] != nxt):
            out.append(nxt)
    return out


def expired_in_span(expiries: list[date], first: date, today: date) -> int:
    """Monthly contracts whose whole life as the near month ended inside the series: expiry on or after ``first``, before ``today``."""
    return sum(1 for e in expiries if first <= e < today)


# ------------------------------------------------------------------------------------------------- coverage and roll steps

def coverage(fut, calendar: list[date], raw_rows: list | None = None) -> dict:
    """Span, bars, years, gaps against ``calendar`` inside the span; zero-volume bars; zero / missing OI bars from the raw rows."""
    if not fut:
        return {"bars": 0}
    days = [b.session for b in fut]
    held = set(days)
    inside = [d for d in calendar if days[0] <= d <= days[-1]]
    gaps = [d for d in inside if d not in held]
    oi = [r[6] if len(r) > 6 else None for r in (raw_rows or [])]
    first_oi = next((str(r[0])[:10] for r in (raw_rows or []) if len(r) > 6 and r[6]), None)
    return {"from": days[0].isoformat(), "to": days[-1].isoformat(), "bars": len(fut),
            "years": round((days[-1] - days[0]).days / 365.25, 2), "calendar_years": sorted({d.year for d in days}),
            "gaps": len(gaps), "gap_sample": [d.isoformat() for d in gaps[:5]],
            "zero_volume_bars": sum(1 for b in fut if not b.volume),
            "oi_zero_or_missing": sum(1 for v in oi if not v) if raw_rows else None, "oi_from": first_oi}


def basis_steps(fut, spot) -> dict[date, float]:
    """session -> the day's step of the futures-over-cash basis, in % (futures close-to-close move less the cash one, both held)."""
    s = {b.session: b.close for b in spot}
    out, prev = {}, None
    for b in fut:
        c = s.get(b.session)
        if c is None or c <= 0:
            prev = None
            continue
        basis = b.close / c - 1
        if prev is not None:
            out[b.session] = (basis - prev) * 100
        prev = basis
    return out


def _median(v: list[float]) -> float | None:
    if not v:
        return None
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def _pct(v: list[float], q: float) -> float | None:
    if not v:
        return None
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))]


def roll_report(steps: dict[date, float], rolls: list[date]) -> dict:
    """Roll-day steps against the rest, and the months whose largest step within NEAR_EXPIRY_SESSIONS of the roll day is elsewhere."""
    days = sorted(steps)
    on = [steps[d] for d in rolls if d in steps]
    roll_set = set(rolls)
    off = [abs(steps[d]) for d in days if d not in roll_set]
    misplaced = []
    index = {d: i for i, d in enumerate(days)}
    for r in rolls:
        if r not in index:
            continue
        i = index[r]
        near = days[max(0, i - NEAR_EXPIRY_SESSIONS): i + NEAR_EXPIRY_SESSIONS + 1]
        top = max(near, key=lambda d: abs(steps[d]))
        if top != r and abs(steps[top]) > 2 * abs(steps[r]):
            misplaced.append({"modelled_roll": r.isoformat(), "largest_step_on": top.isoformat(), "step_pct": round(steps[top], 3)})
    anomalies = [{"day": d.isoformat(), "step_pct": round(steps[d], 3)} for d in days
                 if d not in roll_set and abs(steps[d]) > ANOMALY_STEP_PCT]
    return {"roll_days": len(on), "roll_step_median_pct": _r(_median(on)), "roll_step_p90_abs_pct": _r(_pct([abs(x) for x in on], 0.9)),
            "other_days": len(off), "other_step_median_abs_pct": _r(_median(off)), "other_step_p95_abs_pct": _r(_pct(off, 0.95)),
            "roll_steps_summed_pct": _r(sum(on)), "misplaced_rolls": len(misplaced), "misplaced_sample": misplaced[:6],
            "anomalies": len(anomalies), "anomaly_sample": sorted(anomalies, key=lambda a: -abs(a["step_pct"]))[:6]}


def _r(x, d: int = 3):
    return None if x is None else round(float(x), d)


# ------------------------------------------------------------------------------------------------- adjustment

def step_days(steps: dict[date, float], rolls: list[date]) -> tuple[list[date], list[date]]:
    """(roll steps, corporate-action steps): for each modelled roll day the session with the largest basis step within
    NEAR_EXPIRY_SESSIONS of it (Kite's roll day is undocumented and not always the first session after the expiry), and every
    other session whose basis step is beyond CORPORATE_ACTION_STEP_PCT (the cash day bars are adjusted for splits and bonuses,
    the continuous futures bars are not: RELIANCE 7 Sep 2017 bonus, a -104 % basis step)."""
    days = sorted(steps)
    index = {d: i for i, d in enumerate(days)}
    found = []
    for r in rolls:
        if r not in index:
            continue
        i = index[r]
        near = days[max(0, i - NEAR_EXPIRY_SESSIONS): i + NEAR_EXPIRY_SESSIONS + 1]
        top = max(near, key=lambda d: abs(steps[d]))
        if not found or found[-1] != top:
            found.append(top)
    taken = set(found)
    actions = [d for d in days if d not in taken and abs(steps[d]) > CORPORATE_ACTION_STEP_PCT]
    return found, actions


def back_adjusted(fut, spot, rolls: list[date]) -> tuple[list, int]:
    """(bars, step days left unadjusted): ``fut`` with every bar before each step day (``rolls``: roll and corporate-action
    days) multiplied by that day's step ratio, the futures close-to-close ratio over the cash one
    (SPOT_REFERENCED_RATIO_ADJUSTED). The latest bars stay as Kite gave them."""
    from ideas.ideas.series import Bar
    s = {b.session: b.close for b in spot}
    pos = {b.session: i for i, b in enumerate(fut)}
    factor = [1.0] * len(fut)
    missed = 0
    for r in rolls:
        i = pos.get(r)
        if i is None or i == 0:
            missed += 1
            continue
        prev = fut[i - 1].session
        if s.get(prev) is None or s.get(r) is None or not fut[i - 1].close:
            missed += 1
            continue
        ratio = (fut[i].close / fut[i - 1].close) / (s[r] / s[prev])
        for j in range(i):
            factor[j] *= ratio
    out = [Bar(b.ts, b.open * f, b.high * f, b.low * f, b.close * f, b.volume) for b, f in zip(fut, factor)]
    return out, missed


# ------------------------------------------------------------------------------------------------- rules

def rule_trades(name: str, params: dict, bars, market_type, keep, costs: dict) -> list[dict]:
    """The rule's primary-reading trades (research_rules events priced with the 'futures' cost) whose signal day ``keep`` allows."""
    from backtest import research_rules as rr
    from backtest.tools import oscillator_rules as osc
    inp = rr.RuleInput(name, bars, None, None, None, rr.PRIMARY, params, None, None, market_type)
    events = [e for e in osc.trades(inp, osc.DAY, bars, {rr.PRIMARY: osc.HOLDS[rr.PRIMARY]})
              if keep(date.fromisoformat(e["signal_day"]))]
    return rr.priced({"costs": "futures"}, events, costs)


def summary(trades: list[dict]) -> dict:
    """The line over both sides and per side (a both-sided control nets to minus the cost by construction; its long side shows
    any drift the series carries)."""
    if not trades:
        return {"n": 0}
    return {**line(trades), "long": line([t for t in trades if t["side"] > 0]), "short": line([t for t in trades if t["side"] < 0])}


def line(trades: list[dict]) -> dict:
    """n, win %, mean / summed net %, day-clustered t, max drawdown of the summed net (signal-day order). R: not defined (time exit)."""
    from backtest.research_rules import clustered_se
    if not trades:
        return {"n": 0}
    trades = sorted(trades, key=lambda t: t["signal_day"])
    net = [t["net_pct"] for t in trades]
    mean = sum(net) / len(net)
    se = clustered_se(net, [t["signal_day"] for t in trades])
    peak = run = dd = 0.0
    for v in net:
        run += v
        peak = max(peak, run)
        dd = max(dd, peak - run)
    return {"n": len(net), "days": len({t["signal_day"] for t in trades}), "win_pct": round(100 * sum(v > 0 for v in net) / len(net), 1),
            "mean_net_pct": round(mean, 4), "sum_net_pct": round(sum(net), 2), "t": round(mean / se, 2) if se else None,
            "max_drawdown_pct": round(dd, 2), "r": "not defined: time exit, no stop"}


def by_year(trades: list[dict]) -> dict:
    out: dict[str, list] = {}
    for t in trades:
        out.setdefault(t["signal_day"][:4], []).append(t)
    return {y: {"n": len(v), "mean_net_pct": round(sum(t["net_pct"] for t in v) / len(v), 4)} for y, v in sorted(out.items())}


# ------------------------------------------------------------------------------------------------- run

def study(cache, config: dict, costs: dict, today: date, names: list[str] | None = None) -> dict:
    """The whole read on ``cache`` (a backtest.core.data.Cache on a copied root). Development = the one research split
    (index_study_common.research_split): every bar from its embargo start is cut before a rule sees it."""
    from types import SimpleNamespace
    from backtest.core.engine import regime_labeller
    from backtest.tools.index_study_common import research_split
    model = config["engine"]["modelled"]
    calendar = [b.session for b in cache.daily(CALENDAR)]
    split = research_split([d.isoformat() for d in calendar])
    holdout_from, embargo_from = split["holdout_from"], split["embargo_from"]
    market = regime_labeller(SimpleNamespace(config=config, cache=cache))
    stored = sorted(p.name for p in (cache.own / "futures_continuous").iterdir() if p.is_dir())
    dev_end, dev_set = date.fromisoformat(str(embargo_from)[:10]), set(split["development"])
    rows, lines = [], {g: {r: {s: [] for s in SERIES} for r in RULES} for g in ("index", "stock")}
    before_full = {g: {r: [] for r in RULES} for g in ("index", "stock")}
    for name in names or stored:
        got = cache.continuous_futures(name)
        fut = got["bars"]
        raw = _raw_rows(cache, name)
        group = "index" if name in SPOT_OF_INDEX or name in ("NIFTYNXT50", "SENSEX", "BANKEX") else "stock"
        spot_name = SPOT_OF_INDEX.get(name, name)
        spot = cache.daily(spot_name)
        row = {"underlying": name, "group": group, "futures_before": {"bars": 0, "expired_contracts": 0},
               "cash_day": {"from": spot[0].session.isoformat(), "to": spot[-1].session.isoformat(), "bars": len(spot)} if spot else {"bars": 0},
               "futures_now": coverage(fut, calendar, raw), "refused_by_day_check": len(got["refused"])}
        if not fut:
            rows.append(row)
            continue
        exp = monthly_expiries(name, fut[0].session, today, model)
        row["futures_now"]["expired_contracts"] = expired_in_span(exp, fut[0].session, today)
        rolls = roll_days([b.session for b in fut], [e for e in exp if e < today])
        if spot:
            steps = basis_steps(fut, spot)
            row["roll"] = roll_report(steps, rolls)
            found, actions = step_days(steps, rolls)
            adjusted, missed = back_adjusted(fut, spot, sorted(found + actions))
            row["adjustment"] = {"label": ADJUSTED_LABEL, "roll_steps": len(found), "corporate_action_steps": len(actions),
                                 "corporate_action_days": [d.isoformat() for d in actions][:8], "unadjusted": missed}
            span = (fut[0].session, fut[-1].session)
            dev_cut = lambda bars: [b for b in bars if b.session < dev_end]    # noqa: E731 - bars cut before a detector sees them
            paired = lambda d: span[0] <= d and d.isoformat() in dev_set       # noqa: E731
            for rule, params in RULES.items():
                for series, bars in (("BEFORE", spot), ("AFTER_RAW", fut), ("AFTER_ADJUSTED", adjusted)):
                    lines[group][rule][series] += rule_trades(name, params, dev_cut(bars), market, paired, costs)
                before_full[group][rule] += rule_trades(name, params, dev_cut(spot), market, lambda d: d.isoformat() in dev_set, costs)
        rows.append(row)
    result = {g: {r: {s: {**summary(t), "years": by_year(t)} for s, t in by_series.items()} for r, by_series in rules.items()}
              for g, rules in lines.items()}
    for g in result:
        for r in result[g]:
            result[g][r]["BEFORE_FULL_SPAN"] = summary(before_full[g][r])
        ctrl = result[g]["CONTROL_EVERY3"]
        raw, adj = (ctrl[s].get("long") or {} for s in ("AFTER_RAW", "AFTER_ADJUSTED"))
        gap = round(raw["mean_net_pct"] - adj["mean_net_pct"], 4) if raw.get("n") and adj.get("n") else None
        result[g]["fit"] = {"control_long_raw_minus_adjusted_pct": gap, "tolerance_pct": FIT_TOLERANCE_PCT,
                            "usable_as_stored": None if gap is None else abs(gap) <= FIT_TOLERANCE_PCT}
        for r in RULES:
            if r == "CONTROL_EVERY3":
                continue
            result[g][r]["edge_over_control"] = {s: {side: _edge(result[g][r][s].get(side), ctrl[s].get(side)) for side in ("long", "short")}
                                                 for s in SERIES}
    return {"label": "RESEARCH ONLY, paper, not advice. KITE_CONTINUOUS futures day bars (roll basis UNDOCUMENTED); development sessions "
                     f"before {embargo_from}; research holdout from {holdout_from} not read",
            "preregistration": "core/backtest/studies/t3411_continuous_futures_before_after_preregistration.json",
            "underlyings": rows, "before_after": result, "tries": len(RULES) * len(SERIES) * 2}


def _edge(rule: dict | None, control: dict | None) -> float | None:
    """Rule mean net minus the control's on the same side and series (%); None when either has no trade."""
    if not (rule or {}).get("n") or not (control or {}).get("n"):
        return None
    return _r(rule["mean_net_pct"] - control["mean_net_pct"], 4)


def _raw_rows(cache, name: str) -> list:
    from backtest.core.data import _read_candles, merge_candles
    directory = cache.partition_dir("futures_continuous", name)
    return merge_candles(*(_read_candles(p) for p in sorted(directory.glob("*.json.gz"))))


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry; study() carries the logic
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", required=True, type=Path, help="a COPIED data root (read only)")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--today", type=date.fromisoformat, default=None, help="default: today in IST (shared.contracts.session_date)")
    ap.add_argument("--names", nargs="*")
    args = ap.parse_args(argv)
    from backtest.core import load_config
    from backtest.core.data import Cache
    from option_charges import load_costs
    from shared.contracts.session_date import ist_today
    config = load_config()
    body = study(Cache(args.root, config), config, load_costs(), args.today or ist_today(), args.names)
    args.out.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
