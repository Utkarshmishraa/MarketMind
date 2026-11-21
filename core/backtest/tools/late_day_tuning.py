"""T-4333 (owner 21 Nov 2026: "for the small-edge ones see how to tune them"): the one small-edge line, MY_LATE_DAY_INDEX_CALLS, tuned on DEVELOPMENT data
only, walk-forward, every variant a counted try. RESEARCH ONLY: no live setting changes; the holdout (from 30 Apr 2024) is never read.

    python -m backtest.tools.late_day_tuning run --data <data root copy> --out <result.json>
    python -m backtest.tools.late_day_tuning register --evaluated-at YYYY-MM-DD

Pre-registration: ``studies/t4333_late_day_tuning_preregistration.json`` (written 21 Nov 2026 before any figure). The question it answers first: how much of the
line's edge is the index's own rise overnight (the strategy file says "mostly the market's overnight rise")? The CONTROL buys the same index at the same
clock on EVERY session and sells at the same exit: an edge over that control is the rule's, the rest is the market's.

Variants (5 filters x 4 exits = 20, each a counted try; the 4 controls are counted too): filters ALL (the live rule), market trending up, not trending down,
calm (the previous session's India VIX at or under the median of the 60 sessions before), Monday to Wednesday; exits the next open (the live rule), the next
session 75 minutes after its open, the next close, the same day's close. The pick is the variant with the best net mean on 2016-2021 (the selection window,
at least 100 trades); it is read ONCE on 2022 to April 2024 (the repo's out-of-sample cut inside development) and kept only if it beats BOTH the live rule and
its own control there with a day-clustered t of 2 or more. Net is after the line's own cost of one round trip (0.0202 percent, the library's figure).
"""
from __future__ import annotations

import argparse
import calendar
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from statistics import median

COST_PCT = 0.0202
SELECT_TO, LATER_FROM = "2021-12-31", "2022-01-01"
MIN_SELECT_N = 100
ROW = "MY_LATE_DAY_INDEX_CALLS"
MON_WED = ("Mon", "Tue", "Wed")
FILTERS = ("ALL", "TREND_UP", "NOT_DOWN", "CALM", "MON_WED")
EXITS = ("NEXT_OPEN", "NEXT_M75", "NEXT_CLOSE", "SAME_CLOSE")
CONTROL_MINUTES = 300    # the control enters on the candle that closes 300 minutes after the open, the middle of the live window (255 to 375)
FIRST_INDEX_NAMES = ("NIFTY 50", "NIFTY BANK")


def variants() -> list[str]:
    return [f"{f}|{x}" for f in FILTERS for x in EXITS]


def controls() -> list[str]:
    return [f"CONTROL|{x}" for x in EXITS]


def gross(entry: float, exit_: float | None) -> float | None:
    return None if exit_ is None or entry <= 0 else (exit_ / entry - 1) * 100.0


def exit_price(bars_by_day: dict, days: list, day: date, kind: str) -> float | None:
    """The exit price of ``kind`` for a position bought on ``day`` (the recorded 5-minute bars; None when the session needed is missing)."""
    if kind == "SAME_CLOSE":
        rows = bars_by_day.get(day)
        return float(rows[-1].close) if rows else None
    i = days.index(day)
    if i + 1 >= len(days):
        return None
    rows = bars_by_day[days[i + 1]]
    if kind == "NEXT_OPEN":
        return float(rows[0].open)
    if kind == "NEXT_CLOSE":
        return float(rows[-1].close)
    if kind == "NEXT_M75":
        want = rows[0].ts + timedelta(minutes=75)
        hit = next((b for b in rows if b.ts >= want), None)
        return None if hit is None else float(hit.open)
    raise ValueError(kind)


def passes(filter_: str, day: date, market, vix_before: float | None, vix_median: float | None) -> bool:
    if filter_ == "ALL":
        return True
    if filter_ == "TREND_UP":
        return market == "TREND_UP"
    if filter_ == "NOT_DOWN":
        return market not in (None, "TREND_DOWN")
    if filter_ == "CALM":
        return vix_before is not None and vix_median is not None and vix_before <= vix_median
    if filter_ == "MON_WED":
        return calendar.day_abbr[day.weekday()] in MON_WED
    raise ValueError(filter_)


def cluster_t(values: list[float], days: list[str]) -> dict:
    """Mean, day-clustered t (the mean of per-day means over its standard error) and n of a list of net results."""
    per: dict[str, list[float]] = defaultdict(list)
    for v, d in zip(values, days):
        per[d].append(v)
    means = [sum(v) / len(v) for v in per.values()]
    k = len(means)
    if not values:
        return {"n": 0, "days": 0, "mean": None, "t": None}
    mu = sum(means) / k
    sd = math.sqrt(sum((m - mu) ** 2 for m in means) / (k - 1)) if k > 1 else 0.0
    return {"n": len(values), "days": k, "mean": round(sum(values) / len(values), 4), "t": round(mu / (sd / math.sqrt(k)), 2) if sd > 0 else None}


def difference(a: list[tuple[str, float]], b: list[tuple[str, float]]) -> dict:
    """The mean of ``a`` minus the mean of ``b`` (each (day, value)), with a day-clustered Welch t."""
    def parts(rows):
        per: dict[str, list[float]] = defaultdict(list)
        for d, v in rows:
            per[d].append(v)
        m = [sum(v) / len(v) for v in per.values()]
        k = len(m)
        mu = sum(m) / k if k else 0.0
        var = sum((x - mu) ** 2 for x in m) / (k - 1) / k if k > 1 else 0.0
        return mu, var, k
    (ma, va, ka), (mb, vb, kb) = parts(a), parts(b)
    if not ka or not kb:
        return {"diff": None, "t": None}
    se = math.sqrt(va + vb)
    return {"diff": round(ma - mb, 4), "t": round((ma - mb) / se, 2) if se > 0 else None}


def pick(table: dict) -> str | None:
    """The variant with the best net mean on the selection window among those with at least MIN_SELECT_N trades (the live rule included)."""
    ok = {k: v["select"] for k, v in table.items() if k in variants() and (v["select"]["n"] or 0) >= MIN_SELECT_N and v["select"]["mean"] is not None}
    return max(ok, key=lambda k: ok[k]["mean"]) if ok else None


def verdict(table: dict, chosen: str | None) -> dict:
    """Keep the pick only if, on the later window it is read on once, it beats the live rule and its own control with a clustered t of 2 or more."""
    if chosen is None:
        return {"chosen": None, "kept": False, "why": "no variant had enough trades on the selection window"}
    if chosen == "ALL|NEXT_OPEN":
        return {"chosen": chosen, "kept": False, "why": "the live rule is itself the best on the selection window: nothing to change"}
    later = table[chosen]["later"]
    vs_live = table[chosen]["later_vs_live"]
    vs_control = table[chosen]["later_vs_control"]
    ok = (later["mean"] or 0) > 0 and (later["t"] or 0) >= 2 and (vs_live["diff"] or 0) > 0 and (vs_live["t"] or 0) >= 2 and (vs_control["diff"] or 0) > 0 and (vs_control["t"] or 0) >= 2
    return {"chosen": chosen, "kept": bool(ok), "later": later, "against_live_rule": vs_live, "against_its_control": vs_control,
            "why": "beats the live rule and its own control on the later window with t of 2 or more" if ok else
            "does not beat both the live rule and its own control on the later window with t of 2 or more: the live rule stays as it is"}


def run(data_root: Path, out: Path) -> dict:
    from backtest import research_rules as rr
    from backtest.tools import my_strategy_rules as msr
    from option_charges import load_costs  # noqa: F401 - the library's costs file must load before the data
    data = rr.Data.load(data_root)
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == ROW)
    row = {**row, "params": {**row["params"], "vix_bars": True}}
    settings, strategy = msr.strategy_of(row["params"]["my_strategy"])
    rows: dict[str, list[tuple[str, str, float]]] = defaultdict(list)   # key -> [(session, symbol, net)]
    for symbol in rr.rule_symbols(row, data):
        inp = rr.development_input(row, data, symbol)
        if inp is None or not inp.intraday:
            continue
        days = sorted(inp.intraday)
        vix = inp.vix or {}
        vix_days = sorted(vix)
        exits = msr.exit_series(strategy.config["hold"]["horizon"], inp.intraday, msr._route_params(), inp.bar_minutes)

        def vix_ctx(day):
            before = [d for d in vix_days if d < day]
            if len(before) < 61:
                return None, None
            return float(vix[before[-1]].close if hasattr(vix[before[-1]], "close") else vix[before[-1]]), median(
                float(vix[d].close if hasattr(vix[d], "close") else vix[d]) for d in before[-61:-1])
        for day, at, signal, ev in msr.live_signals(inp, settings, strategy, exits, keep_exit=True):
            if not inp.scored(day):
                continue
            entry = float(ev["entry_price"])
            market = inp.market_type(day) if inp.market_type else None
            v, m = vix_ctx(day)
            for f in FILTERS:
                if not passes(f, day, market, v, m):
                    continue
                for x in EXITS:
                    g = gross(entry, exit_price(inp.intraday, days, day, x))
                    if g is not None:
                        rows[f"{f}|{x}"].append((day.isoformat(), symbol, g - COST_PCT))
        for day in days:   # the control: the same clock on EVERY session
            if not inp.scored(day) or day.isoformat() > max(data.development):
                continue
            bars = inp.intraday[day]
            at = bars[0].ts + timedelta(minutes=CONTROL_MINUTES - 5)
            hit = next((b for b in bars if b.ts == at), None)
            if hit is None:
                continue
            for x in EXITS:
                g = gross(float(hit.close), exit_price(inp.intraday, days, day, x))
                if g is not None:
                    rows[f"CONTROL|{x}"].append((day.isoformat(), symbol, g - COST_PCT))
    table = {}
    for key, items in rows.items():
        sel = [(d, v) for d, _s, v in items if d <= SELECT_TO]
        lat = [(d, v) for d, _s, v in items if d >= LATER_FROM]
        table[key] = {"select": cluster_t([v for _, v in sel], [d for d, _ in sel]), "later": cluster_t([v for _, v in lat], [d for d, _ in lat]),
                      "all": cluster_t([v for _, _, v in items], [d for d, _, _ in items]), "_later_rows": lat}
    live_later = table["ALL|NEXT_OPEN"]["_later_rows"]
    for key, t in table.items():
        exit_kind = key.split("|")[1]
        t["later_vs_live"] = difference(t["_later_rows"], live_later)
        t["later_vs_control"] = difference(t["_later_rows"], table.get(f"CONTROL|{exit_kind}", {"_later_rows": []})["_later_rows"])
        t["select_vs_control"] = difference([(d, v) for d, _s, v in rows[key] if d <= SELECT_TO],
                                            [(d, v) for d, _s, v in rows.get(f"CONTROL|{exit_kind}", []) if d <= SELECT_TO])
    for t in table.values():
        t.pop("_later_rows")
    chosen = pick(table)
    res = {"label": "RESEARCH, development data only (holdout never read); every variant is a counted try; net after 0.0202 percent a round trip",
           "preregistration": "t4333_late_day_tuning_preregistration.json", "cost_pct": COST_PCT, "windows": {"select": f"to {SELECT_TO}", "later": f"{LATER_FROM} to the development end"},
           "table": table, "verdict": verdict(table, chosen)}
    out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return res


def register(evaluated_at: str, path: Path | None = None) -> int:
    from backtest import trial_ledger
    rows = trial_ledger.study_rows_for("T-4333", "backtest.tools.late_day_tuning", ["UNDERLYING_REPLAY"], evaluated_at, "late-day-tuning-1", ROW, variants() + controls())
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--data", required=True)
    r.add_argument("--out", required=True)
    g = sub.add_parser("register")
    g.add_argument("--evaluated-at", required=True)
    g.add_argument("--path")
    a = p.parse_args(argv)
    if a.cmd == "run":
        res = run(Path(a.data), Path(a.out))
        print(json.dumps(res["verdict"], indent=1, default=str))
        return 0
    print(register(a.evaluated_at, Path(a.path) if a.path else None), "tries registered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
