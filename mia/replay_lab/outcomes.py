"""Outcome labeller for long-premium option trades (T-182, T-053). One labeller for MIA ideas and references.

Accuracy (user decision 5 Oct 2026): T1 traded before the stop, always reported with net rupees after costs.
Ambiguous bars (user decision T-053): a bar touching both the stop and T1 is resolved with finer bars when they
are supplied (``rules["fine_bars"]``); if it is still ambiguous it follows ``rules["ambiguous_bar_rule"]``
(default ``stop_first``). See docs/research/T-053-ambiguous-bars.md.

Labelling exit policy: the whole position exits at T1 or the stop, whichever trades first (a gap through the stop
fills at the bar open, the worse price; a gap through T1 is filled at T1, the conservative price). When neither
trades, the trade exits at the last close supplied (the caller limits ``bars`` to the horizon).
Costs come from ``config/costs.yaml`` (:func:`load_costs`). Pure functions: no I/O except the loaders.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from statistics import median
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config"
OUTCOMES = ("T1_BEFORE_STOP", "STOP_FIRST", "NEITHER", "NO_DATA")
AMBIGUOUS_RULES = ("stop_first", "target_first", "ohlc_path")


def load_costs(path: Path | None = None) -> dict[str, Any]:
    raw = Path(path or CONFIG / "costs.yaml").read_bytes()
    cfg = yaml.safe_load(raw) or {}
    cfg["config_version"] = sha256(raw).hexdigest()[:12]
    return cfg


# ── costs ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _slippage_per_unit(price: float, spread: float | None, cfg: dict) -> float:
    slip = cfg.get("slippage") or {}
    floor = float(slip.get("min_rupees_per_unit_per_side", 0.0))
    if spread is not None and slip.get("use_half_spread_when_quoted", True):
        return max(float(spread) / 2.0, floor)
    return max(price * float(slip.get("fallback_pct_of_premium_per_side", 0.0)) / 100.0, floor)


def costs_for(entry: float, exit: float, lot_size: int, lots: int, costs_cfg: dict, spread=None) -> dict:
    """Round-trip cost breakdown (rupees) for buying ``lots`` lots at ``entry`` and selling at ``exit``.

    ``spread`` is the quoted bid-ask spread in premium points: a number (same at both sides), a dict
    ``{"entry": x, "exit": y}``, or ``None`` (fallback % of premium from costs.yaml).
    """
    qty = int(lot_size) * int(lots)
    buy_value, sell_value = entry * qty, exit * qty
    turnover = buy_value + sell_value
    brk = costs_cfg.get("brokerage") or {}
    brokerage = float(brk.get("per_executed_order_rupees", 0.0)) * int(brk.get("orders_per_round_trip", 2))
    stt = sell_value * float((costs_cfg.get("stt") or {}).get("sell_side_pct_of_premium", 0.0)) / 100.0
    exch = costs_cfg.get("exchange") or {}
    exchange = turnover * float(exch.get("nse_txn_pct_of_premium", 0.0)) / 100.0
    ipft = turnover * float(exch.get("ipft_rupees_per_crore", 0.0)) / 1e7
    sebi = turnover * float((costs_cfg.get("sebi") or {}).get("turnover_fee_rupees_per_crore", 0.0)) / 1e7
    stamp = buy_value * float((costs_cfg.get("stamp_duty") or {}).get("buy_side_pct", 0.0)) / 100.0
    gst_cfg = costs_cfg.get("gst") or {}
    parts = {"brokerage": brokerage, "exchange": exchange, "sebi": sebi, "ipft": ipft}
    gst = sum(parts[k] for k in gst_cfg.get("applies_to", list(parts))) * float(gst_cfg.get("pct", 0.0)) / 100.0
    if isinstance(spread, dict):
        s_entry, s_exit = spread.get("entry"), spread.get("exit")
    else:
        s_entry = s_exit = spread
    slippage = (_slippage_per_unit(entry, s_entry, costs_cfg) + _slippage_per_unit(exit, s_exit, costs_cfg)) * qty
    decimals = int((costs_cfg.get("rounding") or {}).get("decimals", 2))
    out = {"quantity": qty, "buy_value": buy_value, "sell_value": sell_value, "brokerage": brokerage, "stt": stt,
           "exchange": exchange, "ipft": ipft, "sebi": sebi, "stamp_duty": stamp, "gst": gst, "slippage": slippage,
           "slippage_basis": "half_spread" if spread is not None else "fallback_pct"}
    out["statutory_and_broker"] = brokerage + stt + exchange + ipft + sebi + stamp + gst
    out["total"] = out["statutory_and_broker"] + slippage
    return {k: round(v, decimals) if isinstance(v, float) else v for k, v in out.items()}


# ── labeller ──────────────────────────────────────────────────────────────────────────────────────────────────

def _interval(bars: list) -> timedelta:
    gaps = [b.ts - a.ts for a, b in zip(bars, bars[1:]) if b.ts > a.ts]
    gaps = [g for g in gaps if g <= timedelta(hours=1)] or gaps
    return median(gaps) if gaps else timedelta(minutes=1)


def _order_in_bar(bar, stop: float, t1: float, rule: str) -> str:
    """'stop' or 't1' for a bar touching both levels, by rule (no finer data)."""
    if rule == "target_first":
        return "t1"
    if rule == "ohlc_path":  # TradingView broker-emulator heuristic: the extreme nearer the open trades first
        return "t1" if (bar.high - bar.open) <= (bar.open - bar.low) else "stop"
    return "stop"


def _resolve(bar, interval: timedelta, stop: float, t1: float, fine: list, rule: str) -> tuple[str, Any, bool]:
    """Return (first, at, ambiguous) for a bar touching both levels, using finer bars inside it if available."""
    inside = [f for f in fine if bar.ts <= f.ts < bar.ts + interval]
    for f in inside:
        hit_stop, hit_t1 = f.low <= stop, f.high >= t1
        if hit_stop and hit_t1:
            return _order_in_bar(f, stop, t1, rule), f.ts, True
        if hit_stop:
            return "stop", f.ts, False
        if hit_t1:
            return "t1", f.ts, False
    return _order_in_bar(bar, stop, t1, rule), bar.ts, True


def _empty(entry: float, stop: float, reason: str) -> dict:
    return {"outcome": "NO_DATA", "reason": reason, "first_touch_at": None, "ambiguous": False, "entry": entry,
            "stop": stop, "t1": None, "exit_price": None, "exit_reason": None, "mfe_points": None, "mae_points": None,
            "mfe_r": None, "mae_r": None, "time_to_t1_minutes": None, "gross_rupees": None, "cost_rupees": None,
            "costs": None, "net_rupees": None, "r_multiple": None, "net_r_multiple": None, "bars_used": 0}


def label_option_trade(entry: float, stop: float, targets: list[float], lot_size: int, bars: list, entry_at,
                       costs: dict, rules: dict, lots: int = 1) -> dict:
    """Label one long-premium trade. ``bars``: premium ``Bar``s from the entry onward, finest available.

    ``rules`` keys (all optional): ``ambiguous_bar_rule`` (stop_first | target_first | ohlc_path),
    ``fine_bars`` (1-minute bars used to resolve ambiguous coarser bars), ``until`` (datetime horizon end),
    ``spread`` (see :func:`costs_for`), ``bar_interval_minutes`` (bar length; inferred from spacing if absent).
    """
    rule = (rules or {}).get("ambiguous_bar_rule", "stop_first")
    if rule not in AMBIGUOUS_RULES:
        raise ValueError(f"unknown ambiguous_bar_rule {rule!r}")
    if not targets or entry is None or stop is None or not entry > stop:
        return _empty(entry, stop, "invalid levels (need entry > stop and a T1)")
    t1 = float(targets[0])
    if isinstance(entry_at, str):
        entry_at = datetime.fromisoformat(entry_at.replace(" ", "T"))
    ordered = sorted(bars or [], key=lambda b: b.ts)
    given = (rules or {}).get("bar_interval_minutes")
    interval = timedelta(minutes=float(given)) if given else _interval(ordered)
    until = (rules or {}).get("until")
    window = [b for b in ordered if b.ts + interval > entry_at and (until is None or b.ts < until)]
    if not window:
        return _empty(entry, stop, "no premium bars after entry")
    fine = sorted((rules or {}).get("fine_bars") or [], key=lambda b: b.ts)
    risk = entry - stop
    first, at, ambiguous, exit_price, used = None, None, False, None, []
    for bar in window:
        used.append(bar)
        hit_stop, hit_t1 = bar.low <= stop, bar.high >= t1
        if not (hit_stop or hit_t1):
            continue
        if hit_stop and hit_t1 and bar.ts > entry_at and (bar.open <= stop or bar.open >= t1):
            first, at = ("stop" if bar.open <= stop else "t1"), bar.ts  # the open already decides the order
        elif hit_stop and hit_t1:
            first, at, ambiguous = _resolve(bar, interval, stop, t1, fine, rule)
        else:
            first, at = ("stop" if hit_stop else "t1"), bar.ts
        if first == "stop":
            # a bar that opens after the entry beyond the stop (gap) fills at its open, the worse price
            exit_price = min(stop, bar.open) if bar.ts > entry_at else stop
        else:
            exit_price = t1
        break
    if first is None:
        outcome, exit_price, exit_reason = "NEITHER", window[-1].close, "HORIZON_CLOSE"
    elif first == "t1":
        outcome, exit_reason = "T1_BEFORE_STOP", "T1"
    else:
        outcome, exit_reason = "STOP_FIRST", "STOP"
    high = max(b.high for b in used)
    low = min(b.low for b in used)
    if first == "t1":
        high = max(high, t1)
    mfe, mae = max(high - entry, 0.0), max(entry - low, 0.0)
    if first == "t1":  # an ambiguous/T1 bar's low may come after the exit; cap the adverse side at the stop
        mae = min(mae, risk)
    elif first == "stop":  # the stop bar's high may come after the exit; cap the favourable side below T1
        mfe = min(mfe, t1 - entry)
    qty = int(lot_size) * int(lots)
    gross = (exit_price - entry) * qty
    cost = costs_for(entry, exit_price, lot_size, lots, costs, (rules or {}).get("spread"))
    net = gross - cost["total"]
    minutes = round((at - entry_at).total_seconds() / 60.0, 1) if first == "t1" else None
    return {"outcome": outcome, "first_touch_at": at.isoformat() if at else None, "ambiguous": ambiguous,
            "ambiguous_rule": rule if ambiguous else None, "entry": entry, "stop": stop, "t1": t1,
            "exit_price": round(exit_price, 2), "exit_reason": exit_reason,
            "mfe_points": round(mfe, 2), "mae_points": round(mae, 2),
            "mfe_r": round(mfe / risk, 3), "mae_r": round(mae / risk, 3),
            "time_to_t1_minutes": max(minutes, 0.0) if minutes is not None else None,
            "gross_rupees": round(gross, 2), "cost_rupees": cost["total"], "costs": cost,
            "net_rupees": round(net, 2), "r_multiple": round((exit_price - entry) / risk, 3),
            "net_r_multiple": round(net / (risk * qty), 3) if qty else None, "lots": lots, "lot_size": lot_size,
            "bars_used": len(used), "bar_interval_minutes": round(interval.total_seconds() / 60.0, 1)}
