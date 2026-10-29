"""30 Oct 2026 strategy research (pre-registered in docs/reviews/2026-10-30-strategy-research.md): REPLAY ONLY.

Scores the pre-registered hypotheses H1-H5 (+ the development-chosen combination C1) against the rule in force on
the nightly backtest's labelled trades, development and holdout separately (the gate's split), with the gate's own
cell statistics (``regime_report.cell`` = ``stats.cell_metrics`` + net R session-clustered interval). H3 (exit
rules) re-simulates MODELLED|5minute trades on the cached underlying 5-minute bars with the engine's own premium
model. Reads the cache only; writes one JSON + one Markdown file to ``--out``; changes no rule, value or database.

    python -m replay_lab.tools.strategy_research_study --trades /path/trades.jsonl --out /tmp/research [--no-h3]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import median

from replay_lab.backtest import data_root, load_config
from replay_lab.backtest.regime_report import cell, intraday_regime, read_jsonl, scored
from replay_lab.backtest.stats import layer_key
from replay_lab.splits import embargoed_split, horizon_embargo, load_validation, calibration_sessions, \
    embargo_sessions, widen_embargo

FAMILIES = (("STAGED_BREAKOUT", "CE"), ("STAGED_BREAKDOWN", "PE"), ("INTRADAY_BREAKOUT", "CE"),
            ("INTRADAY_BREAKDOWN", "PE"))
LAYERS = ("MODELLED|5minute", "MODELLED|minute")
DECIDING = "MODELLED|5minute"
COST_CAP_PCT = 10.0
# Session-relative anchors (market_schedule owns the session; CM_CAS opens 09:15 IST in every era so far):
AFTER_15M, AFTER_30M = "CM_CAS.open+15m", "CM_CAS.open+30m"          # 09:30 / 09:45 IST
CUT_1400 = "CM_CAS.open+285m"                                         # 14:00 IST, the late_cutoff anchor
TIME_STOP = "CM_CAS.open+360m"                                        # 15:15 IST (pre-registered time stop)
IST_OFFSET = "+05:30"


def at(row: dict) -> datetime:
    return datetime.fromisoformat(str(row["entry_at"]))


def clock(row: dict) -> time:
    return at(row).time()


def anchor(row: dict, value: str) -> time:
    import market_schedule
    return market_schedule.resolve_time(value, date.fromisoformat(row["session"]))


# ── H4: the live cost-share formula ──────────────────────────────────────────────────────────────────────────────

def cost_share_pct(row: dict, costs: dict) -> float | None:
    from orchestrator.ideas import loss_filters
    qty = int(row.get("lot_size") or 0)
    reward = (float(row["t1"]) - float(row["entry"])) * qty
    if qty <= 0 or reward <= 0:
        return None
    cost = loss_filters.round_trip_cost(float(row["entry"]), float(row["t1"]), qty, costs, None, row.get("contract"))
    return None if cost is None else 100.0 * cost / reward


# ── H3: exit re-simulation on the engine's premium model ─────────────────────────────────────────────────────────

def _leg_cost(entry: float, exit_price: float, lot: int, costs: dict, entry_at: datetime, symbol: str) -> dict:
    import option_charges
    from market_contracts.session_date import ist_today
    from replay_lab.outcomes import costs_for
    dated, _ = option_charges.schedule_for(costs, ist_today(entry_at))
    return costs_for(entry, exit_price, lot, 1, dated, None, None, symbol)


def _runner(entry: float, t2: float, bars: list, after: datetime, until: datetime | None) -> float | None:
    """The second half after T1: stop at the entry price, target T2, else the last close in the window.
    Starts on the bar after the T1 bar (no intrabar order is known); stop first on an ambiguous bar."""
    window = [b for b in bars if b.ts > after and (until is None or b.ts < until)]
    if not window:
        return None
    for b in window:
        if b.low <= entry:
            return min(entry, b.open)
        if b.high >= t2:
            return max(t2, b.open) if b.open >= t2 else t2
    return window[-1].close


def resimulate(rows: list[dict], root: Path, config: dict, costs: dict) -> dict[int, dict]:
    """{id(row): {"B": net, "H3a": net|None, "H3b": net, "H3c": net|None, + slippage per variant}} per MODELLED|5minute row."""
    from orchestrator.ideas.options import Contract
    from replay_lab.backtest.data import Cache, by_session, intraday_bars, nse_symbol
    from replay_lab.backtest.engine import expiry_week_cut, premium_bars
    from replay_lab.outcomes import label_option_trade
    cache = Cache(root, config)
    model = (config.get("engine") or {}).get("modelled") or {}
    import market_rates
    rate = float(model.get("risk_free_rate", market_rates.risk_free_rate()))
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_symbol[r["symbol"]].append(r)
    out: dict[int, dict] = {}
    for k, (symbol, items) in enumerate(sorted(by_symbol.items())):
        if k % 25 == 0:
            print(f"H3 re-simulation {k}/{len(by_symbol)} underlyings", file=sys.stderr, flush=True)
        raw, _ = intraday_bars(cache, "5minute", nse_symbol(symbol, config))
        sessions_bars = by_session(raw)
        for r in items:
            session = date.fromisoformat(r["session"])
            end = date.fromisoformat(r["horizon_end"]) if r.get("horizon_end") else session
            window = [b for s in sorted(sessions_bars) if session <= s <= end for b in sessions_bars[s]]
            if not window:
                continue
            c = Contract(r["contract"], 0, symbol, date.fromisoformat(r["expiry"]), float(r["strike"]), r["side"],
                         int(r["lot_size"]))
            bars = premium_bars(window, c, float(r["iv"]), rate, 5)
            if r["family"].startswith("INTRADAY"):
                bars, _ = expiry_week_cut(bars, c, session, 5)
            entry, stop, t1, lot, entry_at = float(r["entry"]), float(r["stop"]), float(r["t1"]), int(r["lot_size"]), at(r)
            rules = {"ambiguous_bar_rule": "stop_first", "bar_interval_minutes": 5, "symbol": r["contract"]}
            base = label_option_trade(entry, stop, [t1], lot, bars, entry_at, costs, rules)
            cut = datetime.combine(session, anchor(r, TIME_STOP), entry_at.tzinfo) - timedelta(minutes=5) + timedelta(seconds=1)
            timed = label_option_trade(entry, stop, [t1], lot, bars, entry_at, costs, {**rules, "until": cut})
            rec = {"B": base.get("net_rupees"), "B_slip": (base.get("costs") or {}).get("slippage")}
            if timed.get("net_rupees") is not None and entry_at < cut:
                rec["H3a"], rec["H3a_slip"] = timed["net_rupees"], timed["costs"]["slippage"]
            t2 = entry + 2 * (t1 - entry)
            for name, label, until in (("H3b", base, None), ("H3c", timed, cut)):
                if label.get("net_rupees") is None or (until is not None and entry_at >= until):
                    continue
                if label["outcome"] != "T1_BEFORE_STOP":
                    rec[name], rec[name + "_slip"] = label["net_rupees"], label["costs"]["slippage"]
                    continue
                touched = datetime.fromisoformat(label["first_touch_at"])
                exit2 = _runner(entry, t2, bars, touched, until)
                if exit2 is None:   # no bar after the T1 bar: the runner exits at T1 too
                    exit2 = t1
                leg2 = _leg_cost(entry, exit2, lot, costs, entry_at, r["contract"])
                if leg2.get("total") is None:
                    continue
                net2 = (exit2 - entry) * lot - leg2["total"]
                rec[name] = round((label["net_rupees"] + net2) / 2, 2)
                rec[name + "_slip"] = round((label["costs"]["slippage"] + leg2["slippage"]) / 2, 2)
            out[id(r)] = rec
        del raw, sessions_bars
    return out


# ── split and scoring ────────────────────────────────────────────────────────────────────────────────────────────

def split_sets(trades: list[dict]) -> dict[str, tuple[set, set]]:
    validation = load_validation()
    base = embargoed_split(sorted({t["session"] for t in trades}), float(validation["split"]["holdout_fraction"]),
                           calibration_sessions(validation), embargo_sessions(validation))
    out = {}
    for layer in LAYERS:
        rows = [t for t in trades if layer_key(t) == layer]
        s = widen_embargo(base, horizon_embargo(rows, validation))
        out[layer] = (set(s["development"]), set(s["holdout"]))
    out["_meta"] = base
    # S2 (amendment A1): the most recent holdout_fraction of sessions, a 2-session gap, calibration sessions dropped
    import math
    seen = set(calibration_sessions(validation))
    ordered = [s for s in sorted({t["session"] for t in trades}) if s not in seen]
    k = math.ceil(len(ordered) * float(validation["split"]["holdout_fraction"]) - 1e-9)
    gap = horizon_embargo(trades, validation)
    out["S2"] = (set(ordered[: len(ordered) - k - gap]), set(ordered[len(ordered) - k:]))
    return out


def score(rows: list[dict], gate_cache: dict, minimum: dict, key: str) -> dict:
    if not rows:
        return {"n": 0}
    return cell(rows, gate_cache, minimum, key)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m replay_lab.tools.strategy_research_study")
    p.add_argument("--trades", type=Path, required=True)
    p.add_argument("--root", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--no-h3", action="store_true")
    p.add_argument("--no-h5", action="store_true")
    p.add_argument("--limit-symbols", type=int, help="smoke run: only the first N underlyings")
    args = p.parse_args(argv)

    from replay_lab.backtest import gate_store
    from replay_lab.outcomes import load_costs
    config = load_config()
    root = args.root or data_root(config)
    gate = (gate_store._blocks_source(gate_store.CONFIG_DIR)[0] or {}).get("backtest_gate") or {}
    minimum = {"min_trades": int(gate["min_trades"]), "min_sessions": int(gate["min_sessions"])}
    gate_cache = config.get("gate_cache") or {}
    costs = load_costs()
    wanted = set(FAMILIES)
    trades = [r for r in scored(read_jsonl(args.trades))
              if (r["family"], r["side"]) in wanted and layer_key(r) in LAYERS]
    if args.limit_symbols:
        keep = sorted({r["symbol"] for r in trades})[: args.limit_symbols]
        trades = [r for r in trades if r["symbol"] in keep]
    print(f"{len(trades)} scored trades", file=sys.stderr, flush=True)
    splits = split_sets(trades)

    share = {id(r): cost_share_pct(r, costs) for r in trades}
    intraday = {}
    if not args.no_h5:
        from replay_lab.backtest.data import Cache
        regime_of = intraday_regime(trades, Cache(Path(root), config).bars("5minute", "NIFTY 50"))
        intraday = {id(r): regime_of(r) for r in trades}
    sims = {} if args.no_h3 else resimulate([r for r in trades if layer_key(r) == DECIDING], Path(root), config, costs)

    agree = {"CE": "TREND_UP", "PE": "TREND_DOWN"}
    filters = {
        "B": lambda r: True,
        "H1": lambda r: r.get("regime") != "RANGE",
        "H2a": lambda r: clock(r) >= anchor(r, AFTER_15M),
        "H2b": lambda r: clock(r) >= anchor(r, AFTER_30M),
        "H2c": lambda r: clock(r) < anchor(r, CUT_1400),
        "H2d": lambda r: anchor(r, AFTER_30M) <= clock(r) < anchor(r, CUT_1400),
        "H4": lambda r: share[id(r)] is not None and share[id(r)] <= COST_CAP_PCT,
    }
    if intraday:
        filters["H5"] = lambda r: intraday.get(id(r)) == agree[r["side"]]

    def exit_rows(rows: list[dict], name: str) -> list[dict]:
        out = []
        for r in rows:
            s = sims.get(id(r)) or {}
            if s.get(name) is None:
                continue
            out.append({**r, "net_rupees": s[name], "slippage_rupees": s.get(name + "_slip"),
                        "outcome": r["outcome"]})
        return out

    results: dict = {"split": {k: splits["_meta"][k] for k in ("embargo_sessions",)},
                     "dev_sessions": {}, "holdout_sessions": {}, "cells": [], "reproduction": {}, "c1": {}}
    for layer in LAYERS + ("S2",):
        dev, hold = splits[layer]
        results["dev_sessions"][layer] = [min(dev), max(dev), len(dev)] if dev else None
        results["holdout_sessions"][layer] = [min(hold), max(hold), len(hold)] if hold else None

    def run(family: str, side: str, layer: str, name: str, rows: list[dict]) -> dict:
        dev, hold = splits[layer]
        rec = {"family": family, "side": side, "layer": layer, "hypothesis": name}
        dev2, hold2 = splits["S2"]
        for part, sess in (("dev", dev2), ("hold", hold2), ("gate_dev", dev), ("gate_hold", hold)):
            rec[part] = score([r for r in rows if r["session"] in sess], gate_cache, minimum,
                              f"research|{family}|{side}|{layer}|{name}|{part}")
        results["cells"].append(rec)
        return rec

    for family, side in FAMILIES:
        for layer in LAYERS:
            rows = [r for r in trades if r["family"] == family and r["side"] == side and layer_key(r) == layer]
            if not rows:
                continue
            got = {name: run(family, side, layer, name, [r for r in rows if f(r)]) for name, f in filters.items()}
            if layer == DECIDING and sims:
                both = [r for r in rows if id(r) in sims and sims[id(r)].get("B") is not None]
                same = sum(abs(float(sims[id(r)]["B"]) - float(r["net_rupees"])) <= 1.0 for r in both)
                bad = [{k: r.get(k) for k in ("symbol", "session", "entry_at", "outcome", "net_rupees", "first_touch_at",
                                              "horizon_end", "horizon_sessions", "expiry")} | {"resim": sims[id(r)]["B"]}
                       for r in both if abs(float(sims[id(r)]["B"]) - float(r["net_rupees"])) > 1.0]
                results["reproduction"][f"{family}|{side}"] = {"rows": len(rows), "resimulated": len(both),
                                                               "match_within_Rs1": same, "examples": bad[:8],
                                                               "match_within_Rs10": sum(abs(float(sims[id(r)]["B"]) - float(r["net_rupees"])) <= 10.0 for r in both)}
                for name in ("H3a", "H3b", "H3c"):
                    got[name] = run(family, side, layer, name, exit_rows(rows, name))
            if layer != DECIDING:
                continue
            # C1: chosen on development only (pre-registration)
            base = got["B"]["dev"].get("net_r")
            chosen = []
            for group in (("H1",), ("H2a", "H2b", "H2c", "H2d"), ("H3a", "H3b", "H3c"), ("H4",), ("H5",)):
                cands = [(got[g]["dev"].get("net_r"), g) for g in group if g in got and got[g]["dev"].get("net_r") is not None]
                if not cands or base is None:
                    continue
                best, g = max(cands)
                if best - base >= 0.02:
                    chosen.append(g)
            results["c1"][f"{family}|{side}"] = chosen
            if not chosen:
                continue
            exit_name = next((g for g in chosen if g.startswith("H3")), None)
            pool = exit_rows(rows, exit_name) if exit_name else rows
            keep_ids = {id(r) for r in rows if all(filters[g](r) for g in chosen if g in filters)}
            if exit_name:
                ids = [id(r) for r in rows if id(r) in sims and sims[id(r)].get(exit_name) is not None]
                pool = [p for p, i in zip(pool, ids) if i in keep_ids]
            else:
                pool = [r for r in rows if id(r) in keep_ids]
            run(family, side, layer, "C1=" + "+".join(chosen), pool)

    # diagnostics: gross edge before costs, cost in R, reward:risk (rule in force, deciding layer, all sessions)
    diag = {}
    for family, side in FAMILIES:
        rows = [r for r in trades if r["family"] == family and r["side"] == side and layer_key(r) == DECIDING
                and r.get("risk_rupees") and float(r["risk_rupees"]) > 0]
        if not rows:
            continue
        n = len(rows)
        rr = sorted(float(r["reward_rupees"]) / float(r["risk_rupees"]) for r in rows)
        gross_r = sum(float(r["gross_rupees"]) / float(r["risk_rupees"]) for r in rows) / n
        cost_r = sum(float(r["cost_rupees"]) / float(r["risk_rupees"]) for r in rows) / n
        by_outcome = defaultdict(int)
        for r in rows:
            by_outcome[r["outcome"]] += 1
        overnight = sum(1 for r in rows if r.get("first_touch_at") and r["first_touch_at"][:10] != r["session"])
        shares = sorted(s for s in (share[id(r)] for r in rows) if s is not None)
        hours = defaultdict(list)
        for r in rows:
            hours[at(r).hour].append(float(r["net_rupees"]) / float(r["risk_rupees"]))
        diag[f"{family}|{side}"] = {
            "n": n, "median_reward_risk": median(rr), "gross_r": round(gross_r, 4), "cost_r": round(cost_r, 4),
            "net_r": round(gross_r - cost_r, 4), "outcomes": dict(by_outcome),
            "resolved_next_session_share": round(overnight / n, 4),
            "median_cost_share_pct": round(median(shares), 1) if shares else None,
            "net_r_by_entry_hour": {h: [len(v), round(sum(v) / len(v), 4)] for h, v in sorted(hours.items())}}
    results["diagnostics"] = diag
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "strategy_research.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    print(f"written {args.out / 'strategy_research.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
