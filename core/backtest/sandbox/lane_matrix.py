"""The options-lane qualification matrix (owner 10 Nov 2026: "test the full indicator matrix on ALL recorded days, with
every setting tried before, and produce one computed result across all the permutations"). SIMULATED.

One replay per day, never one per rule: lane_check runs each day with the qualification step scoring every trigger but
refusing none (``min_agree=0``, every component counted, ``adx_min=0``, ``min_di_gap=0``), so each ALERTED row of the
run's ``lane.jsonl`` carries qualify.components' reading at the trigger close (closed 15-minute candles, no look-ahead:
ADX with +DI / -DI, Supertrend, breakout, EMA, Fisher, edge, NIFTY since the open). Each row is joined to its
lane_outcome result (T1 before the stop on the contract's 1-minute bars, else the stop, else a time exit; 1 lot, after
costs), and every rule of the grid is scored offline from that one table.

    python -m backtest.sandbox.lane_matrix --runs DIR --days 2026-10-23,... --tuning 2026-10-23,2026-10-26 \
        --md OUT.md --csv OUT.csv

The scoring-only replay must switch the live regime router off (``--override option_lane.qualification.by_regime=null``)
so every trigger is scored. The router itself (config/ideas.yaml ``option_lane.qualification.by_regime``, read through
qualify.settings: the live rule, not a copy) is a named rule here, compared with the live single rule on the same rows:
same-candle stop and T1 (stop first, and the target-first reading), a chronological portfolio (a cap refuses an alert at
its own time), zero-alert days per rule and regime (``router_section``).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from backtest.research.metrics import DEFINITION
from backtest.research.registry import POST_TUNING

FOUR = ("adx", "breakout", "ema", "market")          # the live rule's components (config/ideas.yaml)
LABEL = ("SIMULATED: replay of recorded days, outcomes on recorded or after-session 1-minute bars, 1 lot after costs, "
         "same-day judge")
CSV_FIELDS = ("session", "bar_close_at", "fired_at", "symbol", "side", "family", "source", "contract", "lot_size",
              "entry", "stop", "t1", "result", "exit", "r", "net_per_lot", "adx", "plus_di", "minus_di", "di_gap",
              "adx_side", "supertrend", "breakout", "ema", "fisher", "edge", "market", "nifty_move", "regime",
              "day_regime", "exit_at", "ambiguous", "net_target_first", "half_spread_pct", "oi_lots", "volume", "judged_on", "bar_close")
# the quote's liquidity facts at the alert (check.judge facts; owner 12 Nov 2026 tuning: the quality filters' inputs)
QUOTE_FACTS = ("half_spread_pct", "oi_lots", "volume", "judged_on")
# NIFTY's regime in the owner's words (owner 10 Nov 2026: uptrend, downtrend or sideways), from the gate vocabulary
WORDS = {"TREND_UP": "uptrend", "TREND_DOWN": "downtrend", "RANGE": "sideways", "unknown": "unknown"}
REGIMES = ("uptrend", "downtrend", "sideways")
REGIME_BASIS = ("trigger regime: the live classifier ideas.ideas.regime.classify_regime on NIFTY 50 5-minute candles "
                "(resampled from the backtest cache's 1-minute bars, backtest.core.data.resample) on exactly the last "
                "regime_bars (config/ideas.yaml, 260) 5-minute bars closed by the trigger candle's close (fewer = "
                "unknown), through backtest.core.regime_report.intraday_regimes, the live lane's own preparation (the "
                "backtest's by-market-trend split; breadth not recorded: a REPLAY approximation), mapped TREND_UP = "
                "uptrend, TREND_DOWN = downtrend, RANGE = sideways, anything else unknown. Day regime: the gate's "
                "regime_daily nifty_trend (NIFTY daily trend as of the previous close, backtest.selection.regime)")


def regime_bars() -> int:
    """T-3294: the matrix's regime window: the lane's own (regime_report.lane_regime_bars, config/ideas.yaml)."""
    from backtest.core.regime_report import lane_regime_bars
    return lane_regime_bars()


def label_regimes(rows: list[dict], data_dir: Path):
    """Put ``regime`` (at the trigger close, no look-ahead) and ``day_regime`` (as of the previous close) on each row;
    returns the classifier ({"entry_at": iso} -> gate label) for other moments of those days."""
    from datetime import date, timedelta
    from backtest.core import load_config
    from backtest.core.data import Cache, resample
    from backtest.core.gate_store import GateStore
    from backtest.core.regime_report import IntradayRegime, intraday_regimes
    bars = regime_bars()   # the live lane's own count (one source)
    config = load_config()
    cache = Cache(Path(data_dir), config)
    five = resample(cache.bars("minute", (config.get("stats") or {}).get("regime_benchmark", "NIFTY 50")), 5)
    days = sorted({date.fromisoformat(r["session"]) for r in rows})
    wanted = sorted({d - timedelta(days=k) for d in days for k in range(5)})
    labels = intraday_regimes(wanted, five_minute=five, warmup=bars)
    at = IntradayRegime(pair for series in labels.values() for pair in series)
    store = GateStore(Path(data_dir) / "backtest" / "gate.sqlite3", read_only=True)
    daily = {d.isoformat(): (store.regime(d.isoformat()) or {}).get("nifty_trend") or "unknown" for d in days}
    for r in rows:
        r["regime"] = WORDS.get(at({"entry_at": r["bar_close_at"]}), "unknown")
        r["day_regime"] = WORDS.get(daily.get(r["session"], "unknown"), "unknown")
    return at


def table(run_dir: Path) -> list[dict]:
    """Every ALERTED trigger of one run folder: its components (from the lane log) joined to its outcome."""
    from backtest.sandbox.lane_outcome import run_outcomes
    from backtest.sandbox.lane_pass import read_lane
    run_dir = Path(run_dir)
    session = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))["session"]
    alerted = [r for r in read_lane(run_dir) if r.get("state") == "ALERTED" and r.get("idea_id")]
    parts = {r["idea_id"]: ((r.get("quote") or {}).get("qualification") or {}).get("parts") or {} for r in alerted}
    quotes = {r["idea_id"]: r.get("quote") or {} for r in alerted}
    # the ALERTED row's own time: a later lane row of the same idea (a later pass) is not the alert (MVP 11 Nov 2026:
    # 637 of 2458 rows of the 10 Nov CSV carried a later pass's time, so its portfolio table opened them late)
    fired = {r["idea_id"]: r.get("fired_at") for r in read_lane(run_dir)
             if r.get("idea_id") and r.get("state") == "ALERTED"}
    return [flat(session, o, parts.get(o.get("idea_id")) or {}, fired.get(o.get("idea_id")), quotes.get(o.get("idea_id")))
            for o in run_outcomes(run_dir)]


def flat(session: str, outcome: dict, parts: dict, fired_at: str | None, quote: dict | None = None) -> dict:
    """One CSV row: the outcome, each component's agree / value and the quote's liquidity facts at the alert."""
    adx = parts.get("adx") or {}
    d = 1 if outcome["side"] == "CE" else -1
    plus, minus = adx.get("plus_di"), adx.get("minus_di")
    gap = round(d * (plus - minus), 2) if plus is not None and minus is not None else None
    row = {k: outcome.get(k) for k in ("symbol", "side", "family", "source", "contract", "lot_size", "entry", "stop",
                                       "t1", "result", "exit", "r", "net_per_lot", "bar_close_at", "exit_at",
                                       "ambiguous", "net_target_first")}
    row.update(session=session, fired_at=fired_at, adx=adx.get("value"), plus_di=plus, minus_di=minus, di_gap=gap,
               adx_side=None if gap is None else gap > 0,
               nifty_move=(parts.get("market") or {}).get("value"))
    for c in ("supertrend", "breakout", "ema", "fisher", "edge", "market"):
        row[c] = (parts.get(c) or {}).get("agree")
    for k in QUOTE_FACTS:
        row[k] = (quote or {}).get(k)
    from backtest.research.execution import bar_close
    row["bar_close"] = bar_close(quote)   # review C F-2: a bar-priced alert's entry pays the half-spread
    return row


def agrees(row: dict, comp: str, adx_min: float, di_gap: float) -> bool:
    """One component agrees (ADX: at least ``adx_min`` and the side's DI ahead by more than ``di_gap``); no data = no."""
    if comp == "adx":
        return row.get("adx") is not None and row.get("di_gap") is not None and float(row["adx"]) >= adx_min \
            and float(row["di_gap"]) > di_gap
    return row.get(comp) is True


@dataclass(frozen=True)
class Rule:
    name: str
    components: tuple = FOUR
    min_agree: int = 3
    adx_min: float = 20
    di_gap: float = 0
    required: tuple = ()
    adapt: Callable[[dict], tuple[float, int]] | None = field(default=None, compare=False)   # row -> (adx_min, min_agree)
    group: str = "grid"
    skip_regimes: tuple = ()   # no alert while NIFTY's regime at the trigger is one of these

    def passes(self, row: dict) -> bool:
        if row.get("regime") in self.skip_regimes:
            return False
        if not self.components:
            return True
        adx_min, need = self.adapt(row) if self.adapt else (self.adx_min, self.min_agree)
        ok = {c for c in self.components if agrees(row, c, adx_min, self.di_gap)}
        return len(ok) >= need and set(self.required) <= ok


@dataclass(frozen=True)
class Switch:
    """The regime-switching rule: the rule chosen for each regime at the trigger (None = take nothing there);
    ``fallback`` for a trigger whose regime is unknown."""
    name: str
    by_regime: dict
    fallback: object
    group: str = "switch"

    def passes(self, row: dict) -> bool:
        rule = self.by_regime.get(row.get("regime"), self.fallback)
        return rule is not None and rule.passes(row)


LIVE = "3 of 4, ADX 20"   # the single rule live before the router


def router(params: dict | None = None) -> Switch:
    """The live regime router as a matrix rule, built from config/ideas.yaml through qualify.settings (one source):
    each regime's rule, ``off`` = nothing, an unknown regime = nothing (fail closed)."""
    from ideas.ideas.option_lane import qualify
    if params is None:
        from shared.contracts.ideas_params import load_params
        params = load_params()
    cfg = qualify.settings(params)
    table = (cfg or {}).get("by_regime")
    if table is None:
        raise SystemExit("option_lane.qualification.by_regime is not configured: no router to score")
    picks = {g: None if r is None else Rule(r["name"], tuple(r["components"]), int(r["min_agree"]), float(r["adx_min"]),
                                            float(r["min_di_gap"]), tuple(r["required"]), group="router")
             for g, r in table.items()}
    name = "regime router (live): " + "; ".join(p.name if p else f"{g}: off" for g, p in picks.items())
    return Switch(name, picks, None, group="router")


def best(rules: list, rows: list[dict], days: list[str], regime: str | None = None, min_alerts: int = 10):
    """The rule with the most ₹ after costs on ``days`` (``regime``: its triggers only) among those with at least
    ``min_alerts`` judged alerts; None when the best loses (take nothing) or none qualifies."""
    pool = [r for r in rows if regime is None or r.get("regime") == regime]
    top, top_net = None, 0.0
    for rule in rules:
        s = stats([r for r in pool if rule.passes(r)], days)
        if s["judged"] >= min_alerts and s["total"] > top_net:
            top, top_net = rule, s["total"]
    return top


def switch(rules: list, rows: list[dict], days: list[str], words: str, min_alerts: int = 10) -> tuple[Switch, object]:
    """The single best rule on ``days`` and the switching rule of each regime's best (chosen on ``days`` only)."""
    single = best(rules, rows, days, None, min_alerts)
    picks = {g: best(rules, rows, days, g, min_alerts) for g in REGIMES}
    name = f"regime-switching ({words}): " + "; ".join(f"{g}: {p.name if p else 'take nothing'}" for g, p in picks.items())
    return Switch(name, picks, single), single


def _move(row: dict) -> float:
    return abs(float(row["nifty_move"])) if row.get("nifty_move") is not None else 0.0


def grid() -> list[Rule]:
    """Every setting tried on 23 and 26 Oct, plus the adaptive rules (NIFTY's move since the open at the trigger)."""
    rules = [Rule("no qualification (every trigger)", components=(), min_agree=0, group="base")]
    for need in (3, 4):
        for adx in (20, 25, 30, 35, 40):
            for gap in (0, 10, 15, 20):
                for must in ((), ("adx",)):
                    words = f"{need} of 4, ADX {adx}" + (f", DI gap {gap}" if gap else "") + (", ADX must" if must else "")
                    rules.append(Rule(words, FOUR, need, adx, gap, must))
    five = FOUR + ("fisher",)
    st5 = FOUR + ("supertrend",)
    for adx in (20, 25, 30, 35, 40):
        rules += [Rule(f"4 of 5 with Fisher, ADX {adx}", five, 4, adx, group="fisher"),
                  Rule(f"all 5 with Fisher, ADX {adx}", five, 5, adx, group="fisher"),
                  Rule(f"3 of 5, Fisher + ADX must, ADX {adx}", five, 3, adx, 0, ("fisher", "adx"), group="fisher"),
                  Rule(f"4 of 5 with Supertrend, ADX {adx}", st5, 4, adx, group="supertrend"),
                  Rule(f"3 of 4 + Supertrend must, ADX {adx}", st5, 4, adx, 0, ("supertrend",), group="supertrend")]
    rules += [
        Rule("adaptive: ADX 25 when NIFTY moved < 0.3 % since open, else 20 (3 of 4)", group="adaptive",
             adapt=lambda r: (25 if _move(r) < 0.3 else 20, 3)),
        Rule("adaptive: 4 of 4 when NIFTY moved < 0.25 % since open, else 3 of 4 (ADX 20)", group="adaptive",
             adapt=lambda r: (20, 4 if _move(r) < 0.25 else 3)),
        Rule("adaptive: ADX 30 when NIFTY moved >= 0.5 % since open, else 20 (3 of 4)", group="adaptive",
             adapt=lambda r: (30 if _move(r) >= 0.5 else 20, 3)),
        # owner 10 Nov regime question: every rule lost in a NIFTY downtrend on the tuning days AND out-of-sample
        Rule("regime: 3 of 4, ADX 20, no alert in a NIFTY downtrend", group="regime", skip_regimes=("downtrend",)),
        Rule("regime: 3 of 4, ADX 20, DI gap 10, no alert in a NIFTY downtrend", di_gap=10, group="regime",
             skip_regimes=("downtrend",)),
    ]
    return rules


def stats(rows: list[dict], days: list[str]) -> dict:
    """Alerts a day, ₹ after costs (total, a day, an alert), win rate (T1), average R, profit factor, maximum drawdown
    (the one definition, research.metrics.max_drawdown: realised P&L booked at the exit minute), longest losing streak
    and positive days, over ``days`` (a day with no alert counts 0)."""
    from backtest.research.metrics import max_drawdown
    rows = sorted((r for r in rows if r["session"] in days), key=lambda r: (r["session"], r.get("fired_at") or ""))
    per_day = {d: [r for r in rows if r["session"] == d] for d in days}
    judged = [r for r in rows if r["result"] != "NO_BARS" and r.get("r") is not None]
    nets = [float(r["net_per_lot"]) for r in judged if r.get("net_per_lot") is not None]
    day_net = {d: sum(float(r["net_per_lot"]) for r in v if r["result"] != "NO_BARS" and r.get("net_per_lot") is not None)
               for d, v in per_day.items()}
    dd = max_drawdown([r for r in judged if r.get("net_per_lot") is not None], net_key="net_per_lot")
    streak = worst = 0
    for n in nets:
        streak = streak + 1 if n < 0 else 0
        worst = max(worst, streak)
    gain, loss = sum(n for n in nets if n > 0), -sum(n for n in nets if n < 0)
    counts = [len(v) for v in per_day.values()]
    return {"alerts": len(rows), "judged": len(judged), "a_day": round(len(rows) / len(days), 2) if days else 0,
            "a_min": min(counts) if counts else 0, "a_max": max(counts) if counts else 0,
            "total": round(sum(nets), 2), "per_day": round(sum(nets) / len(days), 2) if days else 0,
            "per_alert": round(sum(nets) / len(nets), 2) if nets else None,
            "win": round(sum(1 for r in judged if r["result"] == "T1") / len(judged), 3) if judged else None,
            "avg_r": round(sum(float(r["r"]) for r in judged) / len(judged), 3) if judged else None,
            "pf": round(gain / loss, 2) if loss else (None if not gain else float("inf")),
            "max_dd": round(dd, 2), "streak": worst, "pos_days": sum(1 for v in day_net.values() if v > 0),
            "days": len(days)}


def _rs(v) -> str:
    return "-" if v is None else f"{v:,.0f}"


def _line(name: str, s: dict) -> str:
    pf = "-" if s["pf"] is None else ("inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}")
    win = "-" if s["win"] is None else f"{s['win'] * 100:.0f} %"
    r = "-" if s["avg_r"] is None else f"{s['avg_r']:+.2f}"
    return (f"| {name} | {s['a_day']:.1f} ({s['a_min']}-{s['a_max']}) | {_rs(s['total'])} | {_rs(s['per_day'])} | "
            f"{_rs(s['per_alert'])} | {win} | {r} | {pf} | {_rs(s['max_dd'])} | {s['streak']} | "
            f"{s['pos_days']}/{s['days']} |")


HEAD = ("| Rule | Alerts a day (range) | ₹ total | ₹ a day | ₹ an alert | Win (T1) | Avg R | Profit factor | "
        "Max drawdown ₹ | Longest losing run | Positive days |\n|---|---|---|---|---|---|---|---|---|---|---|")


def scored(rows: list[dict], rules: list[Rule], tuning: list[str], other: list[str]) -> list[dict]:
    out = []
    for rule in rules:
        kept = [r for r in rows if rule.passes(r)]
        out.append({"rule": rule, "oos": stats(kept, other), "is": stats(kept, tuning), "all": stats(kept, tuning + other)})
    return out


def method_notes(rows: list[dict]) -> list[str]:
    """Why win rate, average R and ₹ disagree, measured on the table itself."""
    judged = [r for r in rows if r["result"] != "NO_BARS" and r.get("r") is not None and r.get("net_per_lot") is not None]
    if not judged:
        return ["No judged alert."]
    one_r = [abs(float(r["entry"]) - float(r["stop"])) * float(r["lot_size"]) for r in judged if r.get("lot_size")]
    timed = [r for r in judged if r["result"] == "TIME"]
    timed_up = [r for r in timed if float(r["net_per_lot"]) > 0]
    small_win = [r for r in judged if float(r["r"]) > 0 and float(r["net_per_lot"]) < 0]
    lots = sorted({int(float(r["lot_size"])) for r in judged if r.get("lot_size")})
    return [
        f"- 1 R in ₹ for 1 lot runs from ₹{min(one_r):,.0f} to ₹{max(one_r):,.0f} across these alerts ({len(lots)} "
        f"different lot sizes, {lots[0]} to {lots[-1]}; the premium risk differs too), so average R weighs a ₹{min(one_r):,.0f} loss the "
        f"same as a ₹{max(one_r):,.0f} one. The ₹ total is what a 1-lot trader would have got; average R is not.",
        f"- Win rate counts only T1 hits. {len(timed)} of {len(judged)} judged alerts ended on the time exit; "
        f"{len(timed_up)} of those were positive after costs but count as not won, so a rule can lose win rate and still "
        f"make more ₹.",
        f"- {len(small_win)} alerts had a positive R but lost after costs (brokerage, STT, exchange charges on a small "
        f"move), so R and ₹ can have opposite signs on small moves.",
        "- ₹ an alert (total / judged alerts) is the number that compares rules with different alert counts.",
    ]


def report(rows: list[dict], results: list[dict], tuning: list[str], other: list[str], notes: list[str],
           regime_lines: list[str] = ()) -> str:
    top = sorted(results, key=lambda x: (-(x["oos"]["total"] or 0)))
    eligible = [x for x in top if x["oos"]["a_day"] >= 1.0]
    live = next(x for x in results if x["rule"].name == LIVE)
    out = [f"# Options lane qualification matrix ({', '.join([tuning[0], other[-1]])})", "", f"Label: {LABEL}.", "",
           f"Tuning days (in-sample): {', '.join(tuning)}. Out-of-sample days: {', '.join(other)} ({len(other)}).",
           f"Triggers judged: {len(rows)} ALERTED with qualification scoring only (no rule applied), "
           f"{sum(1 for r in rows if r['result'] == 'NO_BARS')} with no contract bars after the alert (not in win rate, "
           "R or ₹). Every rule below is a filter on that one table.", "", *notes, "",
           f"Maximum drawdown: {DEFINITION}.", "",
           "## Top 10 out-of-sample (at least 1 alert a day)", "", HEAD,
           *[_line(x["rule"].name, x["oos"]) for x in eligible[:10]], "",
           "Same rules on the tuning days:", "", HEAD, *[_line(x["rule"].name, x["is"]) for x in eligible[:10]], "",
           "## The live rule (3 of 4, ADX 20)", "", HEAD, _line("out-of-sample", live["oos"]),
           _line("tuning days", live["is"]), _line("all days", live["all"]), "",
           "## Method: why win rate, average R and ₹ disagree", "", *method_notes(rows), "",
           "## Every rule, out-of-sample (sorted by ₹ total)", "", HEAD,
           *[_line(x["rule"].name, x["oos"]) for x in top], "",
           "## Every rule, tuning days 23 and 26 Oct (same order)", "", HEAD,
           *[_line(x["rule"].name, x["is"]) for x in top], "",
           "## Every rule, all days (same order)", "", HEAD, *[_line(x["rule"].name, x["all"]) for x in top], ""]
    return "\n".join(out[:out.index("## Method: why win rate, average R and ₹ disagree")] + list(regime_lines)
                     + out[out.index("## Method: why win rate, average R and ₹ disagree"):])


RHEAD = ("| Rule | OOS alerts | OOS ₹ | OOS ₹ an alert | OOS win | OOS avg R | OOS PF | IS alerts | IS ₹ | IS win | "
         "IS avg R | IS PF |\n|---|---|---|---|---|---|---|---|---|---|---|---|")


def _short(s: dict) -> list[str]:
    pf = "-" if s["pf"] is None else ("inf" if s["pf"] == float("inf") else f"{s['pf']:.2f}")
    win = "-" if s["win"] is None else f"{s['win'] * 100:.0f} %"
    r = "-" if s["avg_r"] is None else f"{s['avg_r']:+.2f}"
    return [str(s["alerts"]), _rs(s["total"]), _rs(s["per_alert"]), win, r, pf]


def regime_section(rows: list[dict], rules: list, tuning: list[str], other: list[str]) -> list[str]:
    """Every rule per NIFTY regime at the trigger, the best per regime, and the switching rule against the single best
    (chosen on the tuning days: an honest out-of-sample; and chosen on the out-of-sample days themselves: an upper
    bound, not a result)."""
    days = sorted({r["session"] for r in rows})
    out = ["## NIFTY regime", "", f"Basis: {REGIME_BASIS}.", "",
           "| Day | Day regime (previous close) | Triggers uptrend / downtrend / sideways / unknown |", "|---|---|---|"]
    for d in tuning + other:
        mine = [r for r in rows if r["session"] == d]
        counts = " / ".join(str(sum(1 for r in mine if r["regime"] == g)) for g in (*REGIMES, "unknown"))
        out.append(f"| {d}{' (tuning)' if d in tuning else ''} | {mine[0]['day_regime'] if mine else '-'} | {counts} |")
    out.append("")
    for g in REGIMES:
        pool = [r for r in rows if r["regime"] == g]
        res = sorted(((rule, stats([r for r in pool if rule.passes(r)], other), stats([r for r in pool if rule.passes(r)],
                                                                                     tuning)) for rule in rules),
                     key=lambda x: -x[1]["total"])
        pick = best(rules, rows, other, g)
        out += [f"### {g}: {len(pool)} triggers ({sum(1 for r in pool if r['session'] in other)} out-of-sample)", "",
                f"Best out-of-sample (most ₹, at least 10 judged alerts): "
                f"{pick.name if pick else 'take nothing (every rule loses or has too few alerts)'}. "
                f"Best on the tuning days: {(best(rules, rows, tuning, g) or Rule('take nothing')).name}.", "", RHEAD,
                *[f"| {rule.name} | " + " | ".join(_short(o) + [_short(i)[k] for k in (0, 1, 3, 4, 5)]) + " |"
                  for rule, o, i in res], ""]
    honest, single_is = switch(rules, rows, tuning, "chosen on the tuning days")
    upper, single_oos = switch(rules, rows, other, "chosen on the out-of-sample days: upper bound")
    out += ["### Regime-switching rule vs the single best rule", "",
            "Chosen on the tuning days (23 and 26 Oct) and judged on the other days: the honest out-of-sample test. "
            "Chosen on the out-of-sample days and judged on them: the most switching could have added (look-ahead, "
            "an upper bound, not a result).", "", HEAD]
    for name, rule in ((honest.name, honest), (f"single best on the tuning days: {getattr(single_is, 'name', 'none')}",
                                                single_is),
                       (upper.name, upper), (f"single best out-of-sample: {getattr(single_oos, 'name', 'none')}",
                                             single_oos)):
        kept = [r for r in rows if rule is not None and rule.passes(r)]
        out.append(_line(name, stats(kept, other)))
    out.append("")
    return out


def _judged(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["result"] != "NO_BARS" and r.get("net_per_lot") not in (None, "")]


def same_candle(rows: list[dict], days: list[str]) -> dict:
    """Alerts whose stop and T1 were reached inside one 1-minute bar: how many, their share of the judged alerts, and
    the ₹ total read stop first (the rule in force) and target first (the optimistic reading)."""
    judged = [r for r in _judged(rows) if r["session"] in days]
    both = [r for r in judged if r.get("ambiguous") in (True, "True")]
    stop_first = sum(float(r["net_per_lot"]) for r in judged)
    target_first = stop_first + sum(float(r["net_target_first"]) - float(r["net_per_lot"]) for r in both
                                    if r.get("net_target_first") not in (None, ""))
    return {"judged": len(judged), "both": len(both), "share": round(len(both) / len(judged), 4) if judged else None,
            "stop_first": round(stop_first, 2), "target_first": round(target_first, 2)}


CAPS = (None, 3, 5, 8)   # open-position caps of the portfolio table (owner MVP 11 Nov 2026)
_RESULT = {"T1": "TARGET", "STOP": "STOP", "TIME": "TIME_POSITIVE", "NO_BARS": "DATA_UNAVAILABLE"}


def portfolio(rows: list[dict], days: list[str], cap: int | None) -> dict:
    """The matrix's 1-lot judged alerts through the one portfolio simulator (backtest.research.portfolio, first
    qualified, at most ``cap`` positions open; None: no cap): a position opens at its alert minute and stays open until
    its exit bar has closed; an alert arriving while ``cap`` are open is refused at its own time. The net is the row's
    own 1-lot net after costs; the drawdown is the one definition (research.metrics). Alerts with no bars after them
    (NO_BARS) are left out (no exit to hold to)."""
    from backtest.research import portfolio as sim
    from backtest.research.costs import dated
    trades = [{**r, "fired_at": r.get("fired_at") or r["bar_close_at"], "result": _RESULT.get(r["result"], r["result"]),
               "net": float(r["net_per_lot"]), "entry_fill": float(r["entry"]), "exit_fill": float(r["exit"]),
               "stop_fill_plan": float(r["stop"]), "lot": float(r.get("lot_size") or 0),
               "loss_per_lot": (float(r["entry"]) - float(r["stop"])) * float(r.get("lot_size") or 0)}
              for r in _judged(rows) if r["session"] in days and r.get("exit_at")]
    out = sim.simulate(trades, days, sim.Config(cap=cap), lambda d: dated(d)[0])
    return {"taken": out["taken"], "refused": out["refused"], "total": out["total"], "max_dd": out["max_dd"],
            "pf": out["pf"], "per_alert": out["per_trade"], "peak_open": out["peak_open"],
            "peak_capital": out["peak_capital"], "avg_capital": out["avg_capital"]}


def zero_days(rows: list[dict], rule, days: list[str], regime: str | None = None) -> list[str]:
    """The days on which ``rule`` takes no alert (``regime``: none of that regime's triggers)."""
    kept = {r["session"] for r in rows if rule.passes(r) and (regime is None or r.get("regime") == regime)}
    return [d for d in days if d not in kept]


def router_section(rows: list[dict], live, route, tuning: list[str], other: list[str]) -> list[str]:
    """The live router against the live single rule on the same rows, costs and judge, plus the three method checks."""
    every = tuning + other
    out = ["## Regime router vs the live rule (same rows, same judge, same costs)", "",
           f"Data: {len(rows)} triggers on {len(every)} recorded days ({len(tuning)} tuning, {len(other)} out-of-sample), "
           f"{sum(1 for r in rows if r['result'] == 'NO_BARS')} with no contract bars after the alert; regime at the "
           f"trigger: " + ", ".join(f"{g} {sum(1 for r in rows if r.get('regime') == g)}" for g in (*REGIMES, "unknown"))
           + ". The router's picks were read from these same days (the uptrend and sideways rules were the best per "
           f"regime on them): every router figure here is a {POST_TUNING}.", "", HEAD]
    for name, rule in ((f"router: {route.name}", route), (f"live: {live.name}", live)):
        kept = [r for r in rows if rule.passes(r)]
        out += [_line(f"{name}, out-of-sample", stats(kept, other)), _line(f"{name}, tuning days", stats(kept, tuning)),
                _line(f"{name}, all days", stats(kept, every))]
    out += ["", "### Same-candle stop and T1 (a 1-minute bar touching both; the judge takes the stop first)", "",
            "| Rule | Days | Judged | Both in one bar | % of judged | ₹ stop first (in force) | ₹ target first |",
            "|---|---|---|---|---|---|---|"]
    for name, rule in (("router", route), ("live", live)):
        kept = [r for r in rows if rule.passes(r)]
        for label, days in (("out-of-sample", other), ("tuning", tuning), ("all", every)):
            c = same_candle(kept, days)
            share = "-" if c["share"] is None else f"{c['share'] * 100:.1f} %"
            out.append(f"| {name} | {label} | {c['judged']} | {c['both']} | {share} | {_rs(c['stop_first'])} | "
                       f"{_rs(c['target_first'])} |")
    out += ["", "### Portfolio, applied in time order (a cap refuses an alert at its own time)", "",
            "| Rule | Days | Cap | Taken | Refused by the cap | ₹ after costs | ₹ an alert | Profit factor | "
            "Max drawdown ₹ | Peak open | Peak capital ₹ | Average capital ₹ |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, rule in (("router", route), ("live", live)):
        kept = [r for r in rows if rule.passes(r)]
        for label, days in (("out-of-sample", other), ("all", every)):
            for cap in CAPS:
                p = portfolio(kept, days, cap)
                pf = "-" if p["pf"] is None else ("inf" if p["pf"] == float("inf") else f"{p['pf']:.2f}")
                out.append(f"| {name} | {label} | {cap or 'none'} | {p['taken']} | {p['refused']} | {_rs(p['total'])} | "
                           f"{_rs(p['per_alert'])} | {pf} | {_rs(p['max_dd'])} | {p['peak_open']} | "
                           f"{_rs(p['peak_capital'])} | {_rs(p['avg_capital'])} |")
    out += ["", "Peak open positions a day with no cap (router / live): " + "; ".join(
        f"{d} {portfolio([r for r in rows if route.passes(r)], [d], None)['peak_open']} / "
        f"{portfolio([r for r in rows if live.passes(r)], [d], None)['peak_open']}" for d in every) + ".", "",
        "### Days with no alert", "", "| Rule | Any regime | uptrend | downtrend | sideways |", "|---|---|---|---|---|"]
    for name, rule in (("router", route), ("live", live), *((f"{g} rule alone: {p.name}", p) for g, p in
                                                           route.by_regime.items() if p is not None)):
        cells = [", ".join(zero_days(rows, rule, every, g)) or "none" for g in (None, *REGIMES)]
        out.append(f"| {name} | " + " | ".join(cells) + " |")
    out.append("")
    return out


def evening_part(args, days: list[str], at) -> list[dict]:
    """The evening ranking of the session before each day, every candidate side scored (lane_evening), written as
    ``<csv>-evening.csv``. The regime is NIFTY's at that evening's last 5-minute bar (``at``)."""
    from datetime import date
    import shared.session
    from backtest.sandbox import lane_evening
    from ideas import tomorrow_watchlist as tw
    from shared.contracts.ideas_params import load_params
    from ideas.ideas.store import IdeaStore
    store, params, cfg = IdeaStore(args.evening_store, "LIVE"), load_params(), tw.load_settings()
    out = []
    for d in days:
        target = date.fromisoformat(d)
        built = shared.session.previous_session(target)
        regime = WORDS.get(at({"entry_at": f"{built.isoformat()}T15:30:00+05:30"}), "unknown")
        out += lane_evening.evening_rows(store, Path(args.data_dir), target, built, params, cfg, regime)
    path = Path(args.csv).with_name(Path(args.csv).stem + "-evening.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]) if out else ["target"])
        w.writeheader()
        w.writerows(out)
    return out


def stored_lists(ledger: str | None, days: list[str]) -> dict:
    """{target session: [pick symbols]} of the evening lists stored in the paper ledger (read only)."""
    if not ledger:
        return {}
    from ideas import tomorrow_watchlist_read as twr
    from ideas.paper_ledger import PaperLedger
    out = {}
    for d in days:
        body = (twr.read(PaperLedger(ledger), d) or {}).get("body") or {}
        if body.get("target_session") == d:
            out[d] = [p["symbol"] for p in body.get("picks") or []]
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Score every qualification rule offline on replayed lane runs "
                                                 "(SIMULATED; no Kite, no orders).")
    parser.add_argument("--runs", required=True, help="the lane_check folders' parent: one sub-folder per day")
    parser.add_argument("--days", required=True)
    parser.add_argument("--tuning", required=True, help="the in-sample days, comma-separated")
    parser.add_argument("--md", required=True)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--data-dir", required=True, help="the replay data root (NIFTY 1-minute bars, the gate cache)")
    parser.add_argument("--evening-store", help="a COPY of the decisions store (its daily closes): adds the evening-list "
                                                "analysis (backtest.sandbox.lane_evening)")
    parser.add_argument("--watchlist-ledger", help="the paper ledger holding the stored evening lists")
    parser.add_argument("--note", action="append", default=[], help="a line added under the label (repeatable)")
    parser.add_argument("--hypothesis", default="re-score every qualification rule on the recorded days",
                        help="what this run tests (the experiment registry's entry)")
    parser.add_argument("--decision", default="measure only", help="what was decided from this run")
    parser.add_argument("--reason", default="matrix re-run", help="why")
    args = parser.parse_args(argv)
    days = [d.strip() for d in args.days.split(",") if d.strip()]
    tuning = [d for d in days if d in {t.strip() for t in args.tuning.split(",")}]
    other = [d for d in days if d not in tuning]
    rows = [r for d in days for r in table(Path(args.runs) / d)]
    at = label_regimes(rows, Path(args.data_dir))
    evening = evening_part(args, days, at) if args.evening_store else []
    with open(args.csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    route = router()
    rules = grid() + [route]
    results = scored(rows, rules, tuning, other)
    live = next(r for r in rules if r.name == LIVE)
    extra = router_section(rows, live, route, tuning, other) + regime_section(rows, rules[:-1], tuning, other)
    if args.evening_store:
        from backtest.sandbox import lane_evening
        extra += lane_evening.section(evening, rows, tuning, other, stored_lists(args.watchlist_ledger, days), live)
    Path(args.md).write_text(report(rows, results, tuning, other, args.note, extra), encoding="utf-8")
    for x in sorted(results, key=lambda x: -(x["oos"]["total"] or 0))[:10]:
        print(_line(x["rule"].name, x["oos"]))
    print("registered", register_run(args, days, tuning, results, route, live))
    return 0


def register_run(args, days: list[str], tuning: list[str], results: list[dict], route, live) -> Path:
    """Every matrix run is a new experiment in the registry (research.registry; never overwrites an earlier one).
    The router's figures are judged on the days its picks were read from: labelled post-initial-tuning."""
    from backtest.research import registry
    by_name = {x["rule"].name: x for x in results}
    figures = {name: {k: by_name[rule.name][k] for k in ("is", "oos", "all")}
               for name, rule in (("router", route), ("live single rule", live))}
    return registry.register_experiment({
        "name": f"lane-matrix-{Path(args.md).stem}", "hypothesis": args.hypothesis,
        "baseline": f"live single rule: {live.name}", "candidate": f"every grid rule and {route.name}",
        "changes": args.note or ["re-run"],
        "dataset": {"days": days, "tuning_days": tuning, "runs": str(args.runs), "data_dir": str(args.data_dir),
                    "csv": registry.file_ref(Path(args.csv))},
        "assumptions": [LABEL, "1 lot after costs", "stop first when one bar touches both"],
        "results": {"report": str(args.md), "rules": len(results), "figures": figures},
        "decision": args.decision, "reason": args.reason, "status": "OK",
        "tuned_on": sorted(set(tuning) | set(registry.THIRTEEN)), "judged_on": days})


if __name__ == "__main__":
    sys.exit(main())
