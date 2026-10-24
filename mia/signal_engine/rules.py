"""Pure CE/PE rule evaluators for the intraday signal engine (T-243, design section 3.7).

``evaluate(side, ctx, st, rules_cfg)`` has no side effects and reads only CLOSED bars. PE is the exact mirror of CE:
the same code runs with ``s = -1`` (prices are compared through ``s * (x - y)``). Every threshold comes from the
config object; any unavailable input yields ``Condition.ok = None`` ("unknown"), which counts as NOT satisfied
(fail closed). The numeric values behind each decision are returned in ``Condition.value/threshold/label`` so the
idea card can show them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional, Sequence

import market_schedule

from . import filters as filters_mod
from .bars import current_schedule
from .types import Bar, Condition, MarketContext, Side, Snapshot, SymbolState

IST = timezone(timedelta(hours=5, minutes=30))

# Informational invalidation-quality bands in ATR units. They only LABEL a signal (the engine never moves the
# level and never blocks on them); the Orchestrator risk gate decides.
NARROW_RISK_ATR = 0.25
WIDE_RISK_ATR = 3.0

CONDITION_ORDER = (
    "macro_ema200_15m", "macro_rsi_60m", "touch_ema44", "big_candle", "rsi_zone", "rsi_cross",
    "pdc", "volume", "atr", "window", "cooldown",
)


@dataclass(frozen=True)
class Evaluation:
    side: Side
    arm_ok: bool
    trigger_ok: bool
    touch: bool
    zone_visited: bool
    conditions: tuple[Condition, ...]
    invalidation: Optional[float]
    macro_ok: Optional[bool] = None      # C1a and C1b (None = unknown)
    window_ok: Optional[bool] = None
    in_cooldown: bool = False
    unknown: tuple[str, ...] = ()        # ids of conditions whose input is unavailable


def to_ist(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return ts.astimezone(IST)


def parse_hhmm(v: Any) -> time:
    if isinstance(v, time):
        return v
    h, m = str(v).split(":")
    return time(int(h), int(m))


def window_bounds(day: date, rules_cfg) -> Optional[tuple[time, time]]:
    """rules.window on ``day``: each edge a policy literal 'HH:MM' or a schedule anchor resolved for that day's era
    (market_schedule.resolve_time; a special session moves an anchor). None when an anchor has no era that day."""
    out = []
    for v in (rules_cfg.window.start, rules_cfg.window.end):
        if isinstance(v, str) and market_schedule.is_anchor(v):
            v = market_schedule.resolve_time(v, day, current_schedule())
            if v is None:
                return None
        out.append(parse_hhmm(v))
    return out[0], out[1]


def window_open(ts_close: datetime, rules_cfg) -> bool:
    """start <= bar close <= end IST, both edges inclusive (design 3.6; bar-close time; 09:30-14:30 today). No window
    for the day (anchor without an era) or start not before end that day: closed (fail closed)."""
    ist = to_ist(ts_close)
    w = window_bounds(ist.date(), rules_cfg)
    return w is not None and w[0] < w[1] and w[0] <= ist.time() <= w[1]


def _f(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:,.2f}"


def _lookup(mapping: Any, key: str, default: float = 0.0) -> float:
    if mapping is None:
        return default
    if isinstance(mapping, dict):
        return float(mapping.get(key, default))
    getter = getattr(mapping, "get", None)
    return float(getter(key, default)) if getter else default


def _zone(rules_cfg, s: int) -> tuple[float, float]:
    lo, hi = float(rules_cfg.rsi.zone_lo), float(rules_cfg.rsi.zone_hi)
    if s < 0 and rules_cfg.rsi.pe_zone_mirror:
        return 100.0 - hi, 100.0 - lo
    return lo, hi


def _pairs(ctx: MarketContext, st: SymbolState, rules_cfg) -> list[tuple[Bar, Snapshot]]:
    """(bar, snapshot) pairs inside the arming lookback: same session as bar5, not before the cooldown expiry."""
    k = min(len(ctx.bars5), len(ctx.snaps5), int(rules_cfg.pullback.arm_lookback_bars) + 1)
    if k <= 0:
        return []
    bars, snaps = ctx.bars5[-k:], ctx.snaps5[-k:]
    day = to_ist(ctx.bar5.ts_open).date()
    floor = to_ist(st.cooldown_until) if st.cooldown_until is not None else None
    out = []
    for b, sn in zip(bars, snaps):
        if to_ist(b.ts_open).date() != day:
            continue
        if floor is not None and to_ist(b.ts_open) < floor:
            continue
        out.append((b, sn))
    return out


def _nonfinite(x: Any) -> bool:
    """A float that is NaN or +-inf: not a reading (T375-F10). Other types are left to the existing checks."""
    return isinstance(x, float) and not math.isfinite(x)


_SNAP_NUMBERS = tuple(f.name for f in fields(Snapshot) if f.name not in ("ts_open", "warm"))


def _clean_snap(sn: Optional[Snapshot]) -> Optional[Snapshot]:
    """The snapshot with every NaN / +-inf indicator turned into None (= unavailable, so its condition is unknown).
    A comparison against an infinity is always true or always false, so an infinite RSI/EMA must never decide."""
    if sn is None or not any(_nonfinite(getattr(sn, k)) for k in _SNAP_NUMBERS):
        return sn
    return replace(sn, **{k: None for k in _SNAP_NUMBERS if _nonfinite(getattr(sn, k))})


def _clean_ctx(ctx: MarketContext) -> MarketContext:
    snaps5 = tuple(_clean_snap(x) for x in ctx.snaps5)
    snap15, snap60 = _clean_snap(ctx.snap15), _clean_snap(ctx.snap60)
    pdc = None if _nonfinite(ctx.pdc) else ctx.pdc
    if (pdc is ctx.pdc and snap15 is ctx.snap15 and snap60 is ctx.snap60
            and all(a is b for a, b in zip(snaps5, ctx.snaps5))):
        return ctx
    return replace(ctx, snaps5=snaps5, snap15=snap15, snap60=snap60, pdc=pdc)


def _touched(s: int, b: Bar, sn: Snapshot, rules_cfg) -> Optional[bool]:
    """Touched or pierced the 5m EMA44 within tolerance, but did not collapse through it (>max_pierce ATR)."""
    if sn.ema44 is None or sn.atr14 is None:
        return None
    tol = rules_cfg.pullback.touch_tolerance_atr * sn.atr14
    pierce = rules_cfg.pullback.max_pierce_atr * sn.atr14
    if s > 0:
        return b.l <= sn.ema44 + tol and b.l >= sn.ema44 - pierce
    return b.h >= sn.ema44 - tol and b.h <= sn.ema44 + pierce


def evaluate(side: Side, ctx: MarketContext, st: SymbolState, rules_cfg) -> Evaluation:
    r = rules_cfg
    s = 1 if side == "CE" else -1
    ctx = _clean_ctx(ctx)       # T375-F10: NaN / +-inf indicators and PDC are unavailable, never a satisfied condition
    b = ctx.bar5
    sn = ctx.snaps5[-1] if ctx.snaps5 else None
    prev_sn = ctx.snaps5[-2] if len(ctx.snaps5) >= 2 else None
    a = sn.atr14 if sn is not None else None
    ts = to_ist(ctx.ts_close)
    word = "above" if s > 0 else "below"
    conds: dict[str, Condition] = {}

    # C1a macro: 5m close vs 15m EMA200 (latest CLOSED 15m snapshot)
    e200 = ctx.snap15.ema200 if ctx.snap15 is not None else None
    if e200 is None:
        conds["macro_ema200_15m"] = Condition("macro_ema200_15m", "15m EMA200 unavailable", None, b.c, None)
    else:
        ok = s * (b.c - e200) > 0
        conds["macro_ema200_15m"] = Condition(
            "macro_ema200_15m", f"5m close {_f(b.c)} {'>' if s > 0 else '<'} 15m EMA200 {_f(e200)}", ok, b.c, e200)

    # C1b macro: 1H RSI vs level
    rsi60 = ctx.snap60.rsi14 if ctx.snap60 is not None else None
    lvl = float(r.macro.rsi_1h_level)
    if rsi60 is None:
        conds["macro_rsi_60m"] = Condition("macro_rsi_60m", "1H RSI unavailable", None, None, lvl)
    else:
        conds["macro_rsi_60m"] = Condition(
            "macro_rsi_60m", f"1H RSI {rsi60:.1f} {'>' if s > 0 else '<'} {lvl:g}", s * (rsi60 - lvl) > 0, rsi60, lvl)

    # C4 value anchor: close vs previous day close (strict)
    if ctx.pdc is None:
        conds["pdc"] = Condition("pdc", "previous day close unavailable", None, b.c, None)
    else:
        conds["pdc"] = Condition(
            "pdc", f"price {_f(b.c)} {'>' if s > 0 else '<'} PDC {_f(ctx.pdc)}", s * (b.c - ctx.pdc) > 0, b.c, ctx.pdc)

    # C2a touch / pierce of EMA44 (this bar or any bar of the lookback; carried by the state once ARMED)
    pairs = _pairs(ctx, st, r)
    armed_here = st.state == "ARMED" and st.side == side
    touched_pairs = [(x, y) for x, y in pairs if _touched(s, x, y, r) is True]
    touch_seen = bool(touched_pairs) or armed_here
    if touched_pairs:
        tb, tsn = touched_pairs[-1]
        edge = tb.l if s > 0 else tb.h
        lbl = (f"5m {'low' if s > 0 else 'high'} {_f(edge)} touched EMA44 {_f(tsn.ema44)} "
               f"(tolerance {r.pullback.touch_tolerance_atr:g} ATR, pierce max {r.pullback.max_pierce_atr:g} ATR)")
        conds["touch_ema44"] = Condition("touch_ema44", lbl, True, edge, tsn.ema44)
    elif armed_here:
        conds["touch_ema44"] = Condition("touch_ema44", "EMA44 touch recorded when the setup armed", True, st.touch_extreme, None)
    elif sn is None or sn.ema44 is None or sn.atr14 is None:
        conds["touch_ema44"] = Condition("touch_ema44", "5m EMA44/ATR unavailable", None, None, None)
    else:
        edge = b.l if s > 0 else b.h
        conds["touch_ema44"] = Condition(
            "touch_ema44", f"no 5m EMA44 touch in the last {r.pullback.arm_lookback_bars} bars (EMA44 {_f(sn.ema44)})",
            False, edge, sn.ema44)

    # C3a RSI zone visited (CE 40-50, PE 50-60) in the lookback, or recorded by the state when ARMED
    lo, hi = _zone(r, s)
    # lead decision: a zone visit counts only if its bar CLOSED at/after the window start (opening whipsaw excluded)
    def _after_start(bar_open: datetime) -> bool:
        close = to_ist(bar_open) + timedelta(minutes=5)
        w = window_bounds(close.date(), r)
        return w is not None and close.time() >= w[0]
    zone_vals = [y.rsi14 for x, y in pairs if y.rsi14 is not None and _after_start(x.ts_open)]
    in_zone = [v for v in zone_vals if lo <= v <= hi]
    zone_seen = bool(in_zone) or (armed_here and st.zone_visited)
    if in_zone:
        conds["rsi_zone"] = Condition("rsi_zone", f"5m RSI pulled into {lo:g}-{hi:g} (min/max seen {in_zone[-1]:.1f})", True, in_zone[-1], None)
    elif armed_here and st.zone_visited:
        conds["rsi_zone"] = Condition("rsi_zone", f"5m RSI zone {lo:g}-{hi:g} visited earlier in this setup", True, None, None)
    elif not zone_vals:
        conds["rsi_zone"] = Condition("rsi_zone", "5m RSI unavailable", None, None, None)
    else:
        conds["rsi_zone"] = Condition("rsi_zone", f"5m RSI never in {lo:g}-{hi:g} (latest {zone_vals[-1]:.1f})", False, zone_vals[-1], None)

    # C2b big candle on the trigger bar
    if a is None or sn is None or sn.ema44 is None:
        conds["big_candle"] = Condition("big_candle", "big-candle inputs unavailable (ATR/EMA44)", None, None, r.big_candle.body_atr_min)
    else:
        body = s * (b.c - b.o)
        rng = b.h - b.l
        bc = r.big_candle
        if rng > 0 and a > 0:
            body_atr = body / a
            body_rng = body / rng
            pos = ((b.c - b.l) if s > 0 else (b.h - b.c)) / rng
            beyond = s * (b.c - sn.ema44) / a
            ok = (body >= bc.body_atr_min * a and body_rng >= bc.body_to_range_min
                  and pos >= bc.close_in_range_min and s * (b.c - sn.ema44) >= bc.close_beyond_ema_atr * a)
            lbl = (f"{'green' if s > 0 else 'red'} candle body {body_atr:.2f} ATR (min {bc.body_atr_min:g}), "
                   f"{body_rng:.0%} of range (min {bc.body_to_range_min:.0%}), close at {pos:.0%} of range "
                   f"(min {bc.close_in_range_min:.0%}), {beyond:.2f} ATR {word} EMA44 (min {bc.close_beyond_ema_atr:g})")
            conds["big_candle"] = Condition("big_candle", lbl, ok, body_atr, bc.body_atr_min)
        else:
            conds["big_candle"] = Condition("big_candle", "flat candle or zero ATR: not a big candle", False, 0.0, bc.body_atr_min)

    # C3b RSI reclaim: previous bar on the pullback side of the level, this bar across it
    cl = float(r.rsi.cross_level)
    if sn is None or sn.rsi14 is None or prev_sn is None or prev_sn.rsi14 is None:
        conds["rsi_cross"] = Condition("rsi_cross", "5m RSI (current/previous) unavailable", None, None, cl)
    else:
        ok = s * (prev_sn.rsi14 - cl) <= 0 and s * (sn.rsi14 - cl) > 0
        conds["rsi_cross"] = Condition(
            "rsi_cross", f"5m RSI {prev_sn.rsi14:.1f} -> {sn.rsi14:.1f} crossed {'above' if s > 0 else 'below'} {cl:g}", ok, sn.rsi14, cl)

    # C5 liquidity: bar volume strictly greater than ratio x SMA of the previous vol_ma bars (trigger bar excluded)
    ratio = float(r.volume.ratio_min)
    ma = sn.vol_ma20_prev if sn is not None else None
    if not ctx.volume_known or ma is None or ma <= 0:
        conds["volume"] = Condition("volume", "volume or its 20-bar average unavailable", None, float(b.v), None)
    else:
        conds["volume"] = Condition(
            "volume", f"volume {b.v:,} = {b.v / ma:.2f}x its 20-bar average {ma:,.0f} (min {ratio:g}x)", b.v > ratio * ma, float(b.v), ratio * ma)

    # C6 volatility: ATR14 at or above max(pct of price, per-symbol absolute floor)
    if a is None:
        conds["atr"] = Condition("atr", "5m ATR unavailable", None, None, None)
    else:
        floor_ = max(float(r.atr.min_pct_of_price) / 100.0 * b.c, _lookup(r.atr.min_abs_by_symbol, ctx.symbol, 0.0))
        conds["atr"] = Condition("atr", f"5m ATR {a:.2f} >= minimum {floor_:.2f}", a >= floor_, a, floor_)

    # C7 window (bar-close time, inclusive) and C8 cooldown
    w_ok = window_open(ctx.ts_close, r)
    conds["window"] = Condition(
        "window", f"bar close {ts.strftime('%H:%M')} IST within {r.window.start}-{r.window.end}", w_ok, None, None)
    cd_until = to_ist(st.cooldown_until) if st.cooldown_until is not None else None
    in_cd = cd_until is not None and ts < cd_until
    if cd_until is None:
        conds["cooldown"] = Condition("cooldown", "no cooldown active", True, 0.0, float(r.cooldown.minutes))
    else:
        remaining = max((cd_until - ts).total_seconds() / 60.0, 0.0)
        conds["cooldown"] = Condition(
            "cooldown", f"cooldown {remaining:.0f} min left of {r.cooldown.minutes:g}" if in_cd else f"cooldown over since {cd_until.strftime('%H:%M')}",
            not in_cd, remaining, float(r.cooldown.minutes))

    # T-312 price-action pre-filter (appended, not part of CONDITION_ORDER): CE only while Rising, PE only while Falling vs PDC,
    # optionally with a breakout/breakdown tag. Unknown inputs -> ok None -> not satisfied (fail closed).
    pf = ctx.prefilter
    if pf is not None and pf.get("enabled"):
        ok = pf.get("ce" if s > 0 else "pe")
        chg, mv = pf.get("change_pct"), float(pf.get("min_move_pct") or 0.0)
        need = f"{'>=' if s > 0 else '<='} {'+' if s > 0 else '-'}{mv:g}%"
        tag_need = (" and BREAKOUT_PDH/ORB_UP" if s > 0 else " and BREAKDOWN_PDL/ORB_DOWN") if pf.get("require_tag") else ""
        if chg is None:
            lbl = "pre-filter inputs unavailable (PDC or price)"
        else:
            lbl = f"pre-filter: {chg:+.2f}% vs PDC (need {need}{tag_need}; tag {pf.get('tag') or 'none'})"
        conds["prefilter"] = Condition("prefilter", lbl, ok if isinstance(ok, bool) else None, chg,
                                       (mv if s > 0 else -mv))

    # T-303 optional candidate filters (all OFF by default -> no extra condition). Trigger-time only, so arming is unchanged.
    extra = filters_mod.conditions(ctx.filters, s, b.c, a)
    for c in extra:
        conds[c.id] = c

    ordered = (tuple(conds[k] for k in CONDITION_ORDER) + ((conds["prefilter"],) if "prefilter" in conds else ())
               + tuple(extra))
    unknown = tuple(c.id for c in ordered if c.ok is None)

    def yes(*ids: str) -> bool:
        return all(conds[i].ok is True for i in ids)

    macro_ok: Optional[bool]
    if conds["macro_ema200_15m"].ok is False or conds["macro_rsi_60m"].ok is False:
        macro_ok = False
    elif yes("macro_ema200_15m", "macro_rsi_60m"):
        macro_ok = True
    else:
        macro_ok = None

    # T375-F10: a trigger bar with a NaN / +-inf price or volume is not a reading (an infinite open makes any body
    # "big", an infinite volume beats any average): the bar is unknown, so the setup neither arms nor triggers on it.
    bad_bar = [k for k in ("o", "h", "l", "c", "v") if _nonfinite(getattr(b, k))]
    if bad_bar:
        conds["bar_data"] = Condition("bar_data", f"5m bar {'/'.join(bad_bar)} not a finite number", None, None, None)
        ordered = ordered + (conds["bar_data"],)
        unknown = unknown + ("bar_data",)

    base = yes("macro_ema200_15m", "macro_rsi_60m", "pdc", *(("prefilter",) if "prefilter" in conds else ()))
    arm_ok = base and touch_seen and zone_seen and not bad_bar
    trigger_ok = (arm_ok and yes("big_candle", "rsi_cross", "volume", "atr", "window", "cooldown", *(c.id for c in extra)))

    # invalidation = structural extreme of the pullback: CE lowest low / PE highest high from the first touch bar through
    # the evaluated bar (plus the extreme the state already holds while ARMED). Never moved by the engine.
    highs_lows: list[float] = []
    if touched_pairs:
        first_touch = touched_pairs[0][0].ts_open
        highs_lows += [(x.l if s > 0 else x.h) for x, _ in pairs if x.ts_open >= first_touch]
    highs_lows.append(b.l if s > 0 else b.h)
    if armed_here and st.touch_extreme is not None:
        highs_lows.append(st.touch_extreme)
    inval = min(highs_lows) if s > 0 else max(highs_lows)
    if _nonfinite(inval):
        trigger_ok = False      # T375-F10: no finite invalidation level, so no signal can be issued on it

    return Evaluation(side=side, arm_ok=arm_ok, trigger_ok=trigger_ok, touch=touch_seen, zone_visited=zone_seen,
                      conditions=ordered, invalidation=inval, macro_ok=macro_ok, window_ok=w_ok,
                      in_cooldown=in_cd, unknown=unknown)


def invalidation_quality(trigger_close: float, invalidation: float, atr: Optional[float]) -> str:
    """'NARROW' / 'WIDE' / 'OK' / 'UNKNOWN' label for the risk distance in ATR units (informational only)."""
    if atr is None or atr <= 0:
        return "UNKNOWN"
    risk = abs(trigger_close - invalidation) / atr
    if risk < NARROW_RISK_ATR:
        return "NARROW"
    if risk > WIDE_RISK_ATR:
        return "WIDE"
    return "OK"
