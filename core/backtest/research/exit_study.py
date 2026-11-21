"""T-4333 exit study (owner 21 Nov 2026): do other EXITS on the same ENTRIES give an edge? RESEARCH / SIMULATED, NOT CERTIFIED.

    python -m backtest.research.exit_study run --root <data root> --out <result.json> [--sample 6000] [--seed 20261121]
    python -m backtest.research.exit_study register --evaluated-at YYYY-MM-DD

Pre-registered in ``backtest/studies/t4333_exit_study_preregistration.json`` (written before any result was read). The entries are the
stored MODELLED option trades of five cells (the 44 EMA pullback CE and PE, the NIFTY opening-range trial, the BANKNIFTY Supertrend trial, the
NIFTY gap-down trial), frozen; only the exit varies (``backtest.research.exit_rules.GRID``, one counted try per variant per cell; the three My strategy rows paper-only since 19 Nov are frozen
signals of the live pass on the underlying, one futures round trip). Net R after
the backtest's own dated charges and measured slippage (``exit_paths.walked_cost_fn``).

Walk-forward, never the pinned holdout: the SELECTION window is every session up to 31 Dec 2021, the CONFIRMATION window 1 Jan 2022 to
24 Apr 2024 (the repo's own out-of-sample cut, ``index_study_common`` OOS_FROM); sessions from 25 Apr 2024 are never read. The variant
picked on the selection window (best mean net R) is read once on the confirmation window: that is THE test per cell. Every variant's
confirmation figures are shown beside it, with a session-clustered one-sided p of "mean net R above zero" and of "better than the plan exit"
(paired), corrected over every try counted (Holm 0.05 and Benjamini-Hochberg 0.10 across all variants and cells; Bonferroni over the cells
for the pick). A variant is called POSITIVE only when it is above zero in BOTH windows, the pick passes its test, and the correction holds;
a variant positive in both windows but not passing the correction is PROMISING; nothing is relabelled.

Limits said with the result: the premium path is the backtest's modelled Black-Scholes path (an upper bound: recorded option prices lose about
Rs 180 a trade more); the 44 EMA cell is a seeded sample of its trades; the trial cells were themselves picked from a development search, so
their entries are selection-biased (the exit comparison is paired on the same entries, so the bias cancels in the difference, not in the level);
indicators warm up on up to 150 earlier 5-minute bars.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from backtest.quant.resample import cluster_means
from backtest.research import exit_capture as xc, exit_rules as xr

TICKET = "T-4333"
MODULE = "backtest.research.exit_study"
SELECTION_END = "2021-12-31"
CONFIRM_FROM, CONFIRM_TO = "2022-01-01", "2024-04-24"
REPS = 2000
SEED = 20261121
PREREG = Path(__file__).resolve().parents[1] / "studies" / "t4333_exit_study_preregistration.json"
CELLS = {   # name -> (family, sides)
    "44EMA_CE": ("INTRADAY_44EMA_PULLBACK", ("CE",)), "44EMA_PE": ("INTRADAY_44EMA_PULLBACK", ("PE",)),
    "NIFTY_ORB60": ("TRIAL_NIFTY_ORB60", ("CE", "PE")), "BANKNIFTY_ST30": ("TRIAL_BANKNIFTY_ST30", ("CE", "PE")),
    "NIFTY_GAPDOWN_GO": ("TRIAL_NIFTY_GAPDOWN_GO", ("PE",)),
}
SAMPLED = ("44EMA_CE", "44EMA_PE")
MY_CELLS = {"MY_DEMA_10_20_15_BREAKDOWN": "dema-10-20-15-breakdown", "MY_EMA_9_20_30_BREAKOUT": "ema-9-20-30-breakout",
            "MY_EMA_9_20_45_BREAKOUT": "ema-9-20-45-breakout"}   # the live My strategy rows paper-only since 19 Nov: frozen signals on the underlying
MY_SYMBOLS = 40   # stocks drawn (seeded) beside NIFTY 50 and NIFTY BANK, whole symbols, for the My strategy cells
STORED = "stored"   # the trial's own stored exit (its own rule), shown as a reference row only, never a try


def read_rows(root: Path, sample: int, seed: int) -> dict[str, list[dict]]:
    path = Path(root) / "backtest" / "trades.jsonl"
    opener = (lambda p: open(p, "rt", encoding="utf-8")) if path.is_file() else (lambda p: gzip.open(str(p) + ".gz", "rt", encoding="utf-8"))
    cells: dict[str, list[dict]] = defaultdict(list)
    wanted = {fam: name for name, (fam, _) in CELLS.items() if name not in SAMPLED}
    with opener(path) as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("layer") != "MODELLED" or r.get("interval") != "5minute" or not (r["session"] <= CONFIRM_TO) or r.get("net_rupees") is None:
                continue
            fam = r.get("family")
            if fam == "INTRADAY_44EMA_PULLBACK":
                cells[f"44EMA_{r['side']}"].append(r)
            elif fam in wanted and r["side"] in CELLS[wanted[fam]][1]:
                cells[wanted[fam]].append(r)
    rng = random.Random(seed)
    for name in SAMPLED:   # a seeded sample over whole symbols' trades, so one symbol's paths are read once
        rows = cells[name]
        symbols = sorted({r["symbol"] for r in rows})
        rng.shuffle(symbols)
        keep, total = [], 0
        for s in symbols:
            mine = [r for r in rows if r["symbol"] == s]
            if total >= sample:
                break
            keep += mine
            total += len(mine)
        cells[name] = keep[:sample] if len(keep) > sample else keep
    return dict(cells)


def window_of(session: str) -> str | None:
    if session <= SELECTION_END:
        return "selection"
    return "confirmation" if CONFIRM_FROM <= session <= CONFIRM_TO else None


def one_sided_p(values: np.ndarray, sessions: list[str], reps: int, seed: int) -> float | None:
    """P(mean <= 0 under the null) from session-clustered resamples, centred at the observed mean (the repo's one bootstrap)."""
    if len(values) < 30 or len(set(sessions)) < 5:
        return None
    means, _ = cluster_means(values.tolist(), sessions, reps=reps, seed=seed)
    mu = float(values.mean())
    return float((1 + int(((means - mu) >= mu).sum())) / (1 + reps))


def figures(r: np.ndarray) -> dict:
    if len(r) == 0:
        return {"n": 0}
    gain, loss = float(r[r > 0].sum()), float(-r[r < 0].sum())
    cum = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]
    return {"n": int(len(r)), "mean_r": float(r.mean()), "win_pct": float(100 * (r > 0).mean()), "gain_loss_ratio": (gain / loss) if loss > 0 else None,
            "max_drawdown_r": float((peak - cum).max()), "worst_r": float(r.min()), "best_r": float(r.max())}


def holm(p: dict, alpha: float = 0.05) -> set:
    ordered = sorted(((k, 1.0 if v is None else v) for k, v in p.items()), key=lambda kv: kv[1])
    m, out = len(ordered), set()
    for i, (k, v) in enumerate(ordered):
        if v <= alpha / (m - i):
            out.add(k)
        else:
            break
    return out


def analyse_cell(name: str, trades: list[xr.Trade], cost, seed: int, reps: int = REPS) -> dict:
    """Every variant on every trade of one cell, split into the two windows: figures, paired difference to the plan, p-values."""
    sessions = [t.session for t in trades]
    win = np.array([window_of(s) or "" for s in sessions])
    matrix: dict[str, np.ndarray] = {}
    for rule in xr.GRID:
        vals = [xr.net_r(t, rule, cost) for t in trades]
        matrix[xr.rule_name(rule)] = np.array([np.nan if v is None else v for v in vals])
    stored = np.array([np.nan if t.stored_net_r is None else t.stored_net_r for t in trades])
    base = matrix[xr.rule_name(xr.BASE)]
    out_rows = []
    for rname, r in matrix.items():
        row = {"variant": rname, "rule": next(x for x in xr.GRID if xr.rule_name(x) == rname)}
        for w in ("selection", "confirmation"):
            m = (win == w) & ~np.isnan(r)
            row[w] = figures(r[m])
            ss = [s for s, k in zip(sessions, m) if k]
            row[w]["p_above_zero"] = one_sided_p(r[m], ss, reps, seed) if w == "confirmation" else None
            if w == "confirmation" and rname != xr.rule_name(xr.BASE):
                both = m & ~np.isnan(base)
                diff = r[both] - base[both]
                row[w]["delta_vs_plan_mean_r"] = float(diff.mean()) if len(diff) else None
                row[w]["p_better_than_plan"] = one_sided_p(diff, [s for s, k in zip(sessions, both) if k], reps, seed + 1) if len(diff) else None
        out_rows.append(row)
    ref = None
    m = (win == "confirmation") & ~np.isnan(stored)
    if m.any():
        ref = {"selection": figures(stored[(win == "selection") & ~np.isnan(stored)]), "confirmation": figures(stored[m])}
    return {"cell": name, "trades": len(trades), "selection_n": int((win == "selection").sum()), "confirmation_n": int((win == "confirmation").sum()),
            "rows": out_rows, "stored_exit_reference": ref}


def pick_and_correct(cells: list[dict]) -> dict:
    """The walk-forward pick of each cell, the family-wide correction over every counted try, and the verdict of every variant."""
    p_pos, p_better = {}, {}
    for c in cells:
        for row in c["rows"]:
            key = f"{c['cell']}|{row['variant']}"
            p_pos[key] = row["confirmation"].get("p_above_zero")
            if "p_better_than_plan" in row["confirmation"]:
                p_better[key] = row["confirmation"]["p_better_than_plan"]
    from backtest.core.certify import benjamini_hochberg
    holm_pos, bh_pos = holm(p_pos), benjamini_hochberg(p_pos, 0.10)
    holm_better, bh_better = holm(p_better), benjamini_hochberg(p_better, 0.10)
    picks = []
    for c in cells:
        cand = [r for r in c["rows"] if r["selection"].get("n", 0) >= 30 and r["confirmation"].get("n", 0) >= 30]
        best = max(cand, key=lambda r: r["selection"]["mean_r"]) if cand else None
        plan = next(r for r in c["rows"] if r["variant"] == xr.rule_name(xr.BASE))
        picks.append({"cell": c["cell"], "pick": best["variant"] if best else None,
                      "selection_mean_r": best["selection"]["mean_r"] if best else None,
                      "confirmation_mean_r": best["confirmation"]["mean_r"] if best else None,
                      "confirmation_p_above_zero": best["confirmation"]["p_above_zero"] if best else None,
                      "confirmation_p_better_than_plan": best["confirmation"].get("p_better_than_plan") if best else None,
                      "plan_confirmation_mean_r": plan["confirmation"].get("mean_r"), "plan_selection_mean_r": plan["selection"].get("mean_r")})
    m = len(cells)
    for p in picks:   # Bonferroni over the cells for the one pre-registered pick of each
        for k in ("confirmation_p_above_zero", "confirmation_p_better_than_plan"):
            p[k + "_bonferroni"] = None if p[k] is None else min(1.0, p[k] * m)
        p["pick_passes"] = bool(p["selection_mean_r"] is not None and p["selection_mean_r"] > 0 and (p["confirmation_mean_r"] or 0) > 0
                                and (p["confirmation_p_above_zero_bonferroni"] or 1.0) <= 0.05)
    for c in cells:
        for row in c["rows"]:
            key = f"{c['cell']}|{row['variant']}"
            both = (row["selection"].get("mean_r") or 0) > 0 and (row["confirmation"].get("mean_r") or 0) > 0
            row["positive_both_windows"] = bool(both)
            row["passes_correction_above_zero"] = key in holm_pos or key in bh_pos
            row["passes_correction_better_than_plan"] = key in holm_better or key in bh_better
    tries = len(p_pos)
    return {"picks": picks, "tries": tries, "alpha": {"holm": 0.05, "bh_q": 0.10}, "above_zero": {"holm": sorted(holm_pos), "bh": sorted(bh_pos)},
            "better_than_plan": {"holm": sorted(holm_better), "bh": sorted(bh_better)},
            "counts": {"variants_positive_both_windows": sum(1 for c in cells for r in c["rows"] if r["positive_both_windows"]),
                       "variants_passing_correction_above_zero": len(bh_pos | holm_pos), "variants_passing_correction_better_than_plan": len(bh_better | holm_better),
                       "picks_passing": sum(1 for p in picks if p["pick_passes"])}}


def clean(o):
    """NaN and inf to None, numpy scalars to Python (strict JSON)."""
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        o = o.item()
    return None if isinstance(o, float) and not math.isfinite(o) else o


def my_cell_trades(name: str, key: str, data, costs: dict, sample: int, seed: int, log=print, n_stocks: int = MY_SYMBOLS) -> tuple[list[xr.Trade], dict]:
    """The frozen signals of one live My strategy row over a seeded draw of whole symbols (development sessions only: ``development_input``
    refuses any bar at or past the holdout start) as Trades on the underlying; one futures round trip as the cost."""
    from backtest import research_rules as rr
    from backtest.tools import my_strategy_rules as msr
    from backtest.tools.tomorrow_watchlist_stretch_study import fee_pct
    from option_charges import load_costs
    costs = load_costs()   # the library's own fee schedule (cost_pct reads the same)
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == name)
    settings, strategy = msr.strategy_of(key)
    symbols = sorted(s for u in row["universe"] for s in data.symbols(u) if msr.wants_symbol(row, s))
    indexes = [s for s in symbols if s in ("NIFTY 50", "NIFTY BANK")]
    stocks = [s for s in symbols if s not in indexes]
    random.Random(seed).shuffle(stocks)
    chosen = indexes + stocks[:n_stocks]
    trades: list[xr.Trade] = []
    memo: dict = {}
    for symbol in chosen:
        inp = rr.development_input(row, data, symbol)
        if inp is None:
            continue
        for t in xc.futures_trades(inp, settings, strategy, 0.0, symbol, name):
            day = date.fromisoformat(t.session)
            if day not in memo:
                memo[day] = fee_pct(costs, day)
            t.meta["cost_points"] = memo[day] / 100.0 * abs(t.entry)
            t.stored_net_r = None if t.stored_net_r is None else t.stored_net_r - t.meta["cost_points"] / (t.entry - t.stop)   # stored had a zero cost
            trades.append(t)
        log(f"{name}: {symbol} -> {len(trades)} signals so far")
    rng = random.Random(seed + 1)
    if len(trades) > sample:
        trades = rng.sample(trades, sample)
    return trades, {"rows": len(trades), "built": len(trades), "symbols": len(chosen), "skipped": {}}


def save_cell(cells_dir: Path | None, cell: dict, capture: dict, check: dict) -> None:
    """One analysed cell kept on its own the moment it is done (a long run never loses a finished cell)."""
    if cells_dir is None:
        return
    Path(cells_dir).mkdir(parents=True, exist_ok=True)
    (Path(cells_dir) / f"{cell['cell']}.json").write_text(json.dumps(clean({"cell": cell, "capture": capture, "baseline_check": check}), allow_nan=False),
                                                         encoding="utf-8")


def combine(cells_dir: Path, seed: int = SEED) -> dict:
    """The study's verdict over every saved cell: the walk-forward picks, the correction over every counted try (all cells together)."""
    saved = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(cells_dir).glob("*.json"))]
    cells = [x["cell"] for x in saved]
    verdict = pick_and_correct(cells)
    return {"label": xr.LABEL + " · modelled premium paths (an upper bound) · sessions from 2024-04-25 never read", "ticket": TICKET,
            "windows": {"selection_to": SELECTION_END, "confirmation": [CONFIRM_FROM, CONFIRM_TO]}, "seed": seed, "reps": REPS, "variants": len(xr.GRID),
            "cells": cells, "capture": {x["cell"]["cell"]: x["capture"] for x in saved}, "baseline_check": {x["cell"]["cell"]: x["baseline_check"] for x in saved},
            **verdict}


def run(root: Path, sample: int = 6000, seed: int = SEED, only: list[str] | None = None, log=print, cells_dir: Path | None = None,
        my_symbols: int = MY_SYMBOLS) -> dict:
    from backtest.core import engine, load_config
    from backtest.core.data import Cache
    from backtest.research import exit_paths
    config = load_config()
    cache = Cache(Path(root), config)
    ctx = engine.Context(config, cache)
    cost = exit_paths.walked_cost_fn(ctx.costs)
    rows = read_rows(root, sample, seed)
    cells, checks, captured = [], {}, {}
    for name in CELLS:
        if only is not None and name not in only:
            continue
        log(f"{name}: {len(rows.get(name, []))} stored entries")
        trades, info = xc.capture(rows.get(name, []), cache, ctx)
        captured[name] = info
        checks[name] = xc.baseline_check(trades, cost)
        log(f"{name}: captured {info['built']} paths, baseline check {checks[name]}")
        cells.append(analyse_cell(name, trades, cost, seed))
        save_cell(cells_dir, cells[-1], captured[name], checks[name])
    mine = [n for n in MY_CELLS if only is None or n in only]
    if mine:
        from backtest import research_rules as rr
        data = rr.Data.load(Path(root))
        for name in mine:
            trades, info = my_cell_trades(name, MY_CELLS[name], data, None, sample, seed, log, my_symbols)
            captured[name] = info
            cellcost = xc.futures_cost
            checks[name] = xc.baseline_check(trades, cellcost)
            log(f"{name}: {info['built']} signals on {info['symbols']} symbols, baseline check {checks[name]}")
            cells.append(analyse_cell(name, trades, cellcost, seed))
            save_cell(cells_dir, cells[-1], captured[name], checks[name])
    if cells_dir is not None and only is not None:
        return {"cells_saved": [c["cell"] for c in cells], "dir": str(cells_dir)}   # a partial run: ``combine`` reads every saved cell
    verdict = pick_and_correct(cells)
    return {"label": xr.LABEL + " · modelled premium paths (an upper bound) · sessions from 2024-04-25 never read", "ticket": TICKET,
            "windows": {"selection_to": SELECTION_END, "confirmation": [CONFIRM_FROM, CONFIRM_TO]}, "seed": seed, "reps": REPS,
            "variants": len(xr.GRID), "cells": cells, "capture": captured, "baseline_check": checks, **verdict}


def register(evaluated_at: str, path: Path | None = None) -> int:
    from backtest import trial_ledger
    import hashlib
    version = hashlib.sha256(PREREG.read_bytes()).hexdigest()[:12]
    rows = trial_ledger.study_rows_for(TICKET, MODULE, [f"EXIT|{c}" for c in (*CELLS, *MY_CELLS)], evaluated_at, version, "EXIT_STUDY", [xr.rule_name(r) for r in xr.GRID])
    return trial_ledger.register(rows, path or trial_ledger.STUDY_REGISTER)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - process entry
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--sample", type=int, default=6000)
    r.add_argument("--seed", type=int, default=SEED)
    r.add_argument("--only", nargs="*")
    r.add_argument("--cells-dir", type=Path, help="keep each finished cell here; with --only the run stops after its cells (combine reads them all)")
    r.add_argument("--my-symbols", type=int, default=MY_SYMBOLS, help="stocks drawn beside the two indexes for each My strategy cell")
    c = sub.add_parser("combine")
    c.add_argument("--cells-dir", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    g = sub.add_parser("register")
    g.add_argument("--evaluated-at", required=True)
    g.add_argument("--path", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "register":
        print(f"registered {register(a.evaluated_at, a.path)} tries")
        return 0
    if a.cmd == "combine":
        body = clean(combine(a.cells_dir))
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(body, indent=1, allow_nan=False), encoding="utf-8")
        print(json.dumps({k: body[k] for k in ("counts", "picks", "tries")}, indent=1))
        return 0
    body = run(a.root, a.sample, a.seed, a.only, cells_dir=a.cells_dir, my_symbols=a.my_symbols)
    if "cells_saved" in body:   # a partial run: the cells are on disk, ``combine`` gives the verdict
        print(json.dumps(body))
        return 0
    a.out.parent.mkdir(parents=True, exist_ok=True)
    body = clean(body)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(body, indent=1, allow_nan=False), encoding="utf-8")
    print(json.dumps({k: body[k] for k in ("counts", "picks", "tries")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
