"""T-225 Batch 2: one-time holdout certification per family x side x config version, and the gate's as-of track
record (docs/designs/T-225-backtest-gate.md sections 3.2 and 5).

    python -m backtest.core.certify                 # certify pending cells, write the report
    python -m backtest.core.certify report          # report only (no certification)
    python -m backtest.core.certify --repeat STAGED_BREAKOUT CE   # audited repeat

Certification of one (family, side, deciding layer) cell. T-1584 (quant review 24 Oct 2026 #4): the trades of every
market type the family's class is eligible in are pooled (``ALL_MARKETS``); the market type is a sign-consistency
check (``regime_consistency``: no market type with enough sessions may be significantly negative, Holm), so a rare
market type no longer needs its own 200 trades and the per-cell trial count no longer multiplies by market types:

1. Development (the global chronological split, ``calibration_sessions`` in neither set, T-2349): the cell's
   trades must meet every ``risk.yaml backtest_gate`` minimum (200 trades, 40 sessions, session-level t >= 3, plus the other
   configured checks; the same function the live gate uses), and its bootstrap p-value
   must pass a Benjamini-Hochberg false-discovery control at ``validation.yaml backtest_gate.fdr_q`` across every
   cell evaluated in the run (multiple testing). A development failure never looks at the holdout.
2. Holdout: only when the holdout holds >= ``minimum_sample.holdout_trades`` trades of the cell (counting, not
   scoring). The holdout outcome is then evaluated ONCE and recorded (CERTIFIED or FAILED) in the gate cache's
   ``certifications`` table and the append-only ledger ``validation.yaml backtest_gate.certification_ledger``.
3. T-1155: the holdout is keyed on the SESSIONS it looked at, not on the config version. A cell's holdout sessions
   spent by any earlier evaluation (any config version, repeat or not) are never evaluated again as untouched: a
   new config version is evaluated on the cell's still-unspent holdout sessions only, and is refused
   (REFUSED_SPENT_HOLDOUT) when none are left or too few trades remain on them. A second evaluation under the SAME
   config version is refused (REFUSED_REPEAT) unless requested with ``--repeat``; a repeat is recorded with
   ``repeat = 1`` and never replaces the first result (the gate reads only the first). The append-only trial ledger
   (``trials.jsonl``) counts every attempted cell across runs; that cumulative count is on the certification output
   (``trials``) and feeds the Deflated Sharpe Ratio (report only, ``strategy_lab.stats.deflated_sharpe``). T-1585: the
   count is ``backtest.trial_ledger.all_trials`` (certification, user strategy and registered study trials), and the
   report carries the yearly trial budget per family (a warning, never a gate).
4. T-497: a MODELLED layer cell is never certified (status MODELLED_SCREEN_ONLY, no record, no holdout look):
   modelled evidence may only hold an idea; certification needs real evidence (REAL_OPTION or EQUITY). T-2997 (6 Nov
   2026 option pricing benchmark: the model's premiums gave about Rs 180 a trade more than the recorded ones) asks for
   exactly this, so the rule is unchanged; the readers of this report label a MODELLED cell's figures as an UPPER
   BOUND from the one benchmark value (backtest/model_bound.py, backtest.yaml modelled_premium_benchmark).
5. T-2756: a STORED_DAILY_SURVIVORS trade (universe from stored daily bars, blind to delisted stocks) is never counted:
   not in a development or holdout minimum, not in a gate cell (stats.certifying_rows). A cell with only such trades is
   SURVIVORS_ONLY (no record, no holdout look, no trial). No threshold changes. FO_LIST_MONTHLY trades are MODELLED, so
   rule 4 already keeps them out.

Trades come from ``trades.jsonl`` of the last ``run --gate``; certification runs only when the latest completed gate
run was built for the live config version (otherwise the trades may belong to another configuration).
Read-only on Kite (no request at all); nothing here approves, routes or places a trade.

T-1152: a CERTIFIED cell is ELIGIBLE at the gate only with the owner's approval reference recorded next to it. That
is a manual owner action, never automatic (no other code path writes it)::

    python -m backtest.core.certify approve FAMILY SIDE --ref "<owner approval reference>"

It approves the first CERTIFIED certification of the live config version only (each deciding layer of that family
x side that is CERTIFIED), refuses anything else and never overwrites an approval; a config change needs a
new certification and a new approval.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backtest import trial_ledger
from backtest.baseline import holm
from backtest.core import data_root, load_config
from backtest.core.gate_rules import ALL_MARKETS
from backtest.core.stats import (LABELLED, cell_metrics, certify_exit, certifying_rows, gate_cells, judged_rows,
                                      known_as_of, layer_key, month_folds)
from backtest.splits import (calibration_sessions, embargo_sessions, embargoed_split, horizon_embargo,
                               load_validation, widen_embargo)
from backtest.core.stats import SESSION_MOMENT_KEYS
from strategy_lab.stats import deflated_sharpe, deflated_sharpe_from_returns, pbo_cscv

CERTIFIED, FAILED = "CERTIFIED", "FAILED"
SURVIVORS_ONLY = "SURVIVORS_ONLY"


def kind_of(layer: str) -> str:
    return "EQUITY" if layer.startswith("EQUITY|") else "OPTION"


def benjamini_hochberg(p_values: dict[Any, float | None], q: float) -> set:
    """Keys whose p-value is significant at false-discovery rate ``q`` (Benjamini & Hochberg 1995). A missing
    p-value counts as 1.0 (never significant) and still counts as a test."""
    ordered = sorted(p_values.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], str(kv[0])))
    m, cutoff = len(ordered), -1
    for rank, (_, p) in enumerate(ordered, 1):
        if (1.0 if p is None else p) <= q * rank / m:
            cutoff = rank
    return {key for key, _ in ordered[:cutoff]} if cutoff > 0 else set()


def bh_adjusted(p_values: dict[Any, float | None]) -> dict[Any, float]:
    """Benjamini-Hochberg adjusted p-values (q-values): key -> min over ranks j >= i of min(1, m p_(j) / j), so a key
    is significant at ``q`` exactly when :func:`benjamini_hochberg` keeps it. A missing p counts as 1.0 and as a test."""
    ordered = sorted(p_values.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], str(kv[0])))
    m, out, running = len(ordered), {}, 1.0
    for rank in range(m, 0, -1):
        key, p = ordered[rank - 1]
        running = min(running, min(1.0, (1.0 if p is None else p) * m / rank))
        out[key] = round(running, 6)
    return out


def candidate_cells(trades: list[dict], gate: dict, library: dict) -> dict[tuple, list[dict]]:
    """T-1584: (family, side, ALL_MARKETS, layer) -> trades, for the deciding layer of each kind
    (``backtest_gate.layers``): every market type the family's class is eligible in, pooled (a trade of an ineligible
    market type is left out: the live gate holds it as REGIME_INELIGIBLE anyway). Excludes the family's ineligible
    alignments and any trade with an UNAVAILABLE regime input. A cell whose trades are all ineligible stays, empty."""
    layers = gate.get("layers") or {}
    families, classes = library.get("families") or {}, library.get("classes") or {}
    cells: dict[tuple, list[dict]] = defaultdict(list)
    for t in trades:
        lay = layer_key(t)
        if layers.get(kind_of(lay)) != lay or not t.get("market_regime") or "UNAVAILABLE" in str(t.get("regime_key")):
            continue
        fam = families.get(t.get("family")) or {}
        if t.get("alignment") in (fam.get("ineligible_alignment") or []):
            continue
        rows = cells[(t["family"], t["side"], ALL_MARKETS, lay)]
        if t["market_regime"] in ((classes.get(fam.get("class")) or {}).get("eligible_regimes") or []):
            rows.append(t)
    return cells


def regime_consistency(rows: list[dict], cfg: dict | None) -> tuple[list[tuple[str, str]], list[dict]]:
    """T-1584 sign-consistency check of one pooled certification cell (development trades): per market type with at
    least ``min_sessions`` sessions, the one-sided session-clustered test that its mean session R is below zero
    (t = mean / (sd / sqrt(n)), p = Phi(t), normal approximation); Holm across the market types at ``alpha``. Any
    rejected market type fails the cell (REGIME_NEGATIVE). Fails CLOSED: no config, or a trade without its risk
    (no session R) is a reason. Returns (reasons, per-market-type rows for the record)."""
    if not cfg or cfg.get("min_sessions") is None or cfg.get("alpha") is None:
        return [("REGIME_CHECK_UNCONFIGURED", "validation.yaml backtest_gate.regime_consistency is not set")], []
    min_sessions, alpha = int(cfg["min_sessions"]), float(cfg["alpha"])
    by: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by[row["market_regime"]].append(row)
    detail, p_values = [], {}
    for market, group in sorted(by.items()):
        series = session_r(group)
        if series is None:
            return [("REGIME_UNCHECKED", f"{market}: a trade lacks its initial risk (no session R)")], detail
        entry = {"market_regime": market, "sessions": len(series), "mean_r": round(sum(series) / len(series), 4),
                 "t_stat": None, "p_negative": None, "tested": len(series) >= min_sessions}
        sd = math.sqrt(_variance(series)) if len(series) >= 2 else 0.0
        if entry["tested"] and sd > 0:
            t = (sum(series) / len(series)) / (sd / math.sqrt(len(series)))
            entry["t_stat"], entry["p_negative"] = round(t, 3), 0.5 * (1.0 + math.erf(t / math.sqrt(2.0)))
            p_values[market] = entry["p_negative"]
        elif entry["tested"]:     # every session the same R: a loss on every session is negative beyond doubt
            entry["p_negative"] = p_values[market] = 0.0 if entry["mean_r"] < 0 else 1.0
        detail.append(entry)
    rejected = {k for k, (_, hit) in holm(p_values, alpha).items() if hit}   # the one Holm (backtest.baseline)
    for entry in detail:
        entry["significantly_negative"] = entry["market_regime"] in rejected
    return [("REGIME_NEGATIVE", f"{e['market_regime']}: mean session R {e['mean_r']} t {e['t_stat']} over "
                                f"{e['sessions']} sessions (Holm alpha {alpha})") for e in detail
            if e["significantly_negative"]], detail


def _summary(metrics: dict) -> dict:
    keys = ("n", "t1_rate", "break_even_t1_rate", "expectancy", "ci_low", "ci_high", "p_value", "stressed_expectancy",
            "max_dd", "max_dd_r", "t_stat", "t_stat_sessions", "wf_positive_share", "wf_folds", "from_session", "to_session",
            "sessions", "symbols") + SESSION_MOMENT_KEYS
    return {k: metrics.get(k) for k in keys if metrics.get(k) is not None}


def session_r(rows: list[dict]) -> list[float] | None:
    """Per-session mean R (net rupees / the trade's own initial risk), in session order: the observation unit of the
    gate's session-level t statistic (stats.cell_metrics). None when any trade lacks a positive risk."""
    by: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        risk = row.get("risk_rupees")
        if risk is None or float(risk) <= 0 or row.get("net_rupees") is None:
            return None
        by[row["session"]].append(float(row["net_rupees"]) / float(risk))
    return [sum(v) / len(v) for _, v in sorted(by.items())]


def month_r(rows: list[dict], sessions: list[str]) -> dict[str, float] | None:
    """T-1262: per calendar month of ``sessions``, the mean session R over every session of that month (a session
    without a trade of the cell counts 0): one trial's row of the CSCV performance matrix. None as session_r."""
    by = session_r(rows)
    if by is None:
        return None
    per_session = dict(zip(sorted({r["session"] for r in rows}), by))
    months: dict[str, list[float]] = defaultdict(list)
    for s in sessions:
        months[s[:7]].append(per_session.get(s, 0.0))
    return {m: round(sum(v) / len(v), 6) for m, v in sorted(months.items())}


def _pbo(month_rows: list[dict], max_groups: int, months: list[str]) -> dict:
    """The PBO block of one certification run (report only; it gates nothing): CSCV over this run's development
    months, every trial (ledger + this run) whose per-month row covers them."""
    matrix = {f"t{i}": row for i, row in enumerate(month_rows) if row}
    out = pbo_cscv(matrix, max_groups, months)
    return {**out, "unit": "per-month mean session R", "note": "report only: never a gate"}


def trial_sharpe(development: dict | None) -> float | None:
    """Per-session Sharpe of one trial from its stored development summary: SR = t / sqrt(sessions) (the t statistic
    is mean / (sd / sqrt(sessions)) over session mean R). None when the trial has no t statistic, or when its development
    field is not a summary (13 Nov 2026: a study row stored a date span there and the whole certify run crashed)."""
    if not isinstance(development, dict):
        return None
    t, n = development.get("t_stat"), development.get("t_stat_sessions")
    try:
        return float(t) / float(n) ** 0.5 if t is not None and n and int(n) >= 2 else None
    except (TypeError, ValueError):
        return None


# T-4127: the Deflated Sharpe grade of a family (report only: never a gate, never the certification verdict, D-013)
DSR_PASS, DSR_NO_EDGE = "passes the deflated Sharpe test", "no proven edge"
DSR_LABEL = ("Deflated Sharpe ratio (Bailey and Lopez de Prado 2014): the probability that the family's per-session "
             "Sharpe beats the expected best Sharpe of the N trials tried in the family; report only, never a gate")


def dsr_threshold(validation: dict | None = None) -> float:
    """validation.yaml ``backtest_gate.dsr_min`` (settings registry ops.backtest_dsr_min), the one value; a
    ``validation`` dict without it (a test's own block) reads the committed file."""
    value = ((validation or {}).get("backtest_gate") or {}).get("dsr_min")
    return float(value if value is not None else load_validation()["backtest_gate"]["dsr_min"])


def dsr_block(moments: dict, trials: int, variance: float | None, threshold: float,
              variance_basis: str | None = None) -> dict:
    """The DSR of one trial from its STORED session-level moments (``sr_session``, ``sr_n``, ``sr_skew``,
    ``sr_kurtosis``) against ``trials`` trials whose Sharpe ratios have ``variance``. Without a measured variance
    (fewer than 2 trial Sharpes known) the null variance 1/T is used, the unskilled trial's sampling variance (the
    v2 backtest-quant study's method), and ``variance_basis`` says so. ``grade``: DSR_PASS at or above ``threshold``,
    DSR_NO_EDGE below it or when the DSR cannot be computed (a grade never fails open)."""
    sr, n = moments.get("sr_session"), moments.get("sr_n")
    skew, kurt = moments.get("sr_skew"), moments.get("sr_kurtosis")
    base = {"label": DSR_LABEL, "threshold": threshold, "trials": int(trials), "unit": "per-session summed R",
            "note": "report only: never a gate"}
    if sr is None or skew is None or kurt is None or not n or int(n) < 3:
        return {**base, "state": "UNAVAILABLE", "grade": DSR_NO_EDGE,
                "reason": f"needs the session-level Sharpe, skew and kurtosis over >= 3 sessions ({n or 0} sessions)"}
    if variance is None or variance <= 0:
        variance, variance_basis = 1.0 / int(n), "null variance 1/T (fewer than 2 trial Sharpe ratios known)"
    got = deflated_sharpe(float(sr), int(n), float(skew), float(kurt), max(int(trials), 1), float(variance))
    if got.get("state") != "OK":
        return {**base, **got, "trials": int(trials), "grade": DSR_NO_EDGE}
    return {**base, **got, "trials": int(trials),
            "variance_basis": variance_basis or "variance of the family's trial Sharpe ratios",
            "grade": DSR_PASS if got["dsr"] >= threshold else DSR_NO_EDGE}


def family_trial_stats(rows: list[dict]) -> dict[str, dict]:
    """{family: {"trials": rows of the family, "sharpes": their stored session-level Sharpe ratios}} of trial-ledger
    rows. A row stored before T-4127 has no ``sr_session``: it counts as a trial, its Sharpe is unknown."""
    out: dict[str, dict] = {}
    for row in rows:
        family = row.get("family")
        if not family:
            continue
        stats = out.setdefault(family, {"trials": 0, "sharpes": []})
        stats["trials"] += 1
        dev = row.get("development")
        sr = dev.get("sr_session") if isinstance(dev, dict) else None
        if isinstance(sr, (int, float)) and math.isfinite(sr):
            stats["sharpes"].append(float(sr))
    return out


def dsr_families(entries: list[dict]) -> list[dict]:
    """One row per family that reached development: the family's best cell by DSR (the cell a selection would pick;
    the deflation already counts every trial of the family), with its grade."""
    best: dict[str, dict] = {}
    for e in entries:
        block = (e.get("development") or {}).get("dsr_family")
        if not block:
            continue
        row = {"family": e["family"], "side": e["side"], "market_regime": e["market_regime"], "layer": e["layer"],
               "status": e.get("status"), **{k: block.get(k) for k in (
                   "state", "dsr", "sharpe", "sr0", "observations", "skew", "kurtosis", "trials", "sharpe_variance",
                   "variance_basis", "trials_basis", "threshold", "grade", "reason")}}
        held = best.get(e["family"])
        if held is None or (row.get("dsr") if row.get("dsr") is not None else -1.0) > (
                held.get("dsr") if held.get("dsr") is not None else -1.0):
            best[e["family"]] = row
    return [{**row, "label": DSR_LABEL} for _, row in sorted(best.items())]


def _variance(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    m = sum(values) / len(values)
    return sum((v - m) ** 2 for v in values) / (len(values) - 1)


def certify(trades: list[dict], gate: dict, cache_cfg: dict, validation: dict, library: dict, config_version: str,
            recorded: Callable[[tuple], dict | None], repeat: set | None = None, now: datetime | None = None,
            prior_trials: int = 0, spent: Callable[[tuple, list[str]], set[str]] | None = None,
            prior_trial_sharpes: list[float] | None = None, prior_trial_months: list[dict] | None = None,
            prior_family: dict[str, dict] | None = None, family_cells: dict[str, int] | None = None) -> dict:
    """Pure certification pass. ``recorded(key)`` returns the first recorded certification of a cell (any config
    version, or None); ``spent(key, sessions)`` which of ``sessions`` the cell's holdout already spent (any config
    version; default: all of them once ``recorded`` finds a record). ``prior_trials`` / ``prior_trial_sharpes`` come
    from the trial ledger of earlier runs; ``prior_family`` is family_trial_stats of that ledger and ``family_cells`` the
    gate cache's trials per family (T-4127: the family's DSR counts the larger of the two). Returns {"records": rows to write, "cells": status of every candidate cell,
    "trials": the cumulative trial count across runs, "fdr_trials": tests in this run's FDR}."""
    from backtest.core.gate_rules import screen_only, threshold_reasons

    repeat = set(repeat or ())
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    split, minimum = validation.get("split") or {}, validation.get("minimum_sample") or {}
    q = float((validation.get("backtest_gate") or {}).get("fdr_q"))
    holdout_min = int(minimum["holdout_trades"])
    min_trades = int(gate["min_trades"])
    sessions = sorted({t["session"] for t in trades})
    split_result = embargoed_split(sessions, float(split["holdout_fraction"]),
                                   calibration_sessions(validation), embargo_sessions(validation))
    dev, gap, hold = split_result["development"], split_result["embargo"], split_result["holdout"]
    dev_set, hold_set = set(dev), set(hold)
    # T-2421 (owner 30 Oct): the cells are judged on the exit the card plans (labelling.certify_exit); the split above
    # stays over every trade's session, the same calendar as the information cells
    judged_exit = certify_exit(validation)
    trades = judged_rows(trades, validation)
    min_train = int(split.get("walk_forward_min_train", 10))
    folds_memo: dict[int, list[str]] = {}
    families, classes = library.get("families") or {}, library.get("classes") or {}
    results, dev_ok, p_values, dev_series, dev_months = [], {}, {}, {}, {}
    for key, rows in sorted(candidate_cells(trades, gate, library).items()):
        family, side, market, layer = key
        fam = families.get(family) or {}
        klass = classes.get(fam.get("class")) or {}
        entry: dict[str, Any] = {"family": family, "side": side, "market_regime": market, "layer": layer}
        results.append(entry)
        if fam.get("status") != "PUBLISHED_PRIOR" or klass.get("status") != "PUBLISHED_PRIOR":
            entry.update(status="UNPROVEN_FAMILY")
            continue
        if not rows:      # T-1584: no trade in a market type the family's class is eligible in
            entry.update(status="REGIME_INELIGIBLE")
            continue
        if screen_only(layer):    # T-497: MODELLED never certifies, and its holdout is not spent on it
            entry.update(status="MODELLED_SCREEN_ONLY",
                         note="modelled evidence may only hold; certification needs real-option trades")
            continue
        # T-2756: a STORED_DAILY_SURVIVORS trade never counts: the cell must clear every minimum without them
        kept = certifying_rows(rows)
        if len(kept) < len(rows):
            entry["survivors_excluded"] = len(rows) - len(kept)
        if not kept:
            entry.update(status=SURVIVORS_ONLY,
                         note="every trade comes from the stored-daily universe, which cannot see delisted stocks: "
                              "evidence with its label, never a certification")
            continue
        rows = kept
        # T-1581: the cell's gap before its holdout is at least its longest labelling horizon (a 10-session stock
        # idea entered on the last development day must not be scored on holdout bars); development is unchanged
        cell_split = widen_embargo(split_result, horizon_embargo(rows, validation))
        cell_embargo = cell_split["embargo_sessions"]
        if cell_embargo not in folds_memo:
            folds_memo[cell_embargo] = month_folds(dev, min_train, cell_embargo)
        first = recorded(key)
        cell_hold = list(cell_split["holdout"])
        used: set[str] = set()
        if key not in repeat:
            if first and first.get("config_version") == config_version:
                entry.update(status="REFUSED_REPEAT", recorded=first["verdict"],
                             note="holdout already evaluated once for this config version; a repeat needs --repeat")
                continue
            # T-1155: sessions spent by ANY earlier evaluation of this cell are never untouched again, whatever the config
            used = set(spent(key, list(cell_hold))) if spent else (set(cell_hold) if first else set())
            cell_hold = [s for s in cell_hold if s not in used]
            if used and not cell_hold:
                entry.update(status="REFUSED_SPENT_HOLDOUT", recorded=(first or {}).get("verdict"),
                             spent_sessions=len(used),
                             note="every holdout session of this cell was already evaluated (any config version); "
                                  "a new evaluation needs unspent sessions")
                continue
        dev_rows = [t for t in rows if t["session"] in dev_set and known_as_of(t, None)
                    and t.get("outcome") in LABELLED]
        metrics = cell_metrics(dev_rows, cache_cfg, "|".join(("CERT",) + key), folds_memo[cell_embargo])
        entry["development"] = _summary(metrics)
        reasons = threshold_reasons(metrics, gate, min_trades)
        # T-1584: the market type is a sign-consistency check inside the pooled cell (no market type may be
        # significantly negative), never its own 200-trade cell
        regime_reasons, entry["development"]["regimes"] = regime_consistency(
            dev_rows, (validation.get("backtest_gate") or {}).get("regime_consistency"))
        reasons = list(reasons) + regime_reasons
        p_values[key] = metrics.get("p_value")
        dev_series[key] = session_r(dev_rows)
        dev_months[key] = month_r(dev_rows, dev)
        if reasons:
            entry.update(status="DEVELOPMENT_FAIL", reasons=[f"{c}: {d}" for c, d in reasons])
        else:
            dev_ok[key] = (entry, rows, first, cell_hold, used)
    passing = benjamini_hochberg(p_values, q)
    # Modelled cells are display-only screens, not certification attempts. They
    # must not consume trial numbers or inflate the multiple-testing ledger.
    trial_results = [row for row in results if not screen_only(row["layer"]) and row.get("status") != SURVIVORS_ONLY]
    cumulative_trials = int(prior_trials) + len(trial_results)
    # Deflated Sharpe Ratio (report only, no gate): variance of the trial Sharpe ratios over every run's trials
    sharpes = list(prior_trial_sharpes or []) + [s for s in (trial_sharpe(r.get("development")) for r in trial_results)
                                                 if s is not None]
    sharpe_variance = _variance(sharpes)
    for key, (entry, _rows, _first, _hold, _used) in dev_ok.items():
        entry["development"]["deflated_sharpe"] = _dsr(dev_series.get(key), cumulative_trials, sharpe_variance,
                                                       len(sharpes))
    # T-4127: the Deflated Sharpe grade of every cell that reached development, against the trials of its family
    threshold = dsr_threshold(validation)
    family_now = family_trial_stats(trial_results)
    for row in trial_results:
        dev_block = row.get("development")
        if not isinstance(dev_block, dict):
            continue
        fam = row["family"]
        before = (prior_family or {}).get(fam) or {"trials": 0, "sharpes": []}
        ledger_n = before["trials"] + family_now[fam]["trials"]
        cell_n = int((family_cells or {}).get(fam) or 0)
        block = dsr_block(dev_block, max(ledger_n, cell_n),
                          _variance(before["sharpes"] + family_now[fam]["sharpes"]), threshold)
        block["trials_basis"] = (f"gate cache cells of the family ({cell_n})" if cell_n > ledger_n else
                                 f"certification trials of the family across runs ({ledger_n})")
        dev_block["dsr_family"] = block
        dev_block["dsr_grade"] = block["grade"]
    records = []
    for key, (entry, rows, first, cell_hold, used) in dev_ok.items():
        if key not in passing:
            entry.update(status="DEVELOPMENT_FAIL", reasons=[f"FDR: p {entry['development'].get('p_value')} not "
                                                             f"significant at q {q} over {len(p_values)} cells"])
            continue
        cell_set = set(cell_hold)
        hold_rows = [t for t in rows if t["session"] in cell_set and known_as_of(t, None)
                     and t.get("outcome") in LABELLED and t.get("net_rupees") is not None]
        if len(hold_rows) < holdout_min:     # counting only: no holdout outcome is looked at
            entry.update(status="REFUSED_SPENT_HOLDOUT" if used else "PENDING_HOLDOUT_SAMPLE",
                         holdout_trades=len(hold_rows), **({"spent_sessions": len(used)} if used else {}))
            continue
        hm = cell_metrics(hold_rows, {**cache_cfg, "bootstrap": {}}, "|".join(("HOLD",) + key), [])
        hold_reasons = threshold_reasons(hm, gate, holdout_min,
                                         checks=("expectancy", "stressed_expectancy", "max_dd_r"))
        verdict = FAILED if hold_reasons else CERTIFIED
        entry.update(status=verdict, holdout=_summary(hm), reasons=[f"{c}: {d}" for c, d in hold_reasons],
                     repeat=bool(first) and key in repeat)
        records.append({"family": key[0], "side": key[1], "market_regime": key[2], "layer": key[3],
                        "config_version": config_version, "verdict": verdict, "evaluated_at": stamp,
                        "repeat": bool(first) and key in repeat, "holdout_sessions": list(cell_hold),
                        "dev": {**entry["development"], "certify_exit": judged_exit,
                                "sessions_range": [dev[0], dev[-1]] if dev else None,
                                "fdr_q": q, "trials": cumulative_trials, "fdr_trials": len(p_values)},
                        "holdout": {**entry["holdout"],
                                    "sessions_range": [cell_hold[0], cell_hold[-1]] if cell_hold else None,
                                    "sessions_used": len(cell_hold), "spent_before": len(used),
                                    "reasons": entry["reasons"]}})
    trial_rows = [{"evaluated_at": stamp, "config_version": config_version,
                   "family": row["family"], "side": row["side"], "market_regime": row["market_regime"],
                   "layer": row["layer"], "status": row["status"], "trial_number": int(prior_trials) + index + 1,
                   "family_trials": ((row.get("development") or {}).get("dsr_family") or {}).get("trials"),
                   "development": row.get("development"),
                   "month_r": dev_months.get((row["family"], row["side"], row["market_regime"], row["layer"]))}
                  for index, row in enumerate(trial_results)]
    groups = (validation.get("backtest_gate") or {}).get("pbo_max_groups")
    pbo = (_pbo(list(prior_trial_months or []) + [r["month_r"] for r in trial_rows], int(groups),
                sorted({s[:7] for s in dev})) if groups else
           {"state": "UNAVAILABLE", "reason": "validation.yaml backtest_gate.pbo_max_groups is not set"})
    return {"records": records, "cells": results, "trials": cumulative_trials, "fdr_trials": len(p_values),
            "prior_trials": int(prior_trials), "run_trials": len(trial_results),
            "trial_sharpe_variance": sharpe_variance, "trial_sharpes": len(sharpes),
            "trial_ledger": trial_rows, "pbo": pbo, "dsr_families": dsr_families(results), "dsr_min": threshold,
            "split_rule": split_result["rule"], "certify_exit": judged_exit,
            "embargo_sessions": split_result["embargo_sessions"],
            "development": {"from": dev[0] if dev else None, "to": dev[-1] if dev else None, "sessions": len(dev)},
            "embargo": {"from": gap[0] if gap else None, "to": gap[-1] if gap else None, "sessions": len(gap)},
            "holdout": {"from": hold[0] if hold else None, "to": hold[-1] if hold else None, "sessions": len(hold)}}


def _dsr(series: list[float] | None, trials: int, variance: float | None, counted: int) -> dict:
    """The Deflated Sharpe Ratio block of one development cell (report only; it gates nothing)."""
    if variance is None:
        return {"state": "UNAVAILABLE", "trials": trials,
                "reason": f"needs the Sharpe ratio of at least 2 trials to estimate their variance ({counted} known)"}
    if not series:
        return {"state": "UNAVAILABLE", "trials": trials, "reason": "no per-session R series (a trade lacks its risk)"}
    out = deflated_sharpe_from_returns(series, trials, variance)
    return {**out, "unit": "per-session mean R", "basis": "development sessions", "note": "report only: never a gate"}


def track_record(trades: list[dict], bt_config: dict, gate: dict, library: dict, months: int,
                 holdout_fraction: float, calibration: list[str], min_train: int) -> dict:
    """The gate's own as-of track record: for each of the last ``months`` months, the cells as of that month's first
    session (no later trade can count) decide every trade of the month with the live ``evaluate``; the report sums
    net rupees of ELIGIBLE vs HOLD trades. Certification and the S1 direction filter are NOT replayed (trades carry
    no S1 state; certification would be circular), so this measures the cell thresholds and regime eligibility only.
    Deterministic: the bootstrap is seeded per cell. T-2421: gate_cells and the tallied trades both judge the
    certified exit (stats.judged_rows)."""
    from backtest.core.live_verdict import evaluate, subject
    lib = copy.deepcopy(library)
    for fam in (lib.get("families") or {}).values():
        fam.pop("direction_filter", None)
    gate_cache = bt_config.get("gate_cache") or {}
    peer_cfg = gate_cache.get("peer") or {}
    config = {"gate": {**gate, "mode": "advisory"}, "library": lib, "peer": peer_cfg,
              "ci_level": (gate_cache.get("bootstrap") or {}).get("ci_level")}
    sessions = sorted({t["session"] for t in trades})
    by_month: dict[str, list[str]] = defaultdict(list)
    for s in sessions:
        by_month[s[:7]].append(s)
    chosen = sorted(by_month)[-int(months):] if months else []
    tally = {v: {"n": 0, "net_rupees": 0.0} for v in ("ELIGIBLE", "HOLD")}
    judged = judged_rows(trades)
    codes: dict[str, int] = defaultdict(int)
    per_month = []
    for month in chosen:
        as_of = by_month[month][0]
        result = gate_cells(trades, bt_config, as_of=as_of, holdout_fraction=holdout_fraction,
                            calibration=calibration, min_train=min_train)
        index = {(c["symbol"], c["family"], c["side"], c["regime_key"], c["layer"]): c for c in result["cells"]}
        row = {"month": month, "as_of": as_of, "ELIGIBLE": {"n": 0, "net_rupees": 0.0}, "HOLD": {"n": 0, "net_rupees": 0.0}}
        for t in judged:
            if t["session"][:7] != month or t.get("outcome") not in LABELLED or t.get("net_rupees") is None:
                continue
            lay = layer_key(t)
            kind = kind_of(lay)
            if (gate.get("layers") or {}).get(kind) != lay:
                continue
            idea = {"kind": kind, "symbol": t["symbol"], "side": t["side"], "family": t["family"],
                    "contract": {"underlying": t["symbol"], "option_type": t["side"]} if kind == "OPTION" else None}
            who = subject(idea)
            key = f"{t.get('market_trend')}|{t.get('market_vol')}|{t.get('alignment')}"
            peer, peer_kind, peer_name = None, None, None
            sector = index.get((f"SECTOR:{t.get('sector')}", t["family"], t["side"], key, lay))
            if t.get("sector") and sector and int(sector.get("symbols") or 0) >= int(peer_cfg.get("min_peers", 0)):
                peer, peer_kind, peer_name = sector, "sector", t["sector"]
            elif t.get("vol_bucket"):
                peer = index.get((f"BUCKET:{t['vol_bucket']}", t["family"], t["side"], key, lay))
                peer_kind, peer_name = "bucket", t["vol_bucket"]
            bundle = {"status": "OK", "run": {"config_version": "TRACK", "run_id": f"track-{month}"},
                      "live_config_version": "TRACK", "covered_through": "0000-00-00", "age_sessions": 0,
                      "own": index.get((who["symbol"], t["family"], t["side"], key, lay)), "peer": peer,
                      "peer_kind": peer_kind, "peer_name": peer_name,
                      "real_option": index.get((who["symbol"], t["family"], t["side"], key,
                                                 gate.get("real_option_layer"))),
                      # certification (and so its T-1152 owner approval) is not replayed: see the note
                      "certification": {"verdict": CERTIFIED, "approval_ref": "TRACK_RECORD_NOT_REPLAYED"}}
            regime = {"session": t["session"], "market_trend": t.get("market_trend"), "market_vol": t.get("market_vol"),
                      "alignment": t.get("alignment"), "codes": []}
            verdict = evaluate(idea, {"event_id": None, "type": "TRACK"}, regime, bundle, config)
            v = "ELIGIBLE" if verdict["verdict"] == "ELIGIBLE" else "HOLD"
            for target in (tally[v], row[v]):
                target["n"] += 1
                target["net_rupees"] = round(target["net_rupees"] + float(t["net_rupees"]), 2)
            codes[verdict["code"]] += 1
        per_month.append(row)
    for v in tally.values():
        v["expectancy"] = round(v["net_rupees"] / v["n"], 2) if v["n"] else None
    return {"months": per_month, "total": tally, "codes": dict(sorted(codes.items())),
            "note": "as-of cells per month; certification and the S1 direction filter not replayed"}


def approval_state(cert: dict | None) -> str | None:
    """T-1152: APPROVED (CERTIFIED with an owner approval reference), CERTIFIED_NOT_APPROVED, or None."""
    if not cert or cert.get("verdict") != CERTIFIED:
        return None
    return "APPROVED" if cert.get("approval_ref") else "CERTIFIED_NOT_APPROVED"


def cell_report(store, version: str, gate: dict, library: dict) -> list[dict]:
    """UNIVERSE cells of the deciding layers with a threshold verdict and their certification status."""
    from backtest.core import gate_store
    from backtest.core.gate_rules import layer_type, screen_only, threshold_reasons
    layers = set((gate.get("layers") or {}).values())
    threshold = dsr_threshold()
    out = []
    for c in store.cells(version):
        if c["scope"] != "UNIVERSE" or c["layer"] not in layers:
            continue
        cert = store.certification(c["family"], c["side"], ALL_MARKETS, c["layer"], version)
        reasons = threshold_reasons(c, gate, int(gate["min_trades"]))
        if screen_only(c["layer"]):     # T-497: modelled cells can only hold, even with an older CERTIFIED record
            reasons.append(("MODELLED_SCREEN_ONLY", "modelled evidence may only hold"))
        out.append({"family": c["family"], "side": c["side"], "regime_key": c["regime_key"], "layer": c["layer"],
                    "evidence": layer_type(c["layer"]),
                    "n": c["n"], "expectancy": c.get("expectancy"), "ci_low": c.get("ci_low"),
                    "family_status": gate_store.family_status(library, c["family"]),   # T-3567
                    "thresholds": "PASS" if not reasons else "HOLD", "reasons": [r[0] for r in reasons],
                    "certification": cert["verdict"] if cert else None,
                    # T-1152: APPROVED / CERTIFIED_NOT_APPROVED (only a CERTIFIED cell can be approved)
                    "approval": approval_state(cert), "approval_ref": (cert or {}).get("approval_ref"),
                    # T-4127: the cell's DSR from its stored moments against its family's gate-cache trials
                    "dsr_family": dsr_block(c, int(c.get("family_trials") or 0), None, threshold)})
    return out


def run(root: Path, certify_cells: bool = True, repeat: set | None = None) -> dict:
    """Certify pending cells (unless report only), then build the report; writes gate_report.json under the root."""
    import logging

    from shared.observability.client import configure
    from shared.contracts.risk_rules import load_config as risk_config
    from backtest.core import gate_store
    from backtest.core.engine import read_trades

    telemetry = configure("BACKTEST")
    try:
        bt = load_config()
        risk, _ = risk_config()
        gate = risk.get("backtest_gate") or {}
        validation = load_validation()
        vgate = validation.get("backtest_gate") or {}
        library = gate_store.load_strategies()
        version = gate_store.gate_config_version()
        store = gate_store.GateStore(gate_store.store_path(root, bt))
        store.initialize()
        latest = store.latest_run("COMPLETE")
        trades = read_trades(root / (bt.get("data") or {}).get("trades_file", "backtest/trades.jsonl"))
        logging.getLogger("backtest.core").info("backtest_gate_certify_started", extra={   # T-1188: start + end
            "log_event": "backtest_gate_certify_started",
            "log_fields": {"config_version": version, "trades": len(trades), "certify": bool(certify_cells)}})
        report: dict[str, Any] = {"generated_at": datetime.now(timezone.utc).isoformat(), "config_version": version,
                                  "implementation_version": gate_store.implementation_version(),
                                  "cache_run": latest, "thresholds": "UNCALIBRATED", "mode": gate.get("mode")}
        if not latest or latest.get("config_version") != version:
            report["certification"] = {"status": "SKIPPED", "reason": "latest gate run is missing or for another "
                                       f"config version ({(latest or {}).get('config_version')} vs {version})"}
        elif certify_cells:
            trial_path = trial_ledger.ledger_path(root)
            prior = trial_ledger.all_trials(trial_path)     # T-1585: certification + user + study trials, one count
            result = certify(trades, gate, bt.get("gate_cache") or {}, validation, library, version,
                             lambda key: store.first_certification(*key), repeat, prior_trials=len(prior),
                             spent=lambda key, sessions: store.spent_holdout(*key, sessions),
                             prior_trial_sharpes=[s for s in (trial_sharpe(r.get("development")) for r in prior)
                                                  if s is not None],
                             prior_trial_months=[r.get("month_r") for r in prior],
                             prior_family=family_trial_stats(prior), family_cells=store.family_trials(version))
            for record in result["records"]:
                store.record_certification(record)
            trial_ledger.append_jsonl(root / vgate.get("certification_ledger", "backtest/certifications.jsonl"),
                                      result["records"])
            trial_ledger.append_jsonl(trial_path, result["trial_ledger"])
            report["certification"] = {k: v for k, v in result.items() if k != "records"}
            report["certification"]["recorded"] = len(result["records"])
            report["certification"]["trial_budget"] = trial_ledger.budget(
                prior + result["trial_ledger"], vgate.get("trial_budget_per_family_year"))
        # T-4129: every family at fixed-fraction risk, Kelly information only (0 without a proven edge); refuses martingale
        from backtest.core import sizing
        report["sizing"] = sizing.family_sizing(trades, bt, (report.get("certification") or {}).get("dsr_families"))
        split = validation.get("split") or {}
        report["cells"] = cell_report(store, version, gate, library)
        report["track_record"] = track_record(trades, bt, gate, library, int(vgate.get("track_record_months", 0)),
                                              float(split["holdout_fraction"]), calibration_sessions(validation),
                                              int(split.get("walk_forward_min_train", 10)))
        out = root / vgate.get("report_file", "backtest/gate_report.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8", newline="\n")
        tmp.replace(out)
        logging.getLogger("backtest.core").info("backtest_gate_certify", extra={
            "log_event": "backtest_gate_certify",
            "log_fields": {"config_version": version, "recorded": (report.get("certification") or {}).get("recorded"),
                              "status": (report.get("certification") or {}).get("status", "DONE")}})
        report["report_file"] = str(out)
        return report
    finally:
        telemetry.close()


def format_report(report: dict) -> str:
    lines = [f"backtest gate report (config_version {report['config_version']}, mode {report.get('mode')}, "
             f"thresholds UNCALIBRATED) -> {report.get('report_file')}"]
    cert = report.get("certification") or {}
    if cert.get("status") == "SKIPPED":
        lines.append(f"  certification skipped: {cert['reason']}")
    elif cert:
        lines.append(f"  certification: {cert.get('recorded', 0)} recorded; cumulative trials {cert.get('trials')} "
                     f"across runs (this run {cert.get('run_trials')}, FDR over {cert.get('fdr_trials')} cells)")
        pbo = cert.get("pbo") or {}
        lines.append(f"  overfitting check (PBO, report only): {pbo.get('pbo')} over {pbo.get('trials')} trials, "
                     f"{pbo.get('splits')} splits" if pbo.get("state") == "OK"
                     else f"  overfitting check (PBO, report only): unavailable ({pbo.get('reason')})")
        over = (cert.get("trial_budget") or {}).get("over_budget") or []
        if over:
            lines.append("  WARNING trial budget exceeded (warning only): " + ", ".join(
                f"{c['family']} {c['year']} {c['trials']}/{c['budget']}" for c in over))
        lines.append(f"  deflated Sharpe by family (report only, never a gate; below {cert.get('dsr_min')} = "
                     f"{DSR_NO_EDGE}; Bailey and Lopez de Prado 2014):")
        for f in cert.get("dsr_families") or []:
            lines.append(f"    {f['family']:<19} {f['side']:<4} {f['layer']:<17} DSR {f.get('dsr')} "
                         f"(SR/session {f.get('sharpe')}, expected max SR {f.get('sr0')}, T {f.get('observations')}, "
                         f"skew {f.get('skew')}, kurtosis {f.get('kurtosis')}, N {f.get('trials')}) -> {f['grade']}"
                         + (f" ({f['reason']})" if f.get("reason") else ""))
        for c in cert.get("cells") or []:
            lines.append(f"    {c['family']:<19} {c['side']:<4} {c['market_regime']:<22} {c['layer']:<17} {c['status']}"
                         + (f"  ({'; '.join(c.get('reasons') or [])})" if c.get("reasons") else ""))
    eligible = [c for c in report.get("cells") or [] if c["thresholds"] == "PASS" and c["certification"] == CERTIFIED
                and c.get("approval") == "APPROVED" and c["family_status"] == "PUBLISHED_PRIOR"]
    lines.append(f"  universe cells: {len(report.get('cells') or [])}, policy-eligible (thresholds + certified + owner approved) {len(eligible)}; policy status only, not evidence of strategy edge")
    for c in report.get("cells") or []:
        lines.append(f"    {c['family']:<19} {c['side']:<4} {c['regime_key']:<33} n={c['n']:<5} "
                     f"{c['thresholds']:<4} cert {c['certification'] or '-':<9} "
                     f"DSR {(c.get('dsr_family') or {}).get('dsr', '-')} {(c.get('dsr_family') or {}).get('grade', '')} "
                     f"{','.join(c['reasons'])}")
    if report.get("sizing"):
        from backtest.core.sizing import format_lines
        lines += format_lines(report["sizing"])
    tr = report.get("track_record") or {}
    total = tr.get("total") or {}
    lines.append(f"  as-of track record ({len(tr.get('months') or [])} months): "
                 + ", ".join(f"{k} n {v['n']} net {v['net_rupees']:,.0f} exp {v['expectancy']}" for k, v in total.items()))
    return "\n".join(lines)


def approve(root: Path, bt: dict, cell: list[str], ref: str | None, layers: dict) -> int:
    """T-1152 manual owner action: attach ``ref`` to the CERTIFIED certification(s) of one family x side (T-1584: all
    market types) for the live config version (each deciding layer that is CERTIFIED). Appends an audit line to the
    certification ledger. Never run by any job."""
    from backtest.core import gate_store
    if len(cell) != 2 or not (ref or "").strip():
        print("usage: certify approve FAMILY SIDE --ref REFERENCE", file=sys.stderr)
        return 2
    version = gate_store.gate_config_version()
    store = gate_store.GateStore(gate_store.store_path(root, bt))
    store.initialize()
    done, errors = [], []
    for lay in sorted(set(layers.values())):
        try:
            done.append(store.record_approval(*cell, ALL_MARKETS, lay, version, ref))
        except ValueError as exc:
            errors.append(f"{lay}: {exc}")
    if done:
        trial_ledger.append_jsonl(root / ((load_validation().get("backtest_gate") or {}).get(
            "certification_ledger", "backtest/certifications.jsonl")),
            [{"event": "OWNER_APPROVAL", "family": r["family"], "side": r["side"], "market_regime": r["market_regime"],
              "layer": r["layer"], "config_version": version, "approval_ref": r["approval_ref"],
              "approved_at": r["approved_at"]} for r in done])
    for r in done:
        print(f"approved {r['family']} {r['side']} {r['market_regime']} {r['layer']} config {version}: {r['approval_ref']}")
    for e in errors:
        print(f"not approved {e}", file=sys.stderr)
    return 0 if done else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="certify", choices=["certify", "report", "approve"])
    parser.add_argument("cell", nargs="*", metavar="FAMILY SIDE",
                        help="approve only: the CERTIFIED cell the owner approves")
    parser.add_argument("--ref", help="approve only: the owner's approval reference (T-1152, manual)")
    parser.add_argument("--repeat", nargs=2, action="append", metavar=("FAMILY", "SIDE"),
                        help="explicitly re-evaluate a recorded cell's holdout (recorded as a repeat; never replaces "
                             "the first result)")
    args = parser.parse_args(argv)
    bt = load_config()
    root = data_root(bt)
    if root is None or not root.is_dir():
        print("no replay data root found (config/backtest.yaml data.roots or MIA_BACKTEST_DATA_DIR)", file=sys.stderr)
        return 2
    from shared.contracts.risk_rules import load_config as risk_config
    layers = ((risk_config()[0].get("backtest_gate") or {}).get("layers") or {})
    if args.command == "approve":
        return approve(root, bt, args.cell, args.ref, layers)
    repeat = {(f, s, ALL_MARKETS, lay) for f, s in (args.repeat or []) for lay in layers.values()}
    report = run(root, certify_cells=args.command == "certify", repeat=repeat)
    # T-3647: the owner's log is a short summary in words; the per-cell table goes to the detail file
    from backtest.core import run_report
    for line in run_report.certify_lines(report, run_report.write_certify_detail(report, format_report(report))):
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
