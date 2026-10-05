"""Precomputed backtest statistics (T-190), written as one small JSON file under the replay data root.

Groups: per (symbol, family, side), per (family, side) across the universe, and per (family, side, NIFTY daily
trend). Each group is reported per data layer + interval ("REAL_OPTION|minute", "MODELLED|5minute", ...), never
pooled across layers, and split chronologically on ONE calendar shared by all layers (T-219, F9-3): the most recent
``split.holdout_fraction`` of all sessions (config/validation.yaml) is the holdout, reported separately and never
used for tuning, so a session is development in every layer or holdout in every layer. Sessions listed in
``split.calibration_sessions`` (already looked at) are never holdout; see replay_lab/splits.py.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from replay_lab.splits import calibration_sessions, chronological_split, load_validation

SCHEMA = 1


def layer_key(trade: dict) -> str:
    return f"{trade['layer']}|{trade['interval']}"


def group_key(trade: dict) -> str:
    return f"{trade['family']}|{trade['side']}"


def summarise(rows: Iterable[dict]) -> dict:
    rows = sorted(rows, key=lambda r: r["entry_at"])
    labelled = [r for r in rows if r.get("outcome") in {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}
                and r.get("net_rupees") is not None]
    out = {"n": len(labelled), "no_data": len(rows) - len(labelled)}
    if not labelled:
        return out
    nets = [float(r["net_rupees"]) for r in labelled]
    wins = sum(r["outcome"] == "T1_BEFORE_STOP" for r in labelled)
    stops = sum(r["outcome"] == "STOP_FIRST" for r in labelled)
    days: dict[str, float] = defaultdict(float)
    for r in labelled:
        days[r["session"]] += float(r["net_rupees"])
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
        "from": sessions[0], "to": sessions[-1], "sessions": len(sessions)})
    return out


def _split(rows: list[dict], sessions_dev: set[str], sessions_hold: set[str]) -> dict:
    return {"development": summarise(r for r in rows if r["session"] in sessions_dev),
            "holdout": summarise(r for r in rows if r["session"] in sessions_hold)}


def build(trades: list[dict], config: dict, meta: dict | None = None, holdout_fraction: float | None = None,
          calibration: list[str] | None = None) -> dict:
    validation = load_validation() if holdout_fraction is None or calibration is None else {}
    if holdout_fraction is None:
        holdout_fraction = float(validation["split"]["holdout_fraction"])
    if calibration is None:
        calibration = calibration_sessions(validation)
    by_layer: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        by_layer[layer_key(t)].append(t)
    # one global calendar split (F9-3): never per layer, so no layer's development is another layer's holdout
    all_dev, all_hold = chronological_split(sorted({t["session"] for t in trades}), holdout_fraction, calibration)
    all_dev_set, all_hold_set = set(all_dev), set(all_hold)
    layers, symbols, universe, regime = {}, defaultdict(dict), defaultdict(dict), defaultdict(dict)
    for key, rows in sorted(by_layer.items()):
        present = sorted({r["session"] for r in rows})
        dev = [s for s in present if s in all_dev_set]
        hold = [s for s in present if s in all_hold_set]
        dev_set, hold_set = set(dev), set(hold)
        layers[key] = {"trades": len(rows), "sessions": len(dev) + len(hold),
                       "development": {"from": dev[0] if dev else None, "to": dev[-1] if dev else None,
                                       "sessions": len(dev)},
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
    return {"schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(),
            "config_version": config.get("config_version"), "holdout_fraction": holdout_fraction,
            "split": {"scope": "global_calendar", "calibration_sessions": sorted(calibration),
                      "development": {"from": all_dev[0] if all_dev else None, "to": all_dev[-1] if all_dev else None,
                                      "sessions": len(all_dev)},
                      "holdout": {"from": all_hold[0] if all_hold else None, "to": all_hold[-1] if all_hold else None,
                                  "sessions": len(all_hold)}},
            **(meta or {}), "layers": layers, "universe": dict(universe), "regime": dict(regime),
            "symbols": dict(symbols)}


def write(stats: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(stats, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(path)
