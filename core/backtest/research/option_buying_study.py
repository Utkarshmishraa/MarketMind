"""The option buying study (owner 19 Nov 2026): what the stored backtests say about buying options, what fails and on what. RESEARCH ONLY.

    python -m backtest.research.option_buying_study stored   --data-root <replay data dir> --out <folder>
    python -m backtest.research.option_buying_study features --table <table.jsonl.gz> --out <folder>
    python -m backtest.research.option_buying_study exits    --paths <capture.jsonl.gz> --out <folder>

``stored``    Part B1/B2/B4: every family and variant (stored trades by family x layer x side, the paper ledger, the research rule library, the
              forward paper trials): n, mean net R after costs with an interval, win %, profit factor, max drawdown, deflated Sharpe (not deflated and
              against every trial of the research programme), development and holdout reads; gross R before costs, the cost per trade, break-even win
              rate; the trades that never got a chance; the R distribution and the share of the winning R from the best 5 % of trades.
``features``  Part A and B3/B5: out-of-sample R-squared of the pre-registered one-feature models on the pre-entry features with the multiple-testing
              columns (``oos_r2``), the conditional buckets and the pre-registered filters (``buyer_filters``).
``exits``     Part B3: the pre-registered exit grid on premium paths, train then holdout (``exit_paths``).

Everything is measured on N trades of the stored 18 Nov 2026 backtest build, UNCALIBRATED, and says what it cannot answer. Read only: it never writes into
the data it reads. No order, no gate, no size.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from backtest.research import buyer_filters, buyer_sources, buyer_stats, exit_paths, oos_r2, pre_entry_features as pf

HOLDOUT_FROM = "2024-08-29"
OPTION_FAMILIES = ("INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60", "TRIAL_BANKNIFTY_ST30", "TRIAL_NIFTY_GAPDOWN_GO")
STUDY_CELLS = {   # name -> (family, layer, sides): the cells large enough to be read at all
    "44EMA|MODELLED|CE": ("INTRADAY_44EMA_PULLBACK", "MODELLED", ("CE",)),
    "44EMA|MODELLED|PE": ("INTRADAY_44EMA_PULLBACK", "MODELLED", ("PE",)),
    "44EMA|MODELLED|ALL": ("INTRADAY_44EMA_PULLBACK", "MODELLED", ("CE", "PE")),
    "NIFTY_ORB60|MODELLED|ALL": ("TRIAL_NIFTY_ORB60", "MODELLED", ("CE", "PE")),
    "BANKNIFTY_ST30|MODELLED|ALL": ("TRIAL_BANKNIFTY_ST30", "MODELLED", ("CE", "PE")),
    "44EMA|REAL_OPTION|ALL": ("INTRADAY_44EMA_PULLBACK", "REAL_OPTION", ("CE", "PE")),
}
NUMERIC_BUCKETS = ("tod_min", "dte_days", "moneyness_pct", "iv", "vix_pct", "gap_pct", "sig_range_x", "sig_vol_x", "trend15", "dist_ema44",
                   "dist_range60", "premium", "entry_spread_pct", "prev_range_pct")
CATEGORICAL_BUCKETS = ("tod_bucket", "dow", "expiry_day", "regime", "alignment", "side")


class _Encoder(json.JSONEncoder):
    def default(self, o):  # numpy scalars and sets
        if isinstance(o, (np.floating, np.integer)):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, set):
            return sorted(o)
        return super().default(o)


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, cls=_Encoder, allow_nan=False), encoding="utf-8")


def _clean(o):
    """NaN and inf to None (strict JSON)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating,)):
        return _clean(float(o))
    return o


def program_trials(trials_file: Path, research_file: Path) -> int:
    """Every trial the research programme recorded: the gate's trial ledger and the research trial ledger (both counted, none dropped)."""
    n = 0
    for path in (trials_file, research_file):
        if path.exists():
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf-8") as fh:
                n += sum(1 for line in fh if line.strip())
    return n


# ── stored ────────────────────────────────────────────────────────────────────────────────────────────────────────

def hold_minutes(rows: list[dict]) -> dict | None:
    mins = []
    for r in rows:
        if r.get("entry_at") and r.get("exit_at"):
            try:
                mins.append((datetime.fromisoformat(r["exit_at"]) - datetime.fromisoformat(r["entry_at"])).total_seconds() / 60.0)
            except ValueError:
                continue
    if len(mins) < 20:
        return None
    q = np.quantile(mins, [0.1, 0.25, 0.5, 0.75, 0.9])
    return {"n": len(mins), "p10": round(q[0]), "p25": round(q[1]), "median": round(q[2]), "p75": round(q[3]), "p90": round(q[4])}


def excursion_summary(rows: list[dict]) -> dict | None:
    """The stored path figures of the stop/T1 label: MFE and MAE in R (how far the premium went for and against the plan before the label ended)."""
    mfe = [r["mfe_r"] for r in rows if r.get("mfe_r") is not None]
    mae = [r["mae_r"] for r in rows if r.get("mae_r") is not None]
    if len(mfe) < 20:
        return None
    return {"n": len(mfe), "mfe_r": buyer_stats.distribution(mfe), "mae_r": buyer_stats.distribution(mae),
            "share_mfe_at_least_1r": round(float(np.mean(np.array(mfe) >= 1.0)), 4), "share_mfe_at_least_2r": round(float(np.mean(np.array(mfe) >= 2.0)), 4),
            "share_mae_at_least_1r": round(float(np.mean(np.array(mae) >= 1.0)), 4)}


def cell_report(rows: list[dict], trials: int, holdout_from: str = HOLDOUT_FROM) -> dict:
    dev, hold = buyer_stats.split_at(rows, holdout_from)
    out = {"all": buyer_stats.summarise(rows, trials=trials), "development": buyer_stats.summarise(dev, trials=trials),
           "holdout": buyer_stats.summarise(hold, trials=trials), "breakeven": buyer_stats.breakeven(rows), "cost_split": buyer_stats.cost_split(rows),
           "tail": buyer_stats.tail_share([r["net_r"] for r in rows]) if rows else None,
           "distribution": buyer_stats.distribution([r["net_r"] for r in rows]) if rows else None,
           "session_dependence": buyer_stats.session_icc(rows), "hold_minutes": hold_minutes(rows), "stored_path_mfe_mae": excursion_summary(rows),
           "exit_reasons": dict(Counter(str(r.get("exit_reason")) for r in rows).most_common(8))}
    out["holdout_cost_split"] = buyer_stats.cost_split(hold) if hold else None
    return out


def never_a_chance(root: Path, stored_rows: list[dict]) -> dict:
    """Candidates the engine rejected, by reason, against the trades booked; plus the premium-level floor of T-4125 applied to the stored rows."""
    rej: Counter = Counter()
    path = root / "backtest" / "rejected_candidates.jsonl.gz"
    if path.exists():
        for r in buyer_stats.read_rows(path):
            if r.get("interval") in (None, "5minute") or r.get("layer") == "REAL_OPTION":
                rej[(r["family"], r["layer"], r["reason_code"])] += 1
    booked = Counter((r["family"], r["layer"]) for r in stored_rows)
    out = {"rejected_by_reason": {f"{f}|{l}|{c}": n for (f, l, c), n in sorted(rej.items())},
           "booked": {f"{f}|{l}": n for (f, l), n in sorted(booked.items())}, "basis": "rejected_candidates.jsonl of the stored 18 Nov build, one bar basis"}
    floor = {}
    modelled = [r for r in stored_rows if r["layer"] == "MODELLED" and r["family"] == "INTRADAY_44EMA_PULLBACK" and r.get("entry")]
    if modelled:
        low = [r for r in modelled if r["entry"] < 1.0]
        rest = [r for r in modelled if r["entry"] >= 1.0]
        floor = {"n_modelled_44ema": len(modelled), "n_entry_under_rs1": len(low), "share_under_rs1": round(len(low) / len(modelled), 4),
                 "mean_net_r_under_rs1": round(float(np.mean([r["net_r"] for r in low])), 4) if low else None,
                 "mean_net_r_rs1_and_over": round(float(np.mean([r["net_r"] for r in rest])), 4) if rest else None,
                 "note": "T-4125 (merged, not yet in the stored build) refuses an entry under 20 ticks (about Rs 1); those trades are counted here, not hidden"}
    out["premium_floor_t4125"] = floor
    return out


def paper_conditional(paper: list[dict]) -> dict:
    """Time of day, day of week, premium level, regime and exit type of the paper option buys (no development / holdout split: a few weeks)."""
    from datetime import datetime as _dt
    for r in paper:
        try:
            at = _dt.fromisoformat(r["entry_at"])
            minute = at.hour * 60 + at.minute
            after = minute - pf.open_minute(at.date())
            r["tod_min"], r["tod_bucket"], r["dow"] = float(after), pf.tod_bucket(after), str(at.weekday())
        except (TypeError, ValueError):
            r["tod_min"], r["tod_bucket"], r["dow"] = float("nan"), "NA", "NA"
        r["premium"] = r.get("entry") if r.get("entry") is not None else float("nan")
    return buyer_filters.conditional(paper, ["tod_min", "premium"], ["tod_bucket", "dow", "regime", "exit_type", "entry_fill_basis"], "9999")


def stored_report(root: Path, repo_core: Path, out: Path, paper_db: Path | None) -> dict:
    data = root / "backtest"
    raw = buyer_stats.read_rows(data / "trades.jsonl.gz")
    rows_one = buyer_stats.one_basis(raw)
    r_rows, dropped = buyer_stats.r_rows(rows_one)
    trials_total = program_trials(data / "trials.jsonl.gz", repo_core / "backtest" / "research_trials.jsonl")
    cells = buyer_stats.group(r_rows)
    report: dict = {"label": buyer_stats.LABEL, "rows_stored": len(raw), "rows_one_bar_basis": len(rows_one), "rows_without_positive_risk": dropped,
                    "program_trials_counted": trials_total, "holdout_from": HOLDOUT_FROM, "cells": {}}
    for name, rows in sorted(cells.items()):
        report["cells"][name] = cell_report(rows, trials_total)
    report["never_a_chance"] = never_a_chance(root, r_rows)
    stats = json.loads(gzip.open(data / "stats.json.gz", "rt", encoding="utf-8").read())
    report["stored_build"] = {"split": stats.get("split"), "slippage_source": stats.get("slippage_source"), "target_fill": stats.get("target_fill"),
                              "trial_premium_coverage": stats.get("trial_premium_coverage"), "evidence_basis": stats.get("evidence_basis")}
    gate = json.loads(gzip.open(data / "gate_report.json.gz", "rt", encoding="utf-8").read())
    report["gate_report"] = {"certification": gate.get("certification"), "thresholds": gate.get("thresholds"), "cells_in_run": (gate.get("cache_run") or {}).get("cells")}
    if paper_db is not None and paper_db.exists():
        paper = buyer_sources.paper_rows(paper_db)
        report["paper_ledger"] = {"label": "PAPER (simulated on the live tape and measured friction table); closed OPTION BUY rows; one rising market, a few weeks",
                                  "all": cell_report(paper, trials_total, "9999"), "by_family": {}, "by_entry_fill_basis": {}}
        for fam, rows in sorted(buyer_stats.group(paper, lambda r: r["family"]).items()):
            report["paper_ledger"]["by_family"][fam] = {"summary": buyer_stats.summarise(rows, trials=trials_total), "breakeven": buyer_stats.breakeven(rows),
                                                          "cost_split": buyer_stats.cost_split(rows), "tail": buyer_stats.tail_share([r["net_r"] for r in rows]) if rows else None}
        for key, rows in sorted(buyer_stats.group(paper, lambda r: str(r.get("entry_fill_basis"))).items()):
            report["paper_ledger"]["by_entry_fill_basis"][key] = buyer_stats.summarise(rows, trials=trials_total)
        report["paper_ledger"]["idea_outcomes"] = buyer_sources.idea_outcomes(paper_db)
        report["paper_ledger"]["conditional"] = paper_conditional(paper)
        report["paper_ledger"]["by_exit_type"] = {k: buyer_stats.summarise(v, trials=trials_total) for k, v in sorted(buyer_stats.group(paper, lambda r: str(r.get("exit_type"))).items())}
    rules_dir = data / "research_rules"
    if rules_dir.exists():
        payloads = {p.name[:-len(".json.gz")]: json.loads(gzip.open(p, "rt", encoding="utf-8").read()) for p in sorted((rules_dir / "dev").glob("*.json.gz"))}
        search = json.loads(gzip.open(rules_dir / "search_correction.json.gz", "rt", encoding="utf-8").read()) if (rules_dir / "search_correction.json.gz").exists() else {}
        report["research_library"] = {"label": "rules on the UNDERLYING or futures, net % per trade, development window only (the holdout is never read by the library); not option trades, not R",
                                      "search_correction": {k: search.get(k) for k in ("alpha", "best", "critical_t", "max_t", "max_naive_t", "p_spa_c", "tries")},
                                      "rows": buyer_sources.library_rows(payloads, search.get("per_try"))}
        report["research_library"]["summary"] = buyer_sources.library_summary(report["research_library"]["rows"])
    ledger = data.parent / "forward_trials" / "ledger.jsonl.gz"
    if ledger.exists():
        with gzip.open(ledger, "rt", encoding="utf-8") as fh:
            report["forward_trials"] = buyer_sources.forward_trials(fh)
    write_json(out / "stored-report.json", _clean(report))
    return report


# ── features ──────────────────────────────────────────────────────────────────────────────────────────────────────

def load_table(path: Path) -> list[dict]:
    rows = buyer_stats.read_rows(path)
    for r in rows:   # json has no NaN: a missing numeric feature was written as null
        for k, kind in pf.FEATURES.items():
            if kind == "num" and r.get(k) is None:
                r[k] = float("nan")
        if r.get("entry_spread_pct") is None or r.get("entry_spread_pct") != r.get("entry_spread_pct"):   # a table built before the feature existed
            if r.get("entry") and r.get("entry_at") and r.get("layer") != "EQUITY":
                r["entry_spread_pct"] = pf.entry_spread_pct(r.get("symbol"), float(r["entry"]), datetime.fromisoformat(r["entry_at"]))
        if r.get("tod_min") == r.get("tod_min"):   # the bucket always follows the current edges (a table built under older edges is re-bucketed)
            r["tod_bucket"] = pf.tod_bucket(r["tod_min"])
    return rows


def features_report(table: list[dict], out: Path, reps: int = oos_r2.REPS) -> dict:
    cells: dict = {}
    conditional_out: dict = {}
    filters_out: dict = {}
    for name, (family, layer, sides) in STUDY_CELLS.items():
        rows = [r for r in table if r["family"] == family and r["layer"] == layer and r["side"] in sides]
        if not rows:
            continue
        tbl = {"net_r": [r["net_r"] for r in rows], "session": [r["session"] for r in rows]}
        for f in pf.FEATURES:
            tbl[f] = [r.get(f, float("nan")) for r in rows]
        cells[name] = oos_r2.study(tbl, pf.FEATURES, reps=reps)
        if len(rows) >= buyer_filters.MIN_KEPT:
            conditional_out[name] = buyer_filters.conditional(rows, NUMERIC_BUCKETS, CATEGORICAL_BUCKETS, HOLDOUT_FROM)
            filters_out[name] = buyer_filters.evaluate(rows, HOLDOUT_FROM)
    correction = oos_r2.correct(cells)
    report = {"label": oos_r2.LABEL, "tests": correction, "cells": cells}
    write_json(out / "r2-report.json", _clean(report))
    write_json(out / "conditional-report.json", _clean(conditional_out))
    write_json(out / "filters-report.json", _clean(filters_out))
    return report


# ── exits ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def exits_report(capture: Path, out: Path, costs: dict, rate: float, reps: int = 300) -> dict:
    paths = []
    files = sorted(capture.glob("*.jsonl")) if capture.is_dir() else [capture]   # one file per symbol, or one file
    for file in files:
        for record in buyer_stats.read_rows(file):
            p = exit_paths.from_capture(record)
            if p is not None:
                paths.append(p)
    cost = exit_paths.walked_cost_fn(costs)
    study = exit_paths.grid_study(paths, cost, reps=reps)
    theta = []
    for p in paths:
        _, j, _ = exit_paths._walk_single(p, p.stop, p.t1, None)
        t = exit_paths.theta_drag_r(p, j, rate)
        if t is not None:
            theta.append(t)
    study["baseline_check"] = exit_paths.baseline_check(paths, cost)
    study["excursions"] = exit_paths.excursions(paths)
    study["theta_drag_r_to_the_plan_exit"] = ({"n": len(theta), "mean": float(np.mean(theta)), "median": float(np.median(theta)), "p10": float(np.quantile(theta, 0.1)),
                                               "basis": "Black-Scholes decay with the spot and the IV frozen at the entry, on the plan exit of each path"} if theta else None)
    study["paths_with_underlying"] = int(sum(1 for p in paths if p.under_close is not None))
    study["sample"] = {"sessions": [min(p.session for p in paths), max(p.session for p in paths)] if paths else None,
                       "symbols": sorted({p.meta.get("symbol") for p in paths})}
    write_json(out / "exits-report.json", _clean(study))
    return study


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stage", choices=("stored", "features", "exits"))
    ap.add_argument("--data-root", type=Path)
    ap.add_argument("--table", type=Path)
    ap.add_argument("--paths", type=Path)
    ap.add_argument("--paper-db", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--reps", type=int, default=oos_r2.REPS)
    args = ap.parse_args(argv)
    core = Path(__file__).resolve().parents[2]
    if args.stage == "stored":
        stored_report(args.data_root, core, args.out, args.paper_db)
    elif args.stage == "features":
        features_report(load_table(args.table), args.out, args.reps)
    else:
        from backtest.core import engine, load_config
        from backtest.core.data import Cache
        config = load_config()
        ctx = engine.Context(config, Cache(args.data_root, config))
        exits_report(args.paths, args.out, ctx.costs, ctx.rate, args.reps)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
