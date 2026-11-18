"""Precomputed backtest statistics (T-190), written as one small JSON file under the replay data root.

Groups: per (symbol, family, side), per (family, side) across the universe, and per (family, side, NIFTY daily
trend). Each group is reported per data layer + interval ("REAL_OPTION|minute", "MODELLED|5minute", ...), never
pooled across layers, and split chronologically on ONE calendar shared by all layers (T-219, F9-3): the most recent
``split.holdout_fraction`` of all sessions (config/validation.yaml) is the holdout, reported separately and never
used for tuning, so a session is development in every layer or holdout in every layer. Sessions listed in
``split.calibration_sessions`` (already looked at) are in neither set (T-2349); see backtest/splits.py.

T-225 adds :func:`gate_cells`: regime-matched cells for the backtest gate cache (gate_store.py), per (symbol or peer
group, family, side, regime key, layer) over development sessions, strictly as of a decision date, with a seeded
session-clustered bootstrap interval, expectancy at stressed slippage, month walk-forward folds and peer shrinkage.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
from statistics import mean, median, stdev
from typing import Iterable

from backtest import baseline
from backtest.core import STORED_DAILY_SURVIVORS, load_config, one_premium_basis
from backtest.outcomes import MANAGED_EXIT
from option_charges import load_costs
from backtest.splits import (SPLIT_RULE, calibration_sessions, embargo_sessions, embargoed_split, horizon_embargo,
                               load_validation, walk_forward, widen_embargo)

SCHEMA = 1
LABELLED = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}


def current_fingerprint(config: dict | None = None) -> str:
    """Fingerprint the current backtest, costs, validation, labelling and split rule inputs."""
    config = config or load_config()
    costs = load_costs()
    validation = load_validation()
    payload = {"backtest": config.get("config_version"), "costs": costs.get("config_version"),
               "split": validation["split"], "labelling": validation["labelling"], "rule": SPLIT_RULE}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(canonical.encode("utf-8")).hexdigest()[:12]


def layer_key(trade: dict) -> str:
    return f"{trade['layer']}|{trade['interval']}"


def group_key(trade: dict) -> str:
    return f"{trade['family']}|{trade['side']}"


def horizon_closed(trade: dict) -> bool:
    """T-1596: the trade's whole labelling horizon (its real holding period, T-1581) lies inside the data. A trade
    cut short by the end of the data is only marked at the last close: it is still open and never counts towards a
    verdict figure. The one rule for the summaries (:func:`summarise`) and the gate cells (:func:`known_as_of`)."""
    return bool(trade.get("horizon_complete", True))


def day_rupees(trade: dict) -> list[tuple[str, float]]:
    """T-4126: a trade's net P&L by the session it is marked or exited (engine.daily_pnl, the row's ``daily_pnl``); a row
    written before it (no ``daily_pnl``) books its net on its ``exit_session``, else on its entry session."""
    days = trade.get("daily_pnl")
    if days:
        return [(str(d["session"]), float(d["rupees"])) for d in days]
    return [(str(trade.get("exit_session") or trade["session"]), float(trade["net_rupees"]))]


def summarise(rows: Iterable[dict]) -> dict:
    """Verdict figures over the labelled trades whose horizon closed; ``still_open`` counts labelled trades whose
    holding window has not closed yet (shown separately, never in n, rates, rupees or drawdown)."""
    rows = sorted(rows, key=lambda r: r["entry_at"])
    scored = [r for r in rows if r.get("outcome") in LABELLED and r.get("net_rupees") is not None]
    labelled = [r for r in scored if horizon_closed(r)]
    out = {"n": len(labelled), "still_open": len(scored) - len(labelled), "no_data": len(rows) - len(scored)}
    if not labelled:
        return out
    nets = [float(r["net_rupees"]) for r in labelled]
    wins = sum(r["outcome"] == "T1_BEFORE_STOP" for r in labelled)
    stops = sum(r["outcome"] == "STOP_FIRST" for r in labelled)
    days: dict[str, float] = defaultdict(float)
    for r in labelled:
        for day, rupees in day_rupees(r):   # T-4126: the day it is marked or exited, never all on the entry day
            days[day] += rupees
    peak = equity = drawdown = 0.0
    for value in nets:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    times = [float(r["time_to_t1_minutes"]) for r in labelled if r.get("time_to_t1_minutes") is not None]
    worst = min(labelled, key=lambda r: float(r["net_rupees"]))
    sessions = sorted({r["session"] for r in labelled})
    out.update({
        "t1_before_stop": wins, "stop_first": stops, "neither": len(labelled) - wins - stops,
        "t1_rate": round(wins / len(labelled), 4),
        "expectancy_rupees": round(sum(nets) / len(nets), 2), "total_rupees": round(sum(nets), 2),
        "worst_trade_rupees": round(float(worst["net_rupees"]), 2),
        "worst_trade": {"session": worst["session"], "contract": worst.get("contract"), "outcome": worst["outcome"]},
        "worst_day_rupees": round(min(days.values()), 2), "worst_day": min(days, key=days.get),
        "max_drawdown_rupees": round(drawdown, 2),
        "avg_time_to_t1_minutes": round(sum(times) / len(times), 1) if times else None,
        "ambiguous_bars": sum(bool(r.get("ambiguous")) for r in labelled),
        # T-293: additive reporting block (n, no-skill and break-even rates, interval); see backtest/baseline.py
        "baseline": baseline.block_from_trades(labelled, expectancy=False),
        "from": sessions[0], "to": sessions[-1], "sessions": len(sessions)})
    return out


def _split(rows: list[dict], sessions_dev: set[str], sessions_hold: set[str]) -> dict:
    return {"development": summarise(r for r in rows if r["session"] in sessions_dev),
            "holdout": summarise(r for r in rows if r["session"] in sessions_hold)}


def build(trades: list[dict], config: dict, meta: dict | None = None, holdout_fraction: float | None = None,
          calibration: list[str] | None = None) -> dict:
    validation = load_validation()
    if holdout_fraction is None:
        holdout_fraction = float(validation["split"]["holdout_fraction"])
    if calibration is None:
        calibration = calibration_sessions(validation)
    embargo = embargo_sessions(validation)
    by_layer: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        by_layer[layer_key(t)].append(t)
    # one global calendar split (F9-3): never per layer, so no layer's development is another layer's holdout
    split_result = embargoed_split(sorted({t["session"] for t in trades}), holdout_fraction, calibration, embargo)
    all_dev, all_gap, all_hold = (split_result["development"], split_result["embargo"], split_result["holdout"])
    layers, symbols, universe, regime = {}, defaultdict(dict), defaultdict(dict), defaultdict(dict)
    policy_universe: dict[str, dict] = defaultdict(dict)
    policy_regime: dict[tuple, dict] = defaultdict(dict)
    for key, rows in sorted(by_layer.items()):
        # T-1581: the layer's gap is at least its longest labelling horizon (the stock layer holds up to 10 sessions)
        layer_split = widen_embargo(split_result, horizon_embargo(rows, validation))
        all_dev_set, all_gap_set, all_hold_set = (set(layer_split["development"]), set(layer_split["embargo"]),
                                                  set(layer_split["holdout"]))
        present = sorted({r["session"] for r in rows})
        dev = [s for s in present if s in all_dev_set]
        gap = [s for s in present if s in all_gap_set]
        hold = [s for s in present if s in all_hold_set]
        dev_set, hold_set = set(dev), set(hold)
        layers[key] = {"trades": len(rows), "premium_basis": one_premium_basis(rows),   # T-3449: never two bases
                       "sessions": len(dev) + len(gap) + len(hold),
                       "embargo_sessions": layer_split["embargo_sessions"],
                       "development": {"from": dev[0] if dev else None, "to": dev[-1] if dev else None,
                                       "sessions": len(dev)},
                       "embargo": {"from": gap[0] if gap else None, "to": gap[-1] if gap else None,
                                   "sessions": len(gap)},
                       "holdout": {"from": hold[0] if hold else None, "to": hold[-1] if hold else None,
                                   "sessions": len(hold)}}
        groups: dict[tuple, list[dict]] = defaultdict(list)
        fam: dict[str, list[dict]] = defaultdict(list)
        reg: dict[tuple, list[dict]] = defaultdict(list)
        for r in rows:
            groups[(r["symbol"], group_key(r))].append(r)
            fam[group_key(r)].append(r)
            if r.get("regime"):
                reg[(group_key(r), r["regime"])].append(r)
        for (symbol, g), items in groups.items():
            symbols[symbol].setdefault(g, {})[key] = _split(items, dev_set, hold_set)
        for g, items in fam.items():
            universe[g][key] = _split(items, dev_set, hold_set)
        for (g, label), items in reg.items():
            regime[g].setdefault(label, {})[key] = _split(items, dev_set, hold_set)
        # T-2346: the managed exit (the exit the trader is shown) in its own cells, same split and groups
        for r in rows:
            managed = policy_row(r, MANAGED_EXIT)
            if managed is None:
                continue
            policy_universe[group_key(r)].setdefault(key, []).append(managed)
            if r.get("regime"):
                policy_regime[(group_key(r), r["regime"])].setdefault(key, []).append(managed)
        for store in (policy_universe, policy_regime):
            for cell in store.values():
                if key in cell and isinstance(cell[key], list):
                    cell[key] = _split(cell[key], dev_set, hold_set)
    return {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(),
            "config_version": config.get("config_version"), "holdout_fraction": holdout_fraction,
            "evidence_fingerprint": current_fingerprint(config),
            "split": {"scope": "global_calendar", "rule": split_result["rule"],
                      "calibration_sessions": split_result["calibration_sessions"],
                      "embargo_sessions": split_result["embargo_sessions"],
                      "development": {"from": all_dev[0] if all_dev else None, "to": all_dev[-1] if all_dev else None,
                                      "sessions": len(all_dev)},
                      "embargo": {"from": all_gap[0] if all_gap else None, "to": all_gap[-1] if all_gap else None,
                                  "sessions": len(all_gap)},
                      "holdout": {"from": all_hold[0] if all_hold else None, "to": all_hold[-1] if all_hold else None,
                                  "sessions": len(all_hold)}},
            **(meta or {}), "layers": layers, "universe": dict(universe), "regime": dict(regime),
            "symbols": dict(symbols),
            # T-2346: {policy: {"universe": {family|side: {layer: split}}, "regime": {family|side: {regime: {layer:
            # split}}}}}; T-2421: the gate and the certification judge ``certify_exit`` (managed_exit since 30 Oct);
            # the t1_or_stop cells above stay as information
            "certify_exit": certify_exit(validation),
            "exit_policies": {MANAGED_EXIT: {
                "universe": {g: dict(v) for g, v in sorted(policy_universe.items())},
                "regime": _nest(policy_regime)}}}


def policy_row(trade: dict, policy: str) -> dict | None:
    """T-2346: ``trade`` as scored under the exit ``policy`` (its own label block), or None when it has none."""
    label = trade.get(policy)
    if not isinstance(label, dict) or label.get("net_rupees") is None:
        return None
    return {**trade, "outcome": label["outcome"], "net_rupees": label["net_rupees"],
            "gross_rupees": label.get("gross_rupees"), "cost_rupees": label.get("cost_rupees"),
            "exit_reason": label.get("exit_reason")}


T1_OR_STOP = "t1_or_stop"
CERTIFY_EXITS = (T1_OR_STOP, MANAGED_EXIT)


def certify_exit(validation: dict | None = None) -> str:
    """T-2421 (owner 30 Oct 2026: certify what the card tells the trader to do): the exit the gate cells, the gate
    verdict and the certification judge, validation.yaml ``labelling.certify_exit``. ``managed_exit`` needs its label
    switched on (``labelling.managed_exit.enabled``), otherwise no trade could be judged: a ValueError, never a silent
    empty verdict."""
    labelling = (validation if validation is not None else load_validation()).get("labelling") or {}
    value = labelling.get("certify_exit", T1_OR_STOP)
    if value not in CERTIFY_EXITS:
        raise ValueError(f"labelling.certify_exit must be one of {CERTIFY_EXITS}, not {value!r}")
    if value == MANAGED_EXIT and not (labelling.get(MANAGED_EXIT) or {}).get("enabled"):
        raise ValueError("labelling.certify_exit is managed_exit but labelling.managed_exit.enabled is off")
    return value


def judged_rows(trades: Iterable[dict], validation: dict | None = None) -> list[dict]:
    """T-2421: ``trades`` as the gate and the certification judge them, the one switch for every verdict reader
    (:func:`gate_cells`, certify.certify, certify.track_record). Under ``managed_exit`` each trade carries its managed
    label (outcome, net / gross / cost rupees; :func:`policy_row`) and a trade without one (no plan exit that day, or
    entered after it) is left out; ``t1_or_stop`` returns the trades as labelled. Idempotent. The T1-or-stop cells of
    :func:`build` stay as information."""
    if certify_exit(validation) == T1_OR_STOP:
        return list(trades)
    return [row for row in (policy_row(t, MANAGED_EXIT) for t in trades) if row is not None]


def certifying_rows(trades: Iterable[dict]) -> list[dict]:
    """T-2756: the trades a gate cell or a certification may count. A STORED_DAILY_SURVIVORS trade comes from a universe
    that cannot see delisted stocks: evidence on the page with its label, never a count toward a verdict."""
    return [t for t in trades if t.get("universe_basis") != STORED_DAILY_SURVIVORS]


def evidence_basis_counts(trades: Iterable[dict]) -> dict[str, int]:
    """T-2756: trades per point-in-time basis (``universe_basis`` of a stock trade, else ``fo_membership_basis``).
    T-3806 review S7: also per lot basis, keyed ``lot:<lot_size_basis>`` (today's lot vs a printed or derived NSE lot)."""
    out: dict[str, int] = defaultdict(int)
    for t in trades:
        basis = t.get("universe_basis") or t.get("fo_membership_basis")
        if basis:
            out[str(basis)] += 1
        if t.get("lot_size_basis"):
            out[f"lot:{t['lot_size_basis']}"] += 1
    return dict(sorted(out.items()))


def _nest(cells: dict[tuple, dict]) -> dict:
    out: dict[str, dict] = defaultdict(dict)
    for (g, label), value in sorted(cells.items()):
        out[g][label] = dict(value)
    return dict(out)


def write(stats: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stats, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(path)


# ── T-225 gate cells ──────────────────────────────────────────────────────────────────────────────────────────

def known_as_of(trade: dict, as_of: date | str | None) -> bool:
    """A trade counts for a decision on ``as_of`` only when its whole labelling horizon closed strictly before that
    session (and the horizon was not cut short by the end of the data)."""
    if not horizon_closed(trade):
        return False
    if as_of is None:
        return True
    day = as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)[:10]
    return str(trade.get("horizon_end") or trade["session"]) < day


def bootstrap(rows: list[dict], samples: int, ci_level: float, seed: int, key: str) -> dict:
    """Session-clustered bootstrap of expectancy (mean net rupees per trade): whole sessions are resampled, so
    trades of one session stay together. Seeded by ``seed`` and the cell key, so a cell's interval is reproducible
    whatever order the cells are computed in. ``p_value`` = share of resampled means <= 0 (one-sided)."""
    import numpy as np

    from backtest.quant.resample import clusters_of, indices
    from backtest.quant.rng import keyed_seed

    sums, counts, _ = clusters_of([r["net_rupees"] for r in rows], [r["session"] for r in rows])
    idx = indices(len(sums), int(samples), keyed_seed(seed, key))
    means = sums[idx].sum(axis=1) / counts[idx].sum(axis=1)
    alpha = (1.0 - float(ci_level)) / 2.0
    low, high = np.quantile(means, [alpha, 1.0 - alpha])
    return {"ci_low": round(float(low), 2), "ci_high": round(float(high), 2),
            "p_value": round(float((means <= 0).mean()), 4)}


def month_folds(dev_sessions: list[str], min_train: int, embargo: int | None = None) -> list[str]:
    """Whole test months after the shared embargoed expanding-window fold's first eligible test session."""
    ordered = sorted(dev_sessions)
    folds = walk_forward(ordered, min_train, step=1, exclude_holdout=False, embargo=embargo)
    eligible = {session for _, test in folds for session in test}
    by_month: dict[str, set[str]] = defaultdict(set)
    for session in ordered:
        by_month[session[:7]].add(session)
    # Cell metrics select rows by month, so a partially eligible first month would mix training/gap rows into
    # the test statistic. Only keep months whose every development session is an embargoed-fold test session.
    return sorted(month for month, sessions in by_month.items() if sessions and sessions <= eligible)


SESSION_MOMENT_KEYS = ("sr_session", "sr_n", "sr_skew", "sr_kurtosis")


def session_pnl_moments(session_r: dict[str, list[float]]) -> dict:
    """T-4127: the Deflated Sharpe inputs of one trial, on its session-level P&L: each session's summed R (net rupees /
    the trade's own initial risk), sessions with a trade only. ``sr_session`` = mean / sd (ddof 1) per session,
    ``sr_n`` sessions, ``sr_skew`` and ``sr_kurtosis`` (raw, non-excess) as strategy_lab.stats.return_moments. The
    figures are None (``sr_n`` still counted) with fewer than 3 sessions, no spread or a trade without its risk."""
    from strategy_lab.stats import return_moments
    pnl = [sum(session_r[s]) for s in sorted(session_r)]
    got = return_moments(pnl)
    if got is None:
        return {"sr_session": None, "sr_n": len(pnl), "sr_skew": None, "sr_kurtosis": None}
    return {"sr_session": round(got["sharpe"], 6), "sr_n": got["n"], "sr_skew": round(got["skew"], 6),
            "sr_kurtosis": round(got["kurtosis"], 6)}


def cell_metrics(rows: list[dict], gate: dict, key: str, folds: list[str]) -> dict:
    """Statistics of one cell (labelled trades only)."""
    rows = sorted((r for r in rows if r.get("outcome") in LABELLED and r.get("net_rupees") is not None),
                  key=lambda r: r["entry_at"])
    out: dict = {"n": len(rows)}
    if not rows:
        return out
    nets = [float(r["net_rupees"]) for r in rows]
    equity = peak = drawdown = 0.0
    for value in nets:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    sessions = sorted({r["session"] for r in rows})
    # Cluster by session and normalize each trade by its initial rupee risk. A session contributes
    # one observation regardless of how many alerts it generated, avoiding false precision from
    # correlated intraday trades.
    session_r: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        risk = row.get("risk_rupees")
        if risk is None or float(risk) <= 0:
            session_r = {}
            break
        session_r[row["session"]].append(float(row["net_rupees"]) / float(risk))
    if session_r and len(session_r) >= 2:
        session_means = [mean(session_r[session]) for session in sorted(session_r)]
        deviation = stdev(session_means)
        out["t_stat_sessions"] = len(session_means)
        out["t_stat"] = round(mean(session_means) / (deviation / (len(session_means) ** 0.5)), 4) if deviation else None
    else:
        out["t_stat_sessions"] = len(session_r)
        out["t_stat"] = None
    out.update(session_pnl_moments(session_r))
    # T-878: the gate's drawdown is measured in R, each trade's own initial risk (net_rupees / risk_rupees), on the
    # cumulative R of the trades in entry order. Any trade without a positive risk -> None (same rule as t_stat), so
    # the gate's max_dd_r check reports MISSING_STAT and holds. max_dd (rupees) stays as information only.
    out["max_dd_r"] = None
    if all(r.get("risk_rupees") is not None and float(r["risk_rupees"]) > 0 for r in rows):
        equity_r = peak_r = drawdown_r = 0.0
        for r in rows:
            equity_r += float(r["net_rupees"]) / float(r["risk_rupees"])
            peak_r = max(peak_r, equity_r)
            drawdown_r = max(drawdown_r, peak_r - equity_r)
        out["max_dd_r"] = round(drawdown_r, 4)
    out.update({"t1_rate": round(sum(r["outcome"] == "T1_BEFORE_STOP" for r in rows) / len(rows), 4),
                "expectancy": round(sum(nets) / len(nets), 2), "max_dd": round(drawdown, 2),
                "from_session": sessions[0], "to_session": sessions[-1], "sessions": len(sessions),
                "symbols": len({r["symbol"] for r in rows})})
    k = float(gate.get("cost_stress_multiplier", 1.0))
    if all(r.get("slippage_rupees") is not None for r in rows):
        out["stressed_expectancy"] = round(
            sum(float(r["net_rupees"]) - (k - 1.0) * float(r["slippage_rupees"]) for r in rows) / len(rows), 2)
    # Cost-adjusted break-even T1 rate from the medians (in units of initial risk R): p = (1 + c) / (1 + rr).
    rr = [float(r["reward_rupees"]) / float(r["risk_rupees"]) for r in rows
          if r.get("risk_rupees") and r.get("reward_rupees") is not None and float(r["risk_rupees"]) > 0]
    cr = [float(r["cost_rupees"]) / float(r["risk_rupees"]) for r in rows
          if r.get("risk_rupees") and r.get("cost_rupees") is not None and float(r["risk_rupees"]) > 0]
    if rr and cr:
        out["median_reward_risk"] = round(median(rr), 4)
        out["break_even_t1_rate"] = round(min(1.0, (1 + median(cr)) / (1 + median(rr))), 4)
    boot = gate.get("bootstrap") or {}
    if boot and len(rows) >= int(boot.get("min_trades", 1)):
        out.update(bootstrap(rows, int(boot["samples"]), float(boot["ci_level"]), int(boot["seed"]), key))
    by_month: dict[str, list[float]] = defaultdict(list)
    fold_set = set(folds)
    for r in rows:
        if r["session"][:7] in fold_set:
            by_month[r["session"][:7]].append(float(r["net_rupees"]))
    if by_month:
        out["wf_folds"] = len(by_month)
        out["wf_positive_share"] = round(sum(sum(v) / len(v) > 0 for v in by_month.values()) / len(by_month), 4)
    return out


def gate_cells(trades: list[dict], config: dict, as_of: date | str | None = None,
               holdout_fraction: float | None = None, calibration: list[str] | None = None,
               min_train: int | None = None) -> dict:
    """Regime-matched cells for the gate cache (T-225 Batch 1; the gate itself is Batch 2).

    Scopes: SYMBOL (the symbol's own trades), SECTOR:<industry>, BUCKET:<VOLn> and UNIVERSE (``*``) for each
    (family, side, regime_key, layer). Only development sessions of the one global calendar split (as
    :func:`build`) and only trades known as of ``as_of`` (:func:`known_as_of`) are used. SYMBOL cells carry the
    peer the gate would fall back to (sector with >= ``peer.min_peers`` symbols, else the volatility bucket) and
    the shrunk expectancy ``(n_own * own + k * peer) / (n_own + k)``."""
    gate = config.get("gate_cache") or {}
    validation = load_validation()
    if holdout_fraction is None:
        holdout_fraction = float(validation["split"]["holdout_fraction"])
    if calibration is None:
        calibration = calibration_sessions(validation)
    if min_train is None:
        min_train = int((validation.get("split") or {}).get("walk_forward_min_train", 10))
    embargo = embargo_sessions(validation)
    day = (as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)[:10]) if as_of is not None else None
    visible = [t for t in trades if day is None or t["session"] < day]
    split_result = embargoed_split(sorted({t["session"] for t in visible}), holdout_fraction, calibration, embargo)
    dev, gap, hold = split_result["development"], split_result["embargo"], split_result["holdout"]
    dev_set = set(dev) if gate.get("development_only", True) else set(dev) | set(hold)
    # T-2421: the split above is over every trade's session (as the information cells of build); the cells judge the
    # certified exit (judged_rows)
    rows = [t for t in certifying_rows(judged_rows(visible, validation))   # T-2756: survivors-only trades never count
            if t["session"] in dev_set and t.get("regime_key") and known_as_of(t, as_of)]
    layer_rows: dict[str, list[dict]] = defaultdict(list)
    for t in rows:
        layer_rows[layer_key(t)].append(t)
    # T-1581: each layer's walk-forward folds keep a gap of at least its longest labelling horizon
    folds_by_layer = {layer: month_folds(dev, min_train, horizon_embargo(items, validation))
                      for layer, items in layer_rows.items()}
    folds = month_folds(dev, min_train, embargo)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in rows:
        tail = (t["family"], t["side"], t["regime_key"], layer_key(t))
        groups[("SYMBOL", t["symbol"]) + tail].append(t)
        groups[("UNIVERSE", "*") + tail].append(t)
        if t.get("sector"):
            groups[("SECTOR", f"SECTOR:{t['sector']}") + tail].append(t)
        if t.get("vol_bucket"):
            groups[("BUCKET", f"BUCKET:{t['vol_bucket']}") + tail].append(t)
    metrics = {g: cell_metrics(items, gate, "|".join(g[1:]), folds_by_layer.get(g[-1], folds))
               for g, items in groups.items()}
    peer_cfg = gate.get("peer") or {}
    min_peers, k = int(peer_cfg.get("min_peers", 5)), float(peer_cfg.get("shrinkage_k", 30))
    cells = []
    for g, m in sorted(metrics.items()):
        scope, symbol, family, side, regime_key, layer = g
        cell = {"scope": scope, "symbol": symbol, "family": family, "side": side, "regime_key": regime_key,
                "layer": layer, **m}
        if scope == "SYMBOL" and m.get("n"):
            items = groups[g]
            latest = max(items, key=lambda r: r["entry_at"])
            peer = None
            sector = metrics.get(("SECTOR", f"SECTOR:{latest.get('sector')}", family, side, regime_key, layer))
            if latest.get("sector") and sector and sector.get("symbols", 0) >= min_peers:
                peer = ("sector", latest["sector"], sector)
            else:
                bucket = metrics.get(("BUCKET", f"BUCKET:{latest.get('vol_bucket')}", family, side, regime_key, layer))
                if latest.get("vol_bucket") and bucket and bucket.get("n"):
                    peer = ("bucket", latest["vol_bucket"], bucket)
            if peer:
                kind, name, pm = peer
                cell.update({"peer_source": f"PEER:{kind}={name} (n {pm['n']})", "peer_n": pm["n"],
                             "peer_expectancy": pm.get("expectancy"), "peer_ci_low": pm.get("ci_low"),
                             "shrunk_expectancy": round((m["n"] * m["expectancy"] + k * pm["expectancy"])
                                                        / (m["n"] + k), 2)})
        cells.append(cell)
    # T-4127: every cell carries the number of trials (SYMBOL cells, the run's ``trials`` unit) tried in its family
    per_family: dict[str, int] = defaultdict(int)
    for c in cells:
        if c["scope"] == "SYMBOL":
            per_family[c["family"]] += 1
    for c in cells:
        c["family_trials"] = per_family.get(c["family"], 0)
    return {"cells": cells, "trials": sum(1 for c in cells if c["scope"] == "SYMBOL"),
            "as_of": day, "folds": folds, "split_rule": split_result["rule"],
            "embargo_sessions": split_result["embargo_sessions"],
            "development": {"from": dev[0] if dev else None, "to": dev[-1] if dev else None, "sessions": len(dev)},
            "embargo": {"from": gap[0] if gap else None, "to": gap[-1] if gap else None, "sessions": len(gap)},
            "holdout_sessions": len(hold), "trades_used": len(rows), "certify_exit": certify_exit(validation)}
