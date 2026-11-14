"""Causal evaluators for the research strategies S01-S03 (master prompt 6.4, 8.1).

Inputs are CLOSED bars only: ``BarView.bars`` are today's closed 5-minute bars up to and including the bar being
evaluated, and every indicator value is as of that bar's close. Nothing reads a later bar, so the same input replays
to the same decision. A ``Decision`` is either a CANDIDATE (setup + trigger satisfied, no rejection) or REJECTED
(trigger satisfied, a declared rejection condition hit); bars without a trigger give no decision, which keeps the
research ledger bounded. Thresholds come from config/research_strategies.yaml and are UNCALIBRATED.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Callable, Optional

import shared.session
from strategy_lab.spec import StrategySpec


@dataclass(frozen=True)
class Bar5:
    ts_open: datetime            # IST, anchored on the day's session open (shared.session.grid_open)
    o: float
    h: float
    l: float
    c: float
    v: int


@dataclass(frozen=True)
class BarView:
    symbol: str
    kind: Optional[str]          # "INDEX" | "STOCK" from the engine universe
    bars: tuple[Bar5, ...]       # today's CLOSED 5m bars, oldest first; bars[-1] is the bar being evaluated
    atr: Optional[float]         # 5m ATR14 as of bars[-1]
    ema9: Optional[float]
    ema21: Optional[float]
    ema44: Optional[float]
    rsi: Optional[float]
    vol_mean: Optional[float]    # mean volume of the 20 bars before bars[-1]
    trend15: Optional[dict]      # latest closed 15m: {"close", "ema21", "ema44"}
    ema21_history: tuple[Optional[float], ...] = ()   # 5m EMA21 aligned with the last len() bars
    warm: bool = True
    gap_open: bool = False
    volume_known: bool = True    # False for an index (no traded volume)


@dataclass(frozen=True)
class Decision:
    strategy_id: str
    version: str
    stage: str
    symbol: str
    direction: str               # LONG | SHORT (underlying)
    status: str                  # CANDIDATE | REJECTED
    at: datetime                 # close time of the evaluated bar
    trigger: float
    invalidation: Optional[float]
    targets: tuple[float, ...]
    reasons: tuple[str, ...]
    features: dict = field(default_factory=dict)
    data_quality: dict = field(default_factory=dict)


def _hhmm(text: str) -> time:
    h, m = str(text).split(":")
    return time(int(h), int(m))


def _targets(entry: float, stop: Optional[float], direction: str, multiples) -> tuple[float, ...]:
    if stop is None:
        return ()
    risk = abs(entry - stop)
    if risk <= 0:
        return ()
    sign = 1 if direction == "LONG" else -1
    return tuple(round(entry + sign * float(r) * risk, 2) for r in multiples)


def _common_rejections(view: BarView, close_at: datetime, params: dict) -> list[str]:
    out = []
    if close_at.time() > _hhmm(params["last_entry"]):
        out.append(f"after last entry time {params['last_entry']}")
    if view.gap_open:
        out.append("DATA: gap in today's bars not yet back-filled")
    if view.atr is None or not view.warm or view.atr <= 0:
        out.append("DATA: 5m ATR14 not warm")
    return out


def _participation(view: BarView, params: dict) -> tuple[Optional[str], dict]:
    """(rejection or None, feature). An index has no traded volume: participation is UNAVAILABLE, not a pass."""
    bar = view.bars[-1]
    if not view.volume_known or view.kind == "INDEX":
        return None, {"participation": "UNAVAILABLE (index has no traded volume)"}
    if not view.vol_mean:
        return "DATA: volume mean unavailable", {"participation": None}
    ratio = bar.v / view.vol_mean
    feat = {"rvol": round(ratio, 2)}
    if ratio < float(params["min_rvol"]):
        return f"volume {ratio:.2f}x mean < {params['min_rvol']}x", feat
    return None, feat


def _decide(spec: StrategySpec, view: BarView, direction: str, close_at: datetime, trigger: float,
            invalidation: Optional[float], rejections: list[str], reasons: list[str], features: dict) -> Decision:
    stop_ok = invalidation is not None and ((invalidation < trigger) if direction == "LONG" else (invalidation > trigger))
    if invalidation is not None and not stop_ok:
        rejections = [*rejections, "invalidation on the wrong side of the trigger"]
    return Decision(strategy_id=spec.id, version=spec.version, stage=spec.stage, symbol=view.symbol,
                    direction=direction, status="REJECTED" if rejections else "CANDIDATE", at=close_at,
                    trigger=round(trigger, 2), invalidation=None if invalidation is None else round(invalidation, 2),
                    targets=_targets(trigger, invalidation if stop_ok else None, direction,
                                     spec.params.get("targets_r") or ()),
                    reasons=tuple(rejections or reasons), features=features,
                    data_quality={"gap_open": view.gap_open, "warm": view.warm, "volume_known": view.volume_known,
                                  "bars": len(view.bars)})


def _starts_at_open(bar: Bar5) -> bool:
    """T-3594: the first bar opens at the day's session open from the one session owner (shared.session.grid_open: the
    era's open, a special session's own, e.g. Muhurat 8 Nov 2026 at 14:20), never a hard-coded 09:15. No schedule at all
    fails closed (no opening range)."""
    try:
        return bar.ts_open.time() == shared.session.grid_open(bar.ts_open.date())
    except ValueError:
        return False


def s01_orb(spec: StrategySpec, view: BarView, close_at: datetime) -> Optional[Decision]:
    p = spec.params
    n = int(p["or_minutes"]) // 5
    bars = view.bars
    if len(bars) <= n or not _starts_at_open(bars[0]):
        return None                                       # range still forming, or session start missing
    rng = bars[:n]
    orh, orl = max(b.h for b in rng), min(b.l for b in rng)
    after, bar = bars[n:-1], bars[-1]
    if bar.c > orh and all(b.c <= orh for b in after):
        direction = "LONG"
    elif bar.c < orl and all(b.c >= orl for b in after):
        direction = "SHORT"
    else:
        return None
    rejections = _common_rejections(view, close_at, p)
    width = orh - orl
    if view.atr and width > float(p["max_or_atr"]) * view.atr:
        rejections.append(f"opening range {width:.2f} wider than {p['max_or_atr']} x ATR {view.atr:.2f}")
    part, pfeat = _participation(view, p)
    if part:
        rejections.append(part)
    mid = (orh + orl) / 2
    buf = float(p["buffer_atr"]) * (view.atr or 0.0)
    invalidation = mid - buf if direction == "LONG" else mid + buf
    reasons = [f"close {bar.c:g} {'above' if direction == 'LONG' else 'below'} {p['or_minutes']}-minute range "
               f"{orh:g}/{orl:g}", "first close beyond the range today"]
    feats = {"or_high": orh, "or_low": orl, "or_width_atr": round(width / view.atr, 2) if view.atr else None, **pfeat}
    return _decide(spec, view, direction, close_at, bar.c, invalidation, rejections, reasons, feats)


def s02_trend_pullback(spec: StrategySpec, view: BarView, close_at: datetime) -> Optional[Decision]:
    p = spec.params
    t = view.trend15 or {}
    if len(view.bars) < 3 or None in (t.get("close"), t.get("ema21"), t.get("ema44"), view.ema9, view.ema21,
                                       view.ema44, view.atr):
        return None
    if t["close"] > t["ema21"] > t["ema44"] and view.ema21 > view.ema44:
        direction = "LONG"
    elif t["close"] < t["ema21"] < t["ema44"] and view.ema21 < view.ema44:
        direction = "SHORT"
    else:
        return None
    k = int(p["pullback_bars"])
    window = view.bars[-k - 1:-1]
    emas = view.ema21_history[-k - 1:-1] if len(view.ema21_history) >= k + 1 else ()
    if len(window) < 2 or len(emas) != len(window) or any(e is None for e in emas):
        return None
    touch = float(p["touch_atr"]) * view.atr
    if direction == "LONG":
        touched = any(b.l <= e + touch for b, e in zip(window, emas))
        extreme = min(b.l for b in window)
        resumed = view.bars[-1].c > view.bars[-2].h and view.bars[-1].c > view.ema9
    else:
        touched = any(b.h >= e - touch for b, e in zip(window, emas))
        extreme = max(b.h for b in window)
        resumed = view.bars[-1].c < view.bars[-2].l and view.bars[-1].c < view.ema9
    if not (touched and resumed):
        return None
    rejections = _common_rejections(view, close_at, p)
    if any((b.c < view.ema44) if direction == "LONG" else (b.c > view.ema44) for b in window):
        rejections.append("pullback closed through EMA44 (trend damaged)")
    if view.rsi is not None and (view.rsi > float(p["max_rsi"]) if direction == "LONG" else view.rsi < float(p["min_rsi"])):
        rejections.append(f"RSI {view.rsi:.1f} overextended")
    buf = float(p["buffer_atr"]) * view.atr
    invalidation = extreme - buf if direction == "LONG" else extreme + buf
    bar = view.bars[-1]
    reasons = ["15m close beyond EMA21 beyond EMA44", f"pullback touched 5m EMA21 within {k} bars",
               f"resumed: close {bar.c:g} beyond the previous bar and EMA9"]
    feats = {"pullback_extreme": extreme, "ema21": view.ema21, "ema44": view.ema44, "rsi": view.rsi}
    return _decide(spec, view, direction, close_at, bar.c, invalidation, rejections, reasons, feats)


def s03_vol_compression(spec: StrategySpec, view: BarView, close_at: datetime) -> Optional[Decision]:
    p = spec.params
    k = int(p["compression_bars"])
    if len(view.bars) < k + 1 or not view.atr:
        return None
    window, bar = view.bars[-k - 1:-1], view.bars[-1]
    hi, lo = max(b.h for b in window), min(b.l for b in window)
    if hi - lo > float(p["max_range_atr"]) * view.atr:
        return None                                       # no compression: not a setup
    if bar.c > hi:
        direction = "LONG"
    elif bar.c < lo:
        direction = "SHORT"
    else:
        return None
    rejections = _common_rejections(view, close_at, p)
    true_range = max(bar.h, view.bars[-2].c) - min(bar.l, view.bars[-2].c)
    if true_range < float(p["expand_atr"]) * view.atr:
        rejections.append(f"no expansion: true range {true_range:.2f} < {p['expand_atr']} x ATR")
    part, pfeat = _participation(view, p)
    if part:
        rejections.append(part)
    buf = float(p["buffer_atr"]) * view.atr
    invalidation = lo - buf if direction == "LONG" else hi + buf
    reasons = [f"{k}-bar range {hi:g}/{lo:g} within {p['max_range_atr']} x ATR (compression)",
               f"close {bar.c:g} beyond the range with true range {true_range:.2f}"]
    feats = {"range_high": hi, "range_low": lo, "range_atr": round((hi - lo) / view.atr, 2),
             "true_range_atr": round(true_range / view.atr, 2), **pfeat}
    return _decide(spec, view, direction, close_at, bar.c, invalidation, rejections, reasons, feats)


EVALUATORS: dict[str, Callable[[StrategySpec, BarView, datetime], Optional[Decision]]] = {
    "S01_ORB": s01_orb, "S02_TREND_PULLBACK": s02_trend_pullback, "S03_VOL_COMPRESSION": s03_vol_compression}


def evaluate_bar(specs: dict[str, StrategySpec], view: BarView, close_at: datetime) -> list[Decision]:
    """Every enabled strategy on one closed bar. An evaluator error is recorded as a REJECTED decision, never raised."""
    out = []
    for sid, spec in specs.items():
        fn = EVALUATORS.get(sid)
        if fn is None or not spec.enabled or view.kind not in spec.instruments:
            continue
        try:
            decision = fn(spec, view, close_at)
        except Exception as exc:  # one strategy's defect never stops the others or the engine
            decision = Decision(sid, spec.version, spec.stage, view.symbol, "NONE", "REJECTED", close_at, 0.0, None,
                                (), (f"EVALUATION_ERROR: {type(exc).__name__}",))
        if decision is not None:
            out.append(decision)
    return out
