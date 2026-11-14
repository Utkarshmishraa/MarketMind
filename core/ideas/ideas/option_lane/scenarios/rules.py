"""The scenarios' initial qualification (MM-MVP-014, owner 11 Nov 2026): closed bars only, every condition recorded.

Each rule reads one underlying's View (view.py: today's closed candles of the scenario's ``timeframe_minutes``, the
session VWAP, the trend reading's ADX / DI / EMA gap, the previous day, the opening range) for ONE side and returns
its conditions in three groups:

* ``trigger``: the event (all must pass; when it is not met the scenario saw nothing and nothing is recorded);
* ``filters``: the qualification (all must pass);
* confirmations (evaluate.py, ``min_confirmations`` of ``confirmations`` must pass).

Each condition: {name, passed (True / False / None = no data), value, threshold, why}. The values a rule compares are
the entry's ``qualification`` block (registry; a range rule has its own ``ce`` and ``pe`` blocks). Bearish rules are
written as their own logic, never as a mirror of a bullish one: a trend day short asks for an open near the high and a
break of the opening range, a pullback short asks for falling closes after a swing high inside a bullish trend.

    B2  bullish pullback completion (CE): an up trend (ADX, DI, EMA), a pullback of min..max % from the swing high,
        then a recovery confirmation: a green candle closing above the previous candle's high;
    B3  bullish breakout / reversal (CE): ``breakout``: a tight base (range <= max %) closed above by min %;
        ``reversal``: a session low made inside the window after a drop of min % from the open, then a close above
        the timeframe EMA and above the window's last two highs;
    S1  bearish trend day (PE): ADX with -DI leading, EMA gap down, an open within open_near_high_pct of the session high,
        a close below the opening range low, falling highs, and a close below the last ``lookback`` lows;
    S2A pullback short inside a bullish market (PE): the trend still up (EMA gap), a drop of min..max % from the swing
        high, ``min_red_candles`` falling closes and a red candle closing below the previous low;
    S2B pullback completion (CE): after a drop of min..max % that took the price under VWAP (the timeframe EMA when an
        index has no VWAP), a higher low and the first close back above it;
    S3  bearish breakdown after consolidation (PE), variants ``direct`` (a close min % under a tight base), ``retest``
        (a break, a retest of the base low from below that closes under it, then a close under the break's close) and
        ``failed_upside`` (a poke above the base high that closed back inside, then a close under the base middle);
    R1  range mean reversion: a range of min..max % with ADX under adx_max; CE a rejection near the low (green, close
        up, under the middle), PE near the high (red, close down, over the middle);
    R2  consolidation breakout: the 15 / 30 / 60 minutes before the candle inside max % and the candle closing min %
        beyond (CE above, PE below), the candle's volume >= volume_mult x the base's where volume exists;
    R3  failed breakout / breakdown: CE a candle that pierced a reference low (previous day, opening range) and closed
        back above it, then a close above it and above the previous high; PE the failed break of a reference high.

Pure: a View in, conditions out.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ideas.ideas.option_lane.fire import SIGN   # CE = +1, PE = -1: the direction of a comparison (one copy)


@dataclass(frozen=True)
class RuleResult:
    trigger: list = field(default_factory=list)
    filters: list = field(default_factory=list)
    invalidation: float | None = None
    variant: str | None = None


def cond(name: str, passed, value=None, threshold=None, why: str = "") -> dict:
    return {"name": name, "passed": passed, "value": value, "threshold": threshold, "why": why}


def _r(x, n: int = 2):
    return None if x is None else round(float(x), n)


def _pct(a: float, b: float) -> float:
    return (a - b) / b * 100 if b else 0.0


def _too_few(name: str, have: int, need: int) -> RuleResult:
    return RuleResult([cond(name, None, have, need, f"{have} closed candles, {need} needed")])


def _trend(v, s: dict, q: dict, side: str, adx_key: str = "adx_min", gap_key: str = "di_gap") -> list:
    t = v.trend(s)
    d = SIGN[side]
    out = []
    if t.get("adx") is None:
        out.append(cond("adx", None, None, q[adx_key], t.get("why") or "too few closed candles"))
    else:
        out.append(cond("adx", t["adx"] >= q[adx_key], _r(t["adx"]), q[adx_key]))
    if t.get("plus_di") is None or t.get("minus_di") is None:
        out.append(cond("di_lead", None, None, q[gap_key], "no DI reading"))
    else:
        lead = d * (t["plus_di"] - t["minus_di"])
        out.append(cond("di_lead", lead >= q[gap_key], _r(lead), q[gap_key],
                        "+DI over -DI" if side == "CE" else "-DI over +DI"))
    return out


def _ema_gap(v, s: dict, want: int) -> dict:
    gap = v.trend(s).get("ema_gap")
    if gap is None:
        return cond("ema_trend", None, None, "up" if want > 0 else "down", "no EMA reading")
    return cond("ema_trend", want * gap > 0, _r(gap), "up" if want > 0 else "down", "fast EMA minus slow EMA")


def _vwap_side(v, s: dict, close: float, want: int, name: str = "vwap") -> dict:
    vw = v.session_vwap_now()
    if vw is None:
        return cond(name, "skip" if s["missing_vwap"] == "skip" else None, None, None,
                    "no volume: VWAP unavailable")
    return cond(name, want * (close - vw) > 0, _r(vw), "above" if want > 0 else "below")


# ------------------------------------------------------------------------------------------------------------- bullish
def b2(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    need = int(q["swing_candles"]) + 1
    if len(c) < need:
        return _too_few("pullback_window", len(c), need)
    last, prev, window = c[-1], c[-2], c[-need:-1]
    top = max(range(len(window)), key=lambda i: window[i].high)
    after = window[top + 1:]
    trigger = [cond("recovery_close", last.close > prev.high and last.close > last.open, _r(last.close), _r(prev.high),
                    "a green candle closing above the previous candle's high")]
    if not after:
        return RuleResult(trigger, [cond("pullback", False, None, None, "no candle after the swing high")])
    swing, low = window[top].high, min(b.low for b in after)
    depth = (swing - low) / swing * 100
    filters = [*_trend(v, s, q, side), _ema_gap(v, s, 1),
               cond("pullback_depth", q["min_pullback_pct"] <= depth <= q["max_pullback_pct"], _r(depth),
                    [q["min_pullback_pct"], q["max_pullback_pct"]], "% off the swing high"),
               _vwap_side(v, s, last.close, 1)]
    return RuleResult(trigger, filters, low)


def b3(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    results = []
    for variant in s.get("variants") or ("breakout", "reversal"):
        if variant == "breakout":
            need = int(q["base_candles"]) + 1
            if len(c) < need:
                results.append(RuleResult(_too_few("base", len(c), need).trigger, [], None, variant))
                continue
            base, last = c[-need:-1], c[-1]
            hi, lo = max(b.high for b in base), min(b.low for b in base)
            width = (hi - lo) / ((hi + lo) / 2) * 100
            trigger = [cond("close_above_base", last.close > hi * (1 + q["min_break_pct"] / 100), _r(last.close),
                            _r(hi * (1 + q["min_break_pct"] / 100)), "the base high plus min_break_pct")]
            filters = [cond("tight_base", width <= q["max_base_range_pct"], _r(width), q["max_base_range_pct"]),
                       _vwap_side(v, s, last.close, 1)]
            results.append(RuleResult(trigger, filters, lo, variant))
        else:
            need = int(q["reversal_window"]) + 1
            if len(c) < need:
                results.append(RuleResult(_too_few("reversal_window", len(c), need).trigger, [], None, variant))
                continue
            window, last = c[-need:-1], c[-1]
            session_low = min(b.low for b in c)
            drop = (c[0].open - session_low) / c[0].open * 100
            ema = v.candle_ema(s["timeframe_minutes"], s["ema_fast"])
            recent = max(b.high for b in window[-2:])
            trigger = [cond("close_above_recent_highs", last.close > recent, _r(last.close), _r(recent),
                            "above the last two candles' highs"),
                       cond("close_above_ema", None if ema is None else last.close > ema, _r(ema), None,
                            "the timeframe's fast EMA")]
            filters = [cond("low_in_window", min(b.low for b in window) <= session_low, _r(session_low), None,
                            "the session low made inside the window"),
                       cond("drop_from_open", drop >= q["min_drop_pct"], _r(drop), q["min_drop_pct"]),
                       _vwap_side(v, s, last.close, 1)]
            results.append(RuleResult(trigger, filters, session_low, variant))
    return _first(results)


# ------------------------------------------------------------------------------------------------------------- bearish
def s1(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    need = max(int(q["lookback"]), int(q["lower_high_candles"])) + 1
    if len(c) < need:
        return _too_few("trend_day", len(c), need)
    last, prior = c[-1], c[-int(q["lookback"]) - 1:-1]
    floor = min(b.low for b in prior)
    trigger = [cond("new_low_close", last.close < floor, _r(last.close), _r(floor),
                    f"under the last {int(q['lookback'])} candles' lows")]
    session_high = max(b.high for b in c)
    from_high = (session_high - c[0].open) / c[0].open * 100
    rng = v.opening_range(s["opening_range_minutes"])
    highs = [b.high for b in c[-int(q["lower_high_candles"]):]]
    filters = [*_trend(v, s, q, side), _ema_gap(v, s, -1),
               cond("open_near_high", from_high <= q["open_near_high_pct"], _r(from_high), q["open_near_high_pct"],
                    "% from the open to the session high"),
               cond("below_opening_range", None if rng is None else last.close < rng[1], _r(rng[1] if rng else None),
                    None, "under the opening range low" + v.opening_range_note()),
               cond("falling_highs", all(b <= a for a, b in zip(highs, highs[1:])), [_r(h) for h in highs], None),
               _vwap_side(v, s, last.close, -1)]
    return RuleResult(trigger, filters, max(highs))


def s2a(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    reds = int(q["min_red_candles"])
    need = max(int(q["swing_candles"]), reds + 1) + 1
    if len(c) < need:
        return _too_few("pullback_window", len(c), need)
    last, prev, window = c[-1], c[-2], c[-need:-1]
    swing = max(b.high for b in window)
    drop = (swing - last.close) / swing * 100
    closes = [b.close for b in c[-reds - 1:]]
    trigger = [cond("break_previous_low", last.close < prev.low and last.close < last.open, _r(last.close),
                    _r(prev.low), "a red candle closing under the previous candle's low"),
               cond("falling_closes", all(b < a for a, b in zip(closes, closes[1:])), [_r(x) for x in closes], reds)]
    filters = [_ema_gap(v, s, 1),
               cond("pullback_depth", q["min_drop_pct"] <= drop <= q["max_drop_pct"], _r(drop),
                    [q["min_drop_pct"], q["max_drop_pct"]], "% off the swing high: a pullback, not a reversal"),
               _vwap_side(v, s, last.close, -1)]
    return RuleResult(trigger, filters, max(b.high for b in c[-2:]))


def s2b(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    need = int(q["swing_candles"]) + 1
    if len(c) < need:
        return _too_few("pullback_window", len(c), need)
    last, prev, window = c[-1], c[-2], c[-need:-1]
    top = max(range(len(window)), key=lambda i: window[i].high)
    after = window[top + 1:]
    vw = v.session_vwap_now()
    line, line_name = (vw, "vwap") if vw is not None else (v.candle_ema(s["timeframe_minutes"], s["ema_fast"]), "fast EMA")
    if line is None:
        return RuleResult([cond("reclaim", None, None, None, "no VWAP and too few candles for the EMA")])
    trigger = [cond("reclaim", prev.close <= line < last.close, _r(last.close), _r(line),
                    f"the first close back above the {line_name}")]
    if not after:
        return RuleResult(trigger, [cond("pullback", False, None, None, "no candle after the swing high")])
    swing, low = window[top].high, min(b.low for b in after)
    drop = (swing - low) / swing * 100
    filters = [_ema_gap(v, s, 1),
               cond("pullback_depth", q["min_drop_pct"] <= drop <= q["max_drop_pct"], _r(drop),
                    [q["min_drop_pct"], q["max_drop_pct"]]),
               cond("went_under_line", low < line, _r(low), _r(line), f"the pullback went under the {line_name}"),
               cond("higher_low", last.low > low, _r(last.low), _r(low))]
    return RuleResult(trigger, filters, low)


def s3(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"]
    c = v.candles(s["timeframe_minutes"])
    n, w = int(q["base_candles"]), int(q["retest_window"])
    results = []
    for variant in s.get("variants") or ("direct", "retest", "failed_upside"):
        if variant == "direct":
            if len(c) < n + 1:
                results.append(RuleResult(_too_few("base", len(c), n + 1).trigger, [], None, variant))
                continue
            base, last = c[-n - 1:-1], c[-1]
        else:
            if len(c) < n + w + 1:
                results.append(RuleResult(_too_few("base", len(c), n + w + 1).trigger, [], None, variant))
                continue
            base, window, last = c[-n - w - 1:-w - 1], c[-w - 1:-1], c[-1]
        hi, lo = max(b.high for b in base), min(b.low for b in base)
        mid = (hi + lo) / 2
        width = (hi - lo) / mid * 100
        filters = [cond("tight_base", width <= q["max_base_range_pct"], _r(width), q["max_base_range_pct"]),
                   _vwap_side(v, s, last.close, -1)]
        if variant == "direct":
            level = lo * (1 - q["min_break_pct"] / 100)
            trigger = [cond("close_below_base", last.close < level, _r(last.close), _r(level))]
            results.append(RuleResult(trigger, filters, mid, variant))
        elif variant == "retest":
            breaks = [i for i, b in enumerate(window) if b.close < lo]
            j = breaks[0] if breaks else None
            retest = [b for b in window[j + 1:] if b.high >= lo * (1 - q["retest_tol_pct"] / 100) and b.close < lo] \
                if j is not None else []
            trigger = [cond("break", j is not None, None, _r(lo), "a close under the base low"),
                       cond("retest", bool(retest), None, q["retest_tol_pct"], "back up to the base low, closed under"),
                       cond("close_below_break", j is not None and last.close < window[j].close and last.close < last.open,
                            _r(last.close), _r(window[j].close) if j is not None else None)]
            stop = max(b.high for b in window[j:]) if j is not None else None
            results.append(RuleResult(trigger, filters, stop, variant))
        else:
            pokes = [b for b in window if b.high > hi and b.close <= hi]
            trigger = [cond("failed_upside", bool(pokes), None, _r(hi), "a poke above the base high closed back inside"),
                       cond("close_below_middle", last.close < mid, _r(last.close), _r(mid))]
            results.append(RuleResult(trigger, filters, max(b.high for b in pokes) if pokes else None, variant))
    return _first(results)


# --------------------------------------------------------------------------------------------------------------- range
def r1(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"][side.lower()]
    c = v.candles(s["timeframe_minutes"])
    need = int(q["range_candles"]) + 1
    if len(c) < need:
        return _too_few("range", len(c), need)
    rng, last, prev = c[-need:-1], c[-1], c[-2]
    hi, lo = max(b.high for b in rng), min(b.low for b in rng)
    mid = (hi + lo) / 2
    width = (hi - lo) / mid * 100
    edge = (hi - lo) * q["edge_pct"] / 100
    t = v.trend(s)
    if side == "CE":
        trigger = [cond("rejection_at_low", prev.low <= lo + edge and last.close > prev.close and last.close > last.open,
                        _r(prev.low), _r(lo + edge), "a green candle after a low near the range bottom"),
                   cond("under_middle", last.close < mid, _r(last.close), _r(mid))]
        stop = lo
    else:
        trigger = [cond("rejection_at_high", prev.high >= hi - edge and last.close < prev.close and last.close < last.open,
                        _r(prev.high), _r(hi - edge), "a red candle after a high near the range top"),
                   cond("over_middle", last.close > mid, _r(last.close), _r(mid))]
        stop = hi
    filters = [cond("range_width", q["min_width_pct"] <= width <= q["max_width_pct"], _r(width),
                    [q["min_width_pct"], q["max_width_pct"]]),
               cond("no_trend", None if t.get("adx") is None else t["adx"] < q["adx_max"], _r(t.get("adx")),
                    q["adx_max"], "ADX under the limit")]
    return RuleResult(trigger, filters, stop)


def r2(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"][side.lower()]
    c = v.candles(s["timeframe_minutes"])
    if not c:
        return _too_few("candle", 0, 1)
    last = c[-1]
    results = []
    for minutes in q["windows"]:
        start = last.at - _minutes(minutes)
        base = [b for b in v.minutes if start <= b.ts < last.at]
        if len(base) < minutes:
            results.append(RuleResult([cond("consolidation", None, len(base), minutes, "1-minute bars missing")],
                                      [], None, f"{minutes}m"))
            continue
        hi, lo = max(b.high for b in base), min(b.low for b in base)
        mid = (hi + lo) / 2
        width = (hi - lo) / mid * 100
        if side == "CE":
            level = hi * (1 + q["min_break_pct"] / 100)
            trigger = [cond("close_above", last.close > level, _r(last.close), _r(level))]
        else:
            level = lo * (1 - q["min_break_pct"] / 100)
            trigger = [cond("close_below", last.close < level, _r(last.close), _r(level))]
        base_volume = sum(b.volume or 0 for b in base)
        if base_volume > 0 and q["volume_mult"] > 0:
            per_candle = base_volume / minutes * s["timeframe_minutes"]
            volume = cond("volume", last.volume >= q["volume_mult"] * per_candle, _r(last.volume),
                          _r(q["volume_mult"] * per_candle))
        else:
            volume = cond("volume", "skip", None, None, "no volume (an index) or not judged")
        filters = [cond("consolidation", width <= q["max_width_pct"], _r(width), q["max_width_pct"]), volume]
        results.append(RuleResult(trigger, filters, mid, f"{minutes}m"))
    return _first(results)


def r3(v, s: dict, side: str) -> RuleResult:
    q = s["qualification"][side.lower()]
    c = v.candles(s["timeframe_minutes"])
    need = int(q["window"]) + 1
    if len(c) < need:
        return _too_few("window", len(c), need)
    window, last, prev = c[-need:-1], c[-1], c[-2]
    levels = []
    for name in q["levels"]:
        pair = v.previous_day() if name == "previous_day" else v.opening_range(s["opening_range_minutes"])
        if pair is not None:
            levels.append((name, pair[1] if side == "CE" else pair[0]))
    if not levels:
        return RuleResult([cond("reference_level", None, None, list(q["levels"]), "no previous day or opening range")])
    results = []
    for name, level in levels:
        if side == "CE":
            failed = [b for b in window if b.low < level <= b.close]
            note = v.opening_range_note() if name == "opening_range" else ""
            trigger = [cond("failed_breakdown", bool(failed), None, _r(level),
                            f"pierced the {name} low, closed back over{note}"),
                       cond("confirm_up", last.close > level and last.close > prev.high, _r(last.close), _r(prev.high))]
            stop = min(b.low for b in window)
        else:
            failed = [b for b in window if b.high > level >= b.close]
            note = v.opening_range_note() if name == "opening_range" else ""
            trigger = [cond("failed_breakout", bool(failed), None, _r(level),
                            f"pierced the {name} high, closed back under{note}"),
                       cond("confirm_down", last.close < level and last.close < prev.low, _r(last.close), _r(prev.low))]
            stop = max(b.high for b in window)
        results.append(RuleResult(trigger, [], stop, name))
    return _first(results)


def _minutes(n: int):
    from datetime import timedelta
    return timedelta(minutes=int(n))


def _first(results: list[RuleResult]) -> RuleResult:
    """The first variant whose trigger and filters all pass, else the first whose trigger passed, else the first."""
    def ok(conds):
        return all(c["passed"] in (True, "skip") for c in conds)
    for r in results:
        if r.trigger and ok(r.trigger) and ok(r.filters):
            return r
    for r in results:
        if r.trigger and ok(r.trigger):
            return r
    return results[0] if results else RuleResult([cond("variants", None, None, None, "no variant configured")])


RULES = {"B2": b2, "B3": b3, "S1": s1, "S2A": s2a, "S2B": s2b, "S3": s3, "R1": r1, "R2": r2, "R3": r3}
VARIANTS = {"B3": ("breakout", "reversal"), "S3": ("direct", "retest", "failed_upside")}
PER_SIDE = ("R1", "R2", "R3")
SIDES = {"B2": ("CE",), "B3": ("CE",), "S1": ("PE",), "S2A": ("PE",), "S2B": ("CE",), "S3": ("PE",)}
