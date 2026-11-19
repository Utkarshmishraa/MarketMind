"""The edge model: a pre-registered, out-of-sample edge estimate for every family, market cell and live setup (owner 19 Nov 2026: "model them and
refine so the system can provide the details of the edge %"). RESEARCH ONLY, never a gate, a size or an alert (D-013).

    python -m backtest.research.edge_model build [--data-root <replay data dir>] [--paper-db <paper ledger sqlite>] [--out <file>]

For each cell of the stored backtest results (family x layer x side, and every market cell family x layer x side x regime_key) and each family of
the paper ledger (the live ideas followed on the tape) it measures, on net R after costs (R = net rupees / the plan's initial risk):

* ``mean_net_r`` and its 95 % range: the session-block bootstrap of ``backtest.quant.resample`` (whole sessions are drawn, so the trades of one day
  stay together), ``reps`` replicates, seeded; ``p_edge_positive`` = the share of replicate means above zero, a MEASURED bootstrap share on this
  sample, never a promise; ``edge_pct`` = the same figures as a % of the risk (R x 100) and ``edge_pct_of_premium`` as a % of the premium paid;
* ``win_pct``, ``breakeven_win_pct`` (the win rate that makes the cell's own average win and loss net zero), ``cost_r`` and ``gross_r`` (the cost
  drag against the signal before costs), ``n``, ``sessions`` and ``effective_n`` (the trades of one session are not independent: the intra-session
  correlation shrinks the count);
* ``development`` and ``holdout`` reads (the stored build's global calendar holdout, from 2024-08-29): the holdout read is the out-of-sample edge;
* ``dsr`` = the deflated Sharpe ratio (``strategy_lab.stats``) of the per-session summed R against every trial of the research programme, and
  ``pbo`` (probability of backtest overfitting, CSCV) across the market cells of the family;
* ``q_bh`` = the Benjamini-Hochberg q of the one-sided bootstrap p across EVERY measured row of the table (one cell of a thousand that looks good by
  chance is not an edge).

The GRADE is pre-registered (``GRADE_RULES``; every threshold is a project choice, UNCALIBRATED, fixed before any result was read):

* ``not tested``  fewer than ``MIN_N`` trades or ``MIN_SESSIONS`` sessions, or no read outside the development sessions yet (a holdout under
  ``MIN_HOLDOUT_N`` trades while the record is a backtest);
* ``small edge``  the whole-record range is above zero, the development mean and the holdout mean are above zero, and ``q_bh`` <= ``FDR_Q``;
* ``PROVEN``      ``small edge`` plus the holdout's own range above zero, a deflated Sharpe at or above the repo's ``backtest_gate.dsr_min``, and a
  forward paper record of the same family of at least ``MIN_FORWARD_N`` trades with a positive mean. A research grade: D-014's forward-record
  PROVEN rule is unchanged;
* ``no edge``     everything else; ``detail`` says whether the cell LOSES (range below zero), shows no edge (range spans zero), or has an edge that
  did not hold out of sample.

A paper-ledger family has no holdout (a few weeks of live tape): its whole record is forward, so ``small edge`` needs only the whole-record range
above zero and ``q_bh`` <= ``FDR_Q``, and it is never ``PROVEN``. Research-library rules (rules on the underlying, net % per trade, one reading each)
are rows of their own unit: ``small edge`` only when the whole-search correction says they beat the search and both development halves are positive.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import numpy as np

from backtest.quant import resample
from backtest.research import buyer_sources, buyer_stats
from backtest.research.oos_r2 import benjamini_hochberg
from shared.contracts import edge_table as contract

HOLDOUT_FROM = "2024-08-29"   # the stored build's global calendar holdout (stats.json split)
MIN_N, MIN_SESSIONS, MIN_HOLDOUT_N, MIN_FORWARD_N = 100, 30, 30, 30   # UNCALIBRATED
MIN_SESSIONS_FORWARD = 15   # UNCALIBRATED: a forward (paper or recorded-premium) record spans weeks, not years; fewer sessions give no bootstrap range at all
MIN_SESSIONS_RANGE = 15     # the session-block bootstrap of fewer sessions is not a range (the percentile interval can miss the mean)
FDR_Q = 0.10
REPS = 1000
SEED = 20261119
DSR_MIN_FALLBACK = 0.95
GRADE_RULES = {"not_tested": f"n < {MIN_N} or sessions < {MIN_SESSIONS} or (backtest) holdout n < {MIN_HOLDOUT_N}",
               "small_edge": f"whole-record 95 % range above zero, development and holdout means above zero, BH q <= {FDR_Q} over every measured row",
               "proven": f"small edge + holdout range above zero + deflated Sharpe >= backtest_gate.dsr_min + forward paper n >= {MIN_FORWARD_N} with a positive mean",
               "no_edge": "everything else (detail: loses / shows no edge / did not hold out of sample)"}


def _f(v, d=4):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(float(v), d)


def measure(rows: Sequence[dict], reps: int = REPS, seed: int = SEED) -> dict:
    """Mean net R with its session-block bootstrap range and the measured share of replicate means above zero, plus the win figures."""
    net = np.array([r["net_r"] for r in rows], dtype=float)
    sessions = [r["session"] for r in rows]
    n = len(net)
    out: dict = {"n": n, "sessions": len(set(sessions))}
    if n == 0:
        return out
    out["mean_net_r"] = float(net.mean())
    if n >= 3 and out["sessions"] >= MIN_SESSIONS_RANGE:
        means, _ = resample.cluster_means(net.tolist(), sessions, reps=reps, seed=seed)
        lo, hi = np.quantile(means, [0.025, 0.975])
        out.update(ci_low=float(lo), ci_high=float(hi), p_edge_positive=float((means > 0).mean()),
                   p_not_positive=float((1 + (means <= 0).sum()) / (1 + len(means))))
    wins, losses = net[net > 0], net[net <= 0]
    out["win_pct"] = float(100.0 * len(wins) / n)
    if len(wins) and len(losses) and losses.mean() < 0:
        out["breakeven_win_pct"] = float(100.0 * -losses.mean() / (wins.mean() - losses.mean()))
    gross = [r["gross_r"] for r in rows if r.get("gross_r") is not None]
    cost = [r["cost_r"] for r in rows if r.get("cost_r") is not None]
    out["gross_r"] = float(np.mean(gross)) if gross else None
    out["cost_r"] = float(np.mean(cost)) if cost else None
    pct = [r["net_r"] * r["risk_frac"] for r in rows if r.get("risk_frac")]
    out["edge_pct_of_premium"] = float(100.0 * np.mean(pct)) if len(pct) == n else None
    icc = buyer_stats.session_icc(rows)
    out["effective_n"] = icc.get("effective_n")
    return out


def _pbo(rows_by_cell: dict[str, list[dict]]) -> dict:
    """PBO over a family's cells: per calendar quarter the cell's mean net R; a cell missing a quarter is left out (counted), never padded."""
    from strategy_lab.stats import pbo_cscv
    matrix: dict[str, dict[str, float]] = {}
    for key, rows in rows_by_cell.items():
        by: dict[str, list[float]] = defaultdict(list)
        for r in rows:
            y, m = r["session"][:4], int(r["session"][5:7])
            by[f"{y}Q{(m - 1) // 3 + 1}"].append(r["net_r"])
        if len(by) >= 4:
            matrix[key] = {q: float(np.mean(v)) for q, v in by.items()}
    if not matrix:
        return {"state": "UNAVAILABLE", "reason": "no cell has four quarters of trades"}
    cover: dict[str, int] = defaultdict(int)
    for v in matrix.values():
        for q in v:
            cover[q] += 1
    quarters = sorted(q for q, c in cover.items() if c >= max(2, len(matrix) // 2))   # the quarters at least half the cells traded in
    return pbo_cscv(matrix, 8, quarters or None)   # a cell lacking one of them is left out and counted, never padded


def _grade(m: dict, dev: dict, hold: dict, *, dsr: float | None, dsr_min: float, forward: dict | None, backtest: bool, q: float | None) -> tuple[str, str]:
    n, sessions = m.get("n", 0), m.get("sessions", 0)
    need = MIN_SESSIONS if backtest else MIN_SESSIONS_FORWARD
    if n < MIN_N or sessions < need or m.get("ci_low") is None:
        return contract.NOT_TESTED, f"only {n} trades over {sessions} sessions (minimum {MIN_N} trades over {need} sessions)"
    if backtest and hold.get("n", 0) < MIN_HOLDOUT_N:
        return contract.NOT_TESTED, f"the holdout holds {hold.get('n', 0)} trades (minimum {MIN_HOLDOUT_N}): no out-of-sample read yet"
    if m["ci_high"] < 0:
        return contract.NO_EDGE, "loses: the whole 95 % range is below zero"
    if m["ci_low"] <= 0:
        return contract.NO_EDGE, "shows no edge: the 95 % range spans zero"
    if backtest and not ((dev.get("mean_net_r") or 0) > 0 and (hold.get("mean_net_r") or 0) > 0):
        return contract.NO_EDGE, "the whole-record range is above zero but the edge did not hold out of sample (a development or holdout mean at or below zero)"
    if q is None or q > FDR_Q:
        return contract.NO_EDGE, f"the range is above zero, but across every row measured this is within what chance gives (BH q {q if q is None else round(q, 3)} > {FDR_Q})"
    proven = (backtest and (hold.get("ci_low") or 0) > 0 and dsr is not None and dsr >= dsr_min and forward is not None
              and forward.get("n", 0) >= MIN_FORWARD_N and (forward.get("mean_net_r") or 0) > 0)
    if proven:
        return contract.PROVEN, "range above zero in the whole record and the holdout, deflated Sharpe passes, forward paper record positive"
    return contract.SMALL_EDGE, ("the whole-record range is above zero and it held out of sample; not proven: " +
                                 ("; ".join(x for x in (
                                     None if (hold.get("ci_low") or 0) > 0 else "the holdout's own range spans zero",
                                     None if dsr is not None and dsr >= dsr_min else f"the deflated Sharpe is {dsr if dsr is None else round(dsr, 2)} against {dsr_min}",
                                     None if forward and forward.get("n", 0) >= MIN_FORWARD_N and (forward.get("mean_net_r") or 0) > 0 else "no forward paper record of 30 trades with a positive mean") if x)
                                  if backtest else "forward record only: no development or holdout split"))


def _row(level: str, family: str, layer: str, side: str, regime_key: str | None, rows: Sequence[dict], *, trials: int, holdout_from: str, reps: int,
         seed: int, dsr_min: float, forward: dict | None, backtest: bool) -> dict:
    m = measure(rows, reps, seed)
    dev_rows = [r for r in rows if r["session"] < holdout_from] if backtest else list(rows)
    hold_rows = [r for r in rows if r["session"] >= holdout_from] if backtest else []
    dev = measure(dev_rows, min(reps, 400), seed) if dev_rows else {"n": 0}
    hold = measure(hold_rows, min(reps, 400), seed) if hold_rows else {"n": 0}
    d = buyer_stats.dsr(rows, trials) if len(rows) >= 3 else {"state": "UNAVAILABLE"}
    row = {"id": "|".join(x for x in (level, family, layer, side, regime_key) if x), "level": level, "family": family, "layer": layer, "side": side,
           "regime_key": regime_key, "unit": "net R after costs (net rupees / the plan's initial risk)", "unit_short": "of the risk", "decimals": 1,
           "n": m["n"], "sessions": m["sessions"], "effective_n": m.get("effective_n"), "win_pct": _f(m.get("win_pct"), 1),
           "breakeven_win_pct": _f(m.get("breakeven_win_pct"), 1), "mean_net_r": _f(m.get("mean_net_r")), "ci_low": _f(m.get("ci_low")),
           "ci_high": _f(m.get("ci_high")), "edge_pct": _f(100 * m["mean_net_r"], 1) if m.get("mean_net_r") is not None else None,
           "edge_pct_low": _f(100 * m["ci_low"], 1) if m.get("ci_low") is not None else None,
           "edge_pct_high": _f(100 * m["ci_high"], 1) if m.get("ci_high") is not None else None,
           "edge_pct_of_premium": _f(m.get("edge_pct_of_premium"), 1), "p_edge_positive": _f(m.get("p_edge_positive"), 3),
           "gross_r": _f(m.get("gross_r")), "cost_r": _f(m.get("cost_r")),
           "development": {"n": dev.get("n", 0), "mean_net_r": _f(dev.get("mean_net_r"))} if backtest else None,
           "holdout": ({"n": hold.get("n", 0), "mean_net_r": _f(hold.get("mean_net_r")), "ci_low": _f(hold.get("ci_low")), "ci_high": _f(hold.get("ci_high")),
                        "edge_pct": _f(100 * hold["mean_net_r"], 1) if hold.get("mean_net_r") is not None else None} if backtest else None),
           "dsr": {"dsr": d.get("dsr"), "trials": d.get("trials"), "sessions": d.get("sessions"), "state": d.get("state"),
                   "threshold": dsr_min} if d else None,
           "first_session": min(r["session"] for r in rows) if rows else None, "last_session": max(r["session"] for r in rows) if rows else None,
           "_p": m.get("p_not_positive"), "_hold": hold, "_dev": dev, "_m": m, "_forward": forward, "_backtest": backtest}
    return row


def _finish(rows: list[dict], dsr_min: float) -> None:
    """BH q over every measured row, the grade, the sentence; drop the working fields."""
    p = {r["id"]: r["_p"] for r in rows if r["_p"] is not None and r["n"] >= MIN_N}
    q = benjamini_hochberg(p)
    for r in rows:
        r["q_bh"] = q.get(r["id"])
        dsr_v = (r.get("dsr") or {}).get("dsr")
        r["grade"], r["grade_detail"] = _grade(r["_m"], r["_dev"], r["_hold"], dsr=dsr_v, dsr_min=dsr_min, forward=r["_forward"],
                                               backtest=r["_backtest"], q=r["q_bh"])
        r["sentence"] = contract.sentence(r)
        for k in ("_p", "_hold", "_dev", "_m", "_forward", "_backtest"):
            r.pop(k, None)


def library_rows(rules: list[dict]) -> list[dict]:
    """One row per research-library rule's primary reading (rules on the underlying, net % per trade). Range and probability are DERIVED from the
    stored session-clustered t (se = mean / t): a normal approximation, said so; ``small edge`` only when the whole-search correction beat it."""
    out = []
    for r in rules:
        if r.get("reading") != "primary" or not r.get("n") or r.get("mean_net_pct") is None:
            continue
        mean, t = float(r["mean_net_pct"]), r.get("t_cluster")
        se = abs(mean / t) if t else None
        lo, hi = (mean - 1.96 * se, mean + 1.96 * se) if se else (None, None)
        p_pos = 0.5 * math.erfc(-t / math.sqrt(2)) if t is not None else None
        n, days = int(r["n"]), int(r.get("days") or 0)
        if n < MIN_N or days < MIN_SESSIONS or lo is None:
            grade, detail = contract.NOT_TESTED, f"only {n} trades over {days} days"
        elif r.get("beats_search") and r.get("both_halves_positive"):
            grade, detail = contract.SMALL_EDGE, "beats the whole-search correction (Hansen SPA) and both development halves are positive; development window only, rules on the underlying"
        elif lo > 0:
            grade, detail = contract.NO_EDGE, "looks positive alone but does not beat the whole search of the library (a lucky draw among thousands of lines)"
        else:
            grade, detail = contract.NO_EDGE, "shows no edge: the range spans zero" if hi > 0 else "loses"
        row = {"id": f"library_rule|{r['rule']}|{r['line']}", "level": "library_rule", "family": r["rule"], "layer": "UNDERLYING", "side": "ALL", "regime_key": r["line"],
               "unit": "net % of the underlying move per trade, not R (rules on the underlying or futures, development window)", "unit_short": "of the underlying move", "decimals": 2,
               "n": n, "sessions": days, "effective_n": None, "win_pct": _f(r.get("win_pct"), 1), "breakeven_win_pct": None, "mean_net_r": None, "ci_low": None,
               "ci_high": None, "edge_pct": _f(mean, 3), "edge_pct_low": _f(lo, 3), "edge_pct_high": _f(hi, 3), "edge_pct_of_premium": None,
               "p_edge_positive": _f(p_pos, 3), "gross_r": None, "cost_r": None, "development": None, "holdout": None, "dsr": None, "q_bh": None,
               "search_t": r.get("search_t"), "beats_search": r.get("beats_search"), "grade": grade, "grade_detail": detail}
        row["sentence"] = contract.sentence(row)
        out.append(row)
    return out


def build_table(stored: Sequence[dict], paper: Sequence[dict], library: Sequence[dict], *, trials: int, holdout_from: str = HOLDOUT_FROM,
                reps: int = REPS, seed: int = SEED, dsr_min: float = DSR_MIN_FALLBACK, built_from: dict | None = None) -> dict:
    """The table. ``stored``: stored trades with R (``buyer_stats.r_rows``, one bar basis); ``paper``: ``buyer_sources.paper_rows``; ``library``:
    ``buyer_sources.library_rows``."""
    rows: list[dict] = []
    forward_by_family: dict[str, dict] = {}
    for fam, group in buyer_stats.group(paper, lambda r: r["family"]).items():
        net = [r["net_r"] for r in group]
        forward_by_family[fam] = {"n": len(net), "mean_net_r": float(np.mean(net))}
    cells = buyer_stats.group(stored, lambda r: f"{r['family']}|{r['layer']}|{r['side']}")
    for key, group in sorted(cells.items()):
        fam, layer, side = key.split("|")
        rows.append(_row("family", fam, layer, side, None, group, trials=trials, holdout_from=holdout_from, reps=reps, seed=seed, dsr_min=dsr_min,
                         forward=forward_by_family.get(fam), backtest=True))
    by_cell: dict[tuple, list[dict]] = defaultdict(list)
    for r in stored:
        if r.get("regime_key"):
            by_cell[(r["family"], r["layer"], r["side"], r["regime_key"])].append(r)
    for (fam, layer, side, regime_key), group in sorted(by_cell.items()):
        rows.append(_row("market_cell", fam, layer, side, regime_key, group, trials=trials, holdout_from=holdout_from, reps=min(reps, 400), seed=seed,
                         dsr_min=dsr_min, forward=forward_by_family.get(fam), backtest=True))
    for fam, group in sorted(buyer_stats.group(paper, lambda r: r["family"]).items()):
        rows.append(_row("paper_family", fam, "PAPER_LIVE", "BUY", None, group, trials=trials, holdout_from=holdout_from, reps=reps, seed=seed,
                         dsr_min=dsr_min, forward=None, backtest=False))
    _finish(rows, dsr_min)
    # PBO per family over its market cells (>= 100 trades), report only: how likely the in-sample best cell is at or below the median out of sample
    pbo_by_family: dict[str, dict] = {}
    for fam_layer in sorted({(r["family"], r["layer"]) for r in stored}):
        group = {f"{c[2]}|{c[3]}": rs for c, rs in by_cell.items() if (c[0], c[1]) == fam_layer and len(rs) >= MIN_N}
        pbo_by_family["|".join(fam_layer)] = _pbo(group) if len(group) >= 2 else {"state": "UNAVAILABLE", "reason": "fewer than two cells of 100 trades"}
    for r in rows:
        if r["level"] == "family":
            r["pbo"] = pbo_by_family.get(f"{r['family']}|{r['layer']}")
    rows += library_rows(library)
    counts = defaultdict(int)
    for r in rows:
        counts[(r["level"], r["grade"])] += 1
    return {"schema": contract.SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(), "label": contract.LABEL, "grade_rules": GRADE_RULES,
            "design": {"holdout_from": holdout_from, "bootstrap": "stationary-free session-block bootstrap: whole sessions drawn with replacement (backtest.quant.resample.cluster_means)",
                       "reps": reps, "seed": seed, "min_n": MIN_N, "min_sessions": MIN_SESSIONS, "min_holdout_n": MIN_HOLDOUT_N, "fdr_q": FDR_Q,
                       "program_trials_for_dsr": trials, "dsr_min": dsr_min, "tests_in_fdr_family": sum(1 for r in rows if r.get("q_bh") is not None)},
            "built_from": built_from or {}, "pbo_by_family_layer": pbo_by_family,
            "grade_counts": {f"{lv}|{g}": n for (lv, g), n in sorted(counts.items())}, "rows": rows}


def write(table: dict, out: Path) -> None:
    from backtest.research.option_buying_study import _clean
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(_clean(table), allow_nan=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out)   # whole file or none: a reader never sees a half-written table


def build_from_files(data_root: Path, repo_core: Path, paper_db: Path | None, reps: int = REPS) -> dict:
    data = data_root / "backtest"
    raw = buyer_stats.read_rows(data / ("trades.jsonl.gz" if (data / "trades.jsonl.gz").exists() else "trades.jsonl"))
    stored, dropped = buyer_stats.r_rows(buyer_stats.one_basis(raw))
    from backtest.research.option_buying_study import program_trials
    trials = program_trials(data / ("trials.jsonl.gz" if (data / "trials.jsonl.gz").exists() else "trials.jsonl"), repo_core / "backtest" / "research_trials.jsonl")
    paper = buyer_sources.paper_rows(paper_db) if paper_db is not None and paper_db.exists() else []
    library: list[dict] = []
    rules_dir = data / "research_rules"
    if rules_dir.exists():
        def load(p: Path) -> dict:
            opener = gzip.open if p.suffix == ".gz" else open
            with opener(p, "rt", encoding="utf-8") as fh:
                return json.load(fh)
        payloads = {p.name.split(".json")[0]: load(p) for p in sorted((rules_dir / "dev").glob("*.json*")) if p.is_file()}
        sc = next((rules_dir / n for n in ("search_correction.json.gz", "search_correction.json") if (rules_dir / n).exists()), None)
        library = buyer_sources.library_rows(payloads, (load(sc).get("per_try") if sc else None))
    try:
        from backtest.core.certify import dsr_threshold
        dsr_min = dsr_threshold()
    except Exception:  # noqa: BLE001 - the stated fallback below is labelled in the table
        dsr_min = DSR_MIN_FALLBACK
    return build_table(stored, paper, library, trials=trials, reps=reps, dsr_min=dsr_min,
                       built_from={"stored_rows": len(raw), "rows_without_positive_risk": dropped, "paper_rows": len(paper), "library_lines": len(library),
                                   "note": "stored backtest results as they stand: a rebuilt backtest changes the figures on the next run of this job"})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("build",))
    ap.add_argument("--data-root", type=Path)
    ap.add_argument("--paper-db", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--reps", type=int, default=REPS)
    args = ap.parse_args(argv)
    from backtest.core import data_root, load_config
    root = args.data_root or data_root(load_config())
    if root is None:
        print("edge_table: no backtest data root found")
        return 2
    core = Path(__file__).resolve().parents[2]
    paper = args.paper_db or (Path(os.environ["MIA_PAPER_LEDGER_DB"]) if os.getenv("MIA_PAPER_LEDGER_DB") else None)   # the jobs service's own ledger file
    table = build_from_files(Path(root), core, paper, args.reps)
    out = args.out or contract.path(root)
    write(table, out)
    print(f"edge_table: {len(table['rows'])} rows, grades {table['grade_counts']} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
