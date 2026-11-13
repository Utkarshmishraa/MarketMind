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
  unchanged (``oscillator_rules.trades``), on the cash / index day bars (BEFORE), on the stored futures bars (AFTER_RAW) and on the
  one adjusted reader's bars (AFTER_ADJUSTED, T-3423 ``Cache.continuous_futures``), each futures series per segment (never across an
  F&O hole), development sessions only (the research holdout is never read).

T-3423: the calendar, basis steps and the adjustment live in ``backtest.core.continuous`` (the one reader); the roll report is read on
the raw bars (before) and on the adjusted bars (after).

T-3447: the futures series (raw and adjusted) give the SIGNALS only; every AFTER_* trade is priced on the dated contract of its
entry session and rolled at expiry (``backtest.core.dated_futures``), and a trade with no contract data is excluded and counted,
never priced from a continuous series. ``dated_pricing_audit`` says, per group / rule / series, how many trades the dated prices
changed and by how much (``--audit`` writes only that part).
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from backtest.core.continuous import ROLL_WINDOW_SESSIONS, basis_steps, monthly_expiries, roll_days
from shared.contracts.kite_names import INDEX_SPOT_NAMES   # the one index -> cash index name map

CALENDAR = INDEX_SPOT_NAMES["NIFTY"]
ANOMALY_STEP_PCT = 1.0            # a non-roll day whose basis moved more than this (%): listed as a basis anomaly (data-quality lead)
FIT_TOLERANCE_PCT = 0.05          # pre-registered: control mean net RAW vs ADJUSTED within this -> usable as stored
RULES = {
    "XO_SMA_50_200": {"signal": "cross", "fast": "sma:50", "slow": "sma:200"},
    "OSC_RSI_30_70": {"signal": "level", "series": "rsi:14", "long_up": 30, "short_down": 70},
    "CONTROL_EVERY3": {"signal": "control", "every": 3},
}
SERIES = ("BEFORE", "AFTER_RAW", "AFTER_ADJUSTED")


# ------------------------------------------------------------------------------------------------- calendar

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
    """Roll-day steps against the rest, and the months whose largest step within ROLL_WINDOW_SESSIONS of the roll day is elsewhere."""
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
        near = days[max(0, i - ROLL_WINDOW_SESSIONS): i + ROLL_WINDOW_SESSIONS + 1]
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


# ------------------------------------------------------------------------------------------------- rules

def rule_trades(name: str, params: dict, bars, market_type, keep, costs: dict) -> list[dict]:
    """The rule's primary-reading trades (research_rules events priced with the 'futures' cost on ``bars``) whose signal day
    ``keep`` allows, each with its ``exit_day`` (the HOLD-th bar from the entry bar) for the dated contract pricing (T-3447)."""
    from backtest import research_rules as rr
    from backtest.tools import oscillator_rules as osc
    hold = osc.HOLDS[rr.PRIMARY]
    inp = rr.RuleInput(name, bars, None, None, None, rr.PRIMARY, params, None, None, market_type)
    index = {b.session.isoformat(): i for i, b in enumerate(bars)}
    events = []
    for e in osc.trades(inp, osc.DAY, bars, {rr.PRIMARY: hold}):
        if not keep(date.fromisoformat(e["signal_day"])):
            continue
        i = index.get(e["entry_day"]) if e["entry_day"] else None
        last = None if i is None else i + hold - 1
        events.append({**e, "exit_day": bars[last].session.isoformat() if last is not None and last < len(bars) else None})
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
    from backtest.core import dated_futures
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
    futures_series = SERIES[1:]
    checked = {g: {r: {s: {"priced": [], "excluded": []} for s in futures_series} for r in RULES} for g in ("index", "stock")}
    for name in names or stored:
        raw_read, adj_read = cache.continuous_futures(name, adjusted=False), cache.continuous_futures(name)
        fut, adjusted = raw_read["bars"], adj_read["bars"]
        raw = _raw_rows(cache, name)
        group = "index" if name in INDEX_SPOT_NAMES else "stock"
        spot_name = INDEX_SPOT_NAMES.get(name, name)
        spot = cache.daily(spot_name)
        row = {"underlying": name, "group": group, "futures_before": {"bars": 0, "expired_contracts": 0},
               "cash_day": {"from": spot[0].session.isoformat(), "to": spot[-1].session.isoformat(), "bars": len(spot)} if spot else {"bars": 0},
               "futures_now": coverage(fut, calendar, raw), "refused_by_day_check": len(raw_read["refused"])}
        if not fut:
            rows.append(row)
            continue
        exp = monthly_expiries(name, fut[0].session, today, model)
        row["futures_now"]["expired_contracts"] = expired_in_span(exp, fut[0].session, today)
        rolls = roll_days([b.session for b in fut], [e for e in exp if e < today])
        if spot and adjusted:
            row["roll"] = roll_report(basis_steps(fut, spot), rolls)
            row["roll_after_adjustment"] = roll_report(basis_steps(adjusted, spot), rolls)
            prov = adj_read["provenance"]
            row["adjustment"] = {"label": prov["label"], "method": prov["method"], **prov["adjustment"],
                                 "holes": sum(1 for g in adj_read["gaps"] if g["hole"]), "segments": len(adj_read["segments"])}
            book = dated_futures.book_from_continuous(name, fut, spot, model)   # T-3447: the prices futures trades read
            row["dated_contracts"] = {"label": book["label"], "contracts": len(book["contracts"]),
                                      "unattributed_sessions": len(book["unattributed"]), "unavailable": book.get("unavailable")}
            span = (fut[0].session, fut[-1].session)
            dev_cut = lambda bars: [b for b in bars if b.session < dev_end]    # noqa: E731 - bars cut before a detector sees them
            paired = lambda d: span[0] <= d and d.isoformat() in dev_set       # noqa: E731
            for rule, params in RULES.items():
                for series, parts in (("BEFORE", [spot]), ("AFTER_RAW", raw_read["segments"]), ("AFTER_ADJUSTED", adj_read["segments"])):
                    for bars in parts:      # T-3423: a rule runs per segment, never across an F&O hole
                        got = rule_trades(name, params, dev_cut(bars), market, paired, costs)
                        if series in futures_series:   # T-3447: signals from the series, prices from the dated contracts
                            got, excluded = dated_futures.reprice(got, book, costs)
                            checked[group][rule][series]["priced"] += got
                            checked[group][rule][series]["excluded"] += excluded
                        lines[group][rule][series] += got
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
    audit = {g: {r: {s: dated_futures.audit(c["priced"], c["excluded"]) for s, c in by_series.items()} for r, by_series in rules.items()}
             for g, rules in checked.items()}
    return {"label": "RESEARCH ONLY, paper, not advice. KITE_CONTINUOUS futures day bars (roll basis UNDOCUMENTED) give the signals; "
                     f"futures trades are priced on dated contracts ({dated_futures.LABEL}); development sessions "
                     f"before {embargo_from}; research holdout from {holdout_from} not read",
            "dated_pricing_audit": audit,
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
    ap.add_argument("--audit", action="store_true", help="T-3447: write only the dated contract pricing audit, one line per rule printed")
    args = ap.parse_args(argv)
    from backtest.core import load_config
    from backtest.core.data import Cache
    from option_charges import load_costs
    from shared.contracts.session_date import ist_today
    config = load_config()
    body = study(Cache(args.root, config), config, load_costs(), args.today or ist_today(), args.names)
    if args.audit:
        body = audit_only(body)
        for text in audit_lines(body["dated_pricing_audit"]):
            print(text, flush=True)
    args.out.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    return 0


def audit_only(body: dict) -> dict:
    """T-3447: the study body cut to the dated pricing audit and each underlying's dated contract book summary."""
    return {"label": body["label"], "dated_pricing_audit": body["dated_pricing_audit"],
            "dated_contracts": {r["underlying"]: r.get("dated_contracts") for r in body["underlyings"]}}


def audit_lines(audit: dict) -> list[str]:
    """One plain line per group / rule / series of the dated pricing audit."""
    return [f"{g} {r} {s}: {a['trades']} trades, {a['priced_differently']} priced differently (mean |diff| "
            f"{a['mean_abs_diff_pct']} %, max {a['max_abs_diff_pct']} %), {a['rolled']} rolled, {a['excluded']} excluded "
            f"{a['excluded_by_reason']}; mean net series {a['mean_net_series_pct']} % -> dated {a['mean_net_dated_pct']} %"
            for g, rules in audit.items() for r, by_series in rules.items() for s, a in by_series.items()]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
