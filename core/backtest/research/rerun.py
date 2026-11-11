"""Re-run the execution models and the portfolios on an existing matrix CSV (MM-MVP-020 to 027). SIMULATED.

No new replay: the triggers, their contracts, entries, stops, targets, regimes and qualification components come from a
lane_matrix CSV; the contracts' 1-minute bars are read from a data root (backtest.sandbox.ports.RecordedBars, the
bars the matrix walked). Each alert is first re-walked with the matrix's own judge (lane_outcome.walk) and compared
with the CSV (the parity line: the bars are the same bars), then simulated with each execution model and exit variant.

    python -m backtest.research.rerun --csv FILE --data-dir DIR --tuning 2026-10-23,2026-10-26 --md OUT.md \
        [--risk-budget 10000] [--register]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from backtest.research import costs as research_costs
from backtest.research import execution, metrics, portfolio, registry, scenarios

TEXT = ("session", "bar_close_at", "fired_at", "exit_at", "contract", "symbol", "side", "family", "source", "result",
        "regime", "day_regime")


def _value(v: str):
    if v in ("True", "False"):
        return v == "True"
    if v == "":
        return None
    try:
        return float(v)
    except ValueError:
        return v


def read_table(path: Path) -> list[dict]:
    """A lane_matrix CSV with its values typed back (booleans, numbers, None for empty)."""
    with open(path, newline="", encoding="utf-8") as fh:
        return [{k: (v if k in TEXT else _value(v)) for k, v in r.items()} for r in csv.DictReader(fh)]


def score(row: dict) -> int:
    """The qualification score at the trigger: components agreeing (ADX: at least 20 with its side's DI ahead)."""
    adx = row.get("adx") is not None and row.get("di_gap") is not None and row["adx"] >= 20 and row["di_gap"] > 0
    return int(adx) + sum(1 for c in ("supertrend", "breakout", "ema", "fisher", "edge", "market") if row.get(c) is True)


def maturity_map() -> dict:
    """{family: APPROVED_LIVE} for the owner-approved live setups of config/my_strategies.yaml (family MY_<ID>)."""
    from config_cache import parse_yaml
    path = Path(__file__).resolve().parents[2] / "config" / "my_strategies.yaml"
    data = parse_yaml(path.read_bytes(), str(path)) or {}
    return {"MY_" + s["id"].upper().replace("-", "_"): "APPROVED_LIVE" for s in data.get("strategies") or []
            if s.get("status") == "live"}


def groups(data_dir: Path) -> tuple[dict, set]:
    """({symbol: sector} from the data root's NIFTY Total Market catalogue, NIFTY 50 members)."""
    sectors, fifty = {}, set()
    cat = Path(data_dir) / "catalogue" / "nifty_total_market.json"
    if cat.is_file():
        sectors = {r["symbol"]: r.get("industry") or "unknown"
                   for r in json.loads(cat.read_text(encoding="utf-8")).get("rows") or []}
    n50 = Path(__file__).resolve().parents[2] / "config" / "nifty50_constituents.json"
    if n50.is_file():
        fifty = {r["symbol"] for r in json.loads(n50.read_text(encoding="utf-8")).get("rows") or []}
    return sectors, fifty


def enrich(row: dict, sectors: dict, fifty: set, maturity: dict) -> dict:
    sym = str(row["symbol"])
    index = sym.upper() in scenarios.INDEX_ROOTS
    return {**row, "sector": "Index" if index else sectors.get(sym, "unknown"),
            "index_group": sym if index else ("NIFTY 50 stock" if sym in fifty else "other stock"),
            "score": score(row), "maturity": maturity.get(row.get("family"), "EXPERIMENTAL")}


class Walker:
    """Bars and session times per day, read once."""

    def __init__(self, data_dir: Path):
        import shared.session
        from ideas.ideas.lifecycle import plan_exit_time
        from ideas.ideas.params import load_params
        self.data_dir, self._bars, self._times = Path(data_dir), {}, {}
        self.sched, self.params, self.plan_exit_time = shared.session.load(), load_params(), plan_exit_time

    def bars(self, day: str, contract: str) -> list:
        from backtest.sandbox.ports import RecordedBars
        from ideas.clock import IST
        if day not in self._bars:
            self._bars[day] = RecordedBars(self.data_dir, date.fromisoformat(day))
        return [c for c in self._bars[day].minute(contract) if c.open_time.astimezone(IST).date().isoformat() == day]

    def times(self, day: str) -> tuple[datetime | None, datetime]:
        if day not in self._times:
            d = date.fromisoformat(day)
            t = self.plan_exit_time(self.params, d)
            plan = self.sched.at(d, t) if t is not None else None
            close = self.sched.at(d, self.sched.last_bar_open(d, "FO")) + timedelta(minutes=1)
            self._times[day] = (plan, close)
        return self._times[day]


def alert_at(row: dict) -> str:
    """The alert's time: its trigger candle's close. The matrix CSV's ``fired_at`` column is not the alert's own time for
    a third of the rows (lane_matrix.table read it from the LAST lane row of the idea, a later pass; fixed with this
    change), while the outcomes were walked from the ALERTED row's own time, which falls in the trigger close's minute:
    starting the walk one minute after the trigger close reproduces every CSV result and exit (the parity line)."""
    return row["bar_close_at"]


def start_of(row: dict) -> datetime:
    return datetime.fromisoformat(alert_at(row)).replace(second=0, microsecond=0) + timedelta(minutes=1)


def legacy_parity(rows: list[dict], walker: Walker) -> dict:
    """The matrix's own judge re-run on these bars against the CSV: same result and exit price = the same bars."""
    from backtest.sandbox.lane_outcome import walk
    same = differ = 0
    examples = []
    for r in rows:
        plan, close = walker.times(r["session"])
        w = walk(float(r["entry"]), float(r["stop"]), r.get("t1"), walker.bars(r["session"], r["contract"]),
                 start_of(r), plan or close)
        ok = w["result"] == r["result"] and (w["exit"] is None and r.get("exit") is None or
                                             (w["exit"] is not None and r.get("exit") is not None
                                              and abs(w["exit"] - float(r["exit"])) < 1e-6))
        same += ok
        if not ok:
            differ += 1
            if len(examples) < 5:
                examples.append(f"{r['session']} {r['contract']} csv {r['result']} {r.get('exit')} -> {w['result']} "
                                f"{w['exit']}")
    return {"rows": len(rows), "same": same, "differ": differ, "examples": examples}


def run_models(rows: list[dict], walker: Walker, models: list[str], variants: list[str], all_costs: dict) -> dict:
    """{(model, variant): [trade]} for every row."""
    from option_charges import friction_for, slippage_floor
    tick = slippage_floor(all_costs) or 0.05
    out = {}
    cells = {}
    for r in rows:
        cells[id(r)] = friction_for(r["contract"], float(r["entry"]), r["fired_at"])
    for m in models:
        for v in variants:
            trades = []
            for r in rows:
                plan, close = walker.times(r["session"])
                start = start_of(r)
                day_costs, _ = research_costs.dated(r["session"], all_costs)
                sim = execution.simulate(ask=float(r["entry"]), stop=float(r["stop"]), target=r.get("t1"),
                                         bars=walker.bars(r["session"], r["contract"]), start=start,
                                         exit_at=execution.exit_time(v, start, plan, close), lot=r.get("lot_size"),
                                         model=execution.MODELS[m], cell=cells[id(r)], tick=tick, costs=day_costs,
                                         symbol=r["contract"])
                trades.append({**{k: r.get(k) for k in ("session", "bar_close_at", "symbol", "side", "family",
                                                        "contract", "regime", "sector", "index_group", "score",
                                                        "maturity")}, "fired_at": alert_at(r), **sim, "exit_rule": v})
            out[(m, v)] = trades
    return out


def _rs(v) -> str:
    return "-" if v is None else f"{v:,.0f}"


def _pf(v) -> str:
    return "-" if v is None else ("inf" if v == float("inf") else f"{v:.2f}")


PHEAD = ("| Portfolio | Taken | Refused (reasons) | Lots | ₹ after costs | ₹ a trade | PF | Max drawdown ₹ | Peak open | "
         "Peak capital ₹ | Average capital ₹ | Peak premium at risk ₹ | Stopped: planned / realised loss ₹ |\n"
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def pline(name: str, p: dict) -> str:
    reasons = ", ".join(f"{k} {v}" for k, v in sorted(p["refused_by"].items())) or "-"
    return (f"| {name} | {p['taken']} | {p['refused']} ({reasons}) | {p['lots']} | {_rs(p['total'])} | "
            f"{_rs(p['per_trade'])} | {_pf(p['pf'])} | {_rs(p['max_dd'])} | {p['peak_open']} | {_rs(p['peak_capital'])} "
            f"| {_rs(p['avg_capital'])} | {_rs(p['peak_risk'])} | {_rs(p['planned_stop_loss'])} / "
            f"{_rs(p['realised_stop_loss'])} ({p['stopped']}) |")


def legacy_dd(rows: list[dict], days: list[str]) -> dict:
    """The 10 Nov figures re-derived: alert order with the replay's file order, alert order by symbol, and the one
    definition (exit minute)."""
    def dd(nets):
        peak = cum = worst = 0.0
        for n in nets:
            cum += n
            peak = max(peak, cum)
            worst = max(worst, peak - cum)
        return round(worst, 2)
    j = [r for r in rows if r["session"] in days and r["result"] != "NO_BARS" and r.get("net_per_lot") is not None]
    ties = {}
    for r in j:
        ties[(r["session"], r["fired_at"])] = ties.get((r["session"], r["fired_at"]), 0) + 1
    return {"file_order": dd([r["net_per_lot"] for r in sorted(j, key=lambda r: (r["session"], r["fired_at"]))]),
            "by_symbol": dd([r["net_per_lot"] for r in sorted(j, key=lambda r: (r["session"], r["fired_at"], r["symbol"]))]),
            "one_definition": metrics.max_drawdown([{**r, "net": r["net_per_lot"]} for r in j]),
            "tie_groups": sum(1 for v in ties.values() if v > 1), "largest_tie": max(ties.values()) if ties else 0,
            "trades": len(j), "total": round(sum(r["net_per_lot"] for r in j), 2)}


def build(args) -> tuple[str, dict]:
    from backtest.sandbox import lane_matrix
    rows_all = read_table(Path(args.csv))
    days = sorted({r["session"] for r in rows_all})
    tuning = [d for d in days if d in set(args.tuning.split(","))]
    other = [d for d in days if d not in tuning]
    sectors, fifty = groups(Path(args.data_dir))
    maturity = maturity_map()
    route = lane_matrix.router()
    live = next(r for r in lane_matrix.grid() if r.name == lane_matrix.LIVE)
    rules = {"router": route, "live single rule": live}
    picked = {name: [enrich(r, sectors, fifty, maturity) for r in rows_all if rule.passes(r)]
              for name, rule in rules.items()}
    walker = Walker(Path(args.data_dir))
    all_costs = research_costs.load()
    parity = legacy_parity(picked["router"] + picked["live single rule"], walker)
    variants = list(execution.EXIT_VARIANTS)
    sims = {name: run_models(rows, walker, list(execution.MODELS), variants, all_costs) for name, rows in picked.items()}

    def costs_of(day):
        return research_costs.dated(day, all_costs)[0]

    caps = (None, 3, 5, 8)
    port = {}
    for m in ("base", "stress"):
        for cap in caps:
            port[(m, cap, "first")] = portfolio.simulate(sims["router"][(m, "plan")], days,
                                                         portfolio.Config(cap=cap), costs_of)
    for policy in portfolio.POLICIES:
        for cap in (3, 5):
            port[("base", cap, policy)] = portfolio.simulate(sims["router"][("base", "plan")], days,
                                                             portfolio.Config(cap=cap, policy=policy), costs_of)
    grouped = {cap: portfolio.simulate(sims["router"][("base", "plan")], days,
                                       portfolio.Config(cap=cap, max_per_sector=2, max_per_underlying=1), costs_of)
               for cap in (3, 5)}
    sized = {cap: portfolio.simulate(sims["router"][("base", "plan")], days,
                                     portfolio.Config(cap=cap, max_per_sector=2, max_per_underlying=1,
                                                      risk_budget=args.risk_budget), costs_of)
             for cap in (3, 5)}
    dd = legacy_dd(picked["router"], other)
    label = registry.validation(registry.THIRTEEN, days)
    md = report(args, days, tuning, other, picked, sims, port, grouped, sized, parity, dd, label, all_costs)
    results = {"parity": parity, "drawdown": {k: v for k, v in dd.items()},
               "models": {f"{n}|{m}|{v}": {**metrics.summary(t, days), **{k: c for k, c in
                                                                         execution.classify_counts(t).items()
                                                                         if k != "unavailable_reasons"}}
                          for n, s in sims.items() for (m, v), t in s.items()},
               "portfolios": {f"{m}|cap {c}|{p}": {k: v for k, v in r.items() if k not in ("trades",)}
                              for (m, c, p), r in port.items()}}
    return md, results


def summary_lines(days, picked, sims, port) -> list[str]:
    """The few numbers the owner reads first, computed from the tables below."""
    matrix = sum(r["net_per_lot"] or 0 for r in picked["router"] if r["result"] != "NO_BARS")
    s = {m: metrics.summary(sims["router"][(m, "plan")], days) for m in execution.MODELS}
    boot = {m: metrics.bootstrap(sims["router"][(m, "plan")], days) for m in ("base", "stress")}
    best_v = max((v for v in execution.EXIT_VARIANTS if v != "plan"),
                 key=lambda v: metrics.summary(sims["router"][("base", v)], days)["total"])
    c3, c5 = port[("base", 3, "first")], port[("base", 5, "first")]
    s3, s5 = port[("stress", 3, "first")], port[("stress", 5, "first")]
    return ["## In short", "",
            f"- Router, 1 lot each, every alert: the 10 Nov judge said ₹{matrix:,.0f}; selling at the bid with the "
            f"measured spread gives ₹{s['optimistic']['total']:,.0f} (optimistic), ₹{s['base']['total']:,.0f} (base) and "
            f"₹{s['stress']['total']:,.0f} (stress). Base: {boot['base']['p_positive'] * 100:.0f} % of day-resamples "
            f"above 0; stress: {boot['stress']['p_positive'] * 100:.0f} %.",
            f"- After the measured spread the result is {'positive' if s['base']['total'] > 0 else 'not positive'}; in "
            f"the stress case it is {'positive' if s['stress']['total'] > 0 else 'not positive'}"
            + (": the result depends on fills near the quote (on a cheap stock option one tick is a large share of "
               "the premium)." if s["base"]["total"] > 0 >= s["stress"]["total"] else "."),
            f"- A trader can hold only a few at once: the 3- and 5-position portfolios take {c3['taken']} and "
            f"{c5['taken']} of {c3['taken'] + c3['refused']} alerts and make ₹{c3['total']:,.0f} and ₹{c5['total']:,.0f} "
            f"(base), ₹{s3['total']:,.0f} and ₹{s5['total']:,.0f} (stress).",
            f"- Best time-exit variant other than the plan exit (base): {best_v}, "
            f"₹{metrics.summary(sims['router'][('base', best_v)], days)['total']:,.0f} against "
            f"₹{s['base']['total']:,.0f} at the plan exit.",
            "- Every router figure is judged on the days its picks were read from: a post-initial-tuning comparison — "
            "not independent validation. No rule or setting was changed."]


def report(args, days, tuning, other, picked, sims, port, grouped, sized, parity, dd, label, all_costs) -> str:
    out = ["# Execution-aware outcomes and portfolios (13 recorded days)", "",
           f"Label: {execution.LABEL}; same-day judge; {label}.", "",
           f"Days: {', '.join(days)} ({len(days)}). The qualification grid was tuned on {', '.join(tuning)}; the regime "
           "router's picks were read from all 13 days, so EVERY router figure below is a post-initial-tuning comparison "
           "— not independent validation.", "",
           f"Inputs: the 10 Nov matrix CSV ({Path(args.csv).name}: triggers, contracts, entries, stops, T1, regimes, "
           f"components) and the contracts' 1-minute bars from {args.data_dir} (the 9 Nov after-close backup the matrix "
           "walked). No new replay.", "",
           f"Bars check: the matrix's own judge (lane_outcome.walk) re-run on these bars gives the CSV's result and exit "
           f"price for {parity['same']} of {parity['rows']} alerts ({parity['differ']} differ"
           + (": " + "; ".join(parity["examples"]) if parity["examples"] else "") + ").", "",
           *summary_lines(days, picked, sims, port), "",
           "## One drawdown definition (₹50,073 vs ₹52,788 reconciled)", "",
           f"Definition from now on: {metrics.DEFINITION}. lane_matrix's tables and the portfolio simulator both use "
           "research.metrics.max_drawdown.", "",
           f"Router, out-of-sample days, 1 lot after costs ({dd['trades']} trades, ₹{dd['total']:,.0f}): alert order "
           f"keeping the replay's file order inside a second = ₹{dd['file_order']:,.0f} (the matrix table's 50,073); "
           f"alert order with ties sorted by symbol = ₹{dd['by_symbol']:,.0f} (the portfolio table's 52,788). "
           f"{dd['tie_groups']} groups of alerts fired in the same second (up to {dd['largest_tie']}), so both figures "
           "depended on an arbitrary tie order. Booked at the exit minute, the one definition gives "
           f"₹{dd['one_definition']:,.0f} on the same trades and the same 10 Nov fills: the figure every table now "
           "shows.", ""]
    out += ["## Costs (dated fee schedule, primary sources)", "",
            "Charges come from option_charges.round_trip on the schedule of each trade date (option_charges."
            "schedule_for). Slippage is in the fills below, never charged twice.", "",
            *research_costs.markdown(days, all_costs)]
    out += ["## Execution models", "", "| Model | What it assumes |", "|---|---|",
            *[f"| {m.name} | {m.words} |" for m in execution.MODELS.values()], "",
            "Bars are traded prices read as the mid; the bid is mid x (1 - half-spread), the half-spread measured per "
            "class, time of day and premium band (config/friction_table.json, Kite quotes). A stop fills at the worse "
            "of the stop and the bar's open (a gap), at the bid, minus the slippage. A T1 limit fills only when the bid "
            "traded through it. Slippage ticks, the stress multiplier and the near-flat band (|R| < "
            f"{execution.NEAR_FLAT_R}) are UNCALIBRATED conventions: no fill records of these alerts exist. Tick 0.05 "
            "for every contract (stock options on underlyings under ₹250 tick 0.01, so their slippage is overstated here).",
            "",
            "Alert time: the trigger candle's close. The 10 Nov CSV's fired_at column was a later lane row's time for "
            "a third of the alerts (fixed in lane_matrix.table with this change); the 10 Nov outcomes themselves were "
            "walked from the right time (the bars check above), but its portfolio table opened those positions late.",
            ""]
    for name in ("router", "live single rule"):
        out += [f"### {name}: plan exit (the live flat time), every day", "",
                scenarios.HEAD.format(key="Model"),
                *[scenarios.row(f"{m} (gaps {execution.classify_counts(t)['gaps']}, both in one bar "
                                f"{execution.classify_counts(t)['ambiguous']})", t, days)
                  for m in execution.MODELS for t in [sims[name][(m, "plan")]]], ""]
        c = execution.classify_counts(sims[name][("base", "plan")])
        out += [f"Unjudged under the base model: {c[execution.UNAVAILABLE]} of {c['alerts']} ("
                + (", ".join(f"{k}: {v}" for k, v in c["unavailable_reasons"].items()) or "none")
                + f"); minutes missing inside a hold: {c['missing_minutes']}; time exits read from a bar over "
                f"{execution.STALE_MINUTES} minutes old: {c['stale_exits']}.", "",
                f"Matrix figure for comparison (1 lot, stop / T1 touch / plan close, no spread): "
                f"₹{sum(r['net_per_lot'] or 0 for r in picked[name] if r['result'] != 'NO_BARS'):,.0f}.", ""]
    out += ["## Time-exit variants (router)", "", "| Exit | Model | Alerts | Target | Stop | Time + | Time - | Near flat | "
            "No data | ₹ after costs | ₹ a trade | Win | Max drawdown ₹ |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in execution.EXIT_VARIANTS:
        for m in ("base", "stress"):
            out.append(scenarios.row(f"{v} | {m}", sims["router"][(m, v)], days))
    out += ["", "plan = the live flat time (ideas.yaml plan_exit through shared.session); 15m-60m = that long after "
            "entry, never past the plan exit; close = the F&O session's last bar (shared.session).", ""]
    out += ["## Portfolio (router, chronological, plan exit)", "",
            "A position is open from its alert minute until its exit bar has closed; same-minute alerts compete by the "
            "allocation policy; a refused alert is refused at its own time. 1 lot each unless sized.", "",
            "### Caps, first qualified", "", PHEAD]
    for m in ("base", "stress"):
        for cap in (None, 3, 5, 8):
            out.append(pline(f"{m}, {'no cap' if cap is None else f'cap {cap}'}", port[(m, cap, "first")]))
    out += ["", "Concurrency with no cap (base; share of session minutes with k open): "
            + portfolio.concurrency_share(port[("base", None, "first")]) + ".", "",
            "### Allocation policies (base)", "", PHEAD]
    for cap in (3, 5):
        for policy in portfolio.POLICIES:
            out.append(pline(f"cap {cap}, {policy}", port[("base", cap, policy)]))
    out += ["", "### Group caps and risk sizing (base, first qualified)", "", PHEAD,
            *[pline(f"cap {c}, max 2 per sector, 1 per underlying", grouped[c]) for c in (3, 5)],
            *[pline(f"cap {c}, groups, risk ₹{args.risk_budget:,.0f} a trade", sized[c]) for c in (3, 5)], "",
            f"Risk sizing: lots = floor(₹{args.risk_budget:,.0f} / planned loss of one lot at the stop, costs and the "
            "model's stop slippage included). The budget is a SCENARIO input of this simulation (no personal limit "
            "exists: D-006, T-882), chosen to show how sizing changes the picture.", "",
            "Peak exposure at once (cap 5, groups, base): " + "; ".join(
                f"{g}: " + ", ".join(f"{k} {v}" for k, v in c.items()) for g, c in grouped[5]["exposure_peak"].items()),
            ""]
    base_all = sims["router"][("base", "plan")]
    capped = port[("base", 5, "first")]["trades"]
    out += ["## Scenario reports (router, base model)", "",
            "Uncapped = every alert, 1 lot; capped = the 5-position portfolio's taken trades. Shown apart, never added.",
            ""]
    for key in ("regime", "instrument", "sector", "expiry", "time of day", "maturity"):
        out += [f"### By {key}: uncapped", "", *scenarios.table(base_all, days, key),
                f"### By {key}: capped at 5", "", *scenarios.table(capped, days, key)]
    out += ["### Experimental and approved apart", "",
            "APPROVED_LIVE = a My strategy the owner made live (config/my_strategies.yaml status live; none is proven: "
            "its grade says so); EXPERIMENTAL = everything else. Each maturity's own table:", ""]
    for mat in ("APPROVED_LIVE", "EXPERIMENTAL"):
        mine = [t for t in base_all if t.get("maturity") == mat]
        out += [f"{mat}:", "", *scenarios.table(mine, days, "family")]
    out += ["## Confidence (day-clustered bootstrap, 5000 resamples of whole sessions, seed 20261111)", "",
            scenarios.BOOT_HEAD]
    for name in ("router", "live single rule"):
        for m in execution.MODELS:
            out.append(scenarios.bootstrap_line(f"{name}, {m}, uncapped", sims[name][(m, "plan")], days))
    for m in ("base", "stress"):
        for cap in (3, 5):
            out.append(scenarios.bootstrap_line(f"router, {m}, cap {cap}", port[(m, cap, "first")]["trades"], days))
    out += ["", f"With {len(days)} sessions the interval is wide by construction; a day-level bootstrap cannot see "
            "regimes the 13 days did not contain.", "",
            "## Concentration (router, base, uncapped)", "", *scenarios.concentration_lines(base_all),
            "## Concentration (router, base, cap 5)", "", *scenarios.concentration_lines(capped),
            "## Limits", "",
            "- 13 days, one rising-then-mixed month; the router was chosen on these days: nothing here is independent "
            "evidence.",
            "- The bid is modelled from the measured half-spread, not read: no recorded bid/ask series of these "
            "contracts at these minutes.",
            "- Same-day judge: a My strategy that holds for sessions is closed the same day.",
            "- A limit at T1 is assumed to fill in full once traded through (no queue position, no partial fill).", ""]
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Execution models and portfolios on an existing matrix CSV "
                                                 "(SIMULATED; no Kite, no orders, no replay).")
    parser.add_argument("--csv", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--tuning", required=True)
    parser.add_argument("--md", required=True)
    parser.add_argument("--json", help="the figures as JSON as well")
    parser.add_argument("--risk-budget", type=float, default=10000.0)
    parser.add_argument("--register", action="store_true", help="record the run in the experiment registry")
    args = parser.parse_args(argv)
    md, results = build(args)
    Path(args.md).write_text(md, encoding="utf-8")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    if args.register:
        registry.seed(Path(args.csv).parent)
        days = sorted({r["session"] for r in read_table(Path(args.csv))})
        path = registry.register_experiment({
            "name": "execution-portfolio-2026-11-11",
            "hypothesis": "Execution costs (bid/ask, slippage, gaps, no touch fills) and position caps change the "
                          "router's 1-lot result materially",
            "baseline": "router-parity-2026-11-10 (exit at stop / T1 touch / plan close, no spread)",
            "candidate": "the same router alerts under the optimistic, base and stress execution models, exit variants "
                         "and 3/5/8-position portfolios",
            "changes": ["fills at bid/ask from the friction table", "slippage ticks", "stop gaps", "limit fill on "
                        "trade-through only", "time-exit variants", "chronological portfolio", "one drawdown definition"],
            "dataset": {"days": days, "csv": registry.file_ref(Path(args.csv)), "bars": str(args.data_dir)},
            "assumptions": [m.words for m in execution.MODELS.values()] + [f"risk budget scenario {args.risk_budget}"],
            "results": {"report": str(args.md), "router_base_plan": results["models"].get("router|base|plan"),
                        "router_stress_plan": results["models"].get("router|stress|plan"),
                        "drawdown": results["drawdown"]},
            "decision": "measure only: no rule or setting changed", "reason": "owner MVP items 020-027, 11 Nov 2026",
            "status": "OK", "tuned_on": registry.THIRTEEN, "judged_on": days})
        print("registered", path)
    print(f"wrote {args.md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
