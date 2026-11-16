"""Index expansion (owner 16 Nov 2026: "the breakout/breakdown watch does not cover INDICES, we must fix this"): the
options lane's row source ``index_expansion`` ("Index breakout/breakdown", EXPERIMENTAL), both sides, on every index
root with a recorded option chain.

Why (local-data/live-checks/2026-11-16-index-signal-timing.md): 26 index moves of 0.4 % or more on 16 Nov, 6 caught.
Every index used NIFTY's regime, the put rules paused about 30 minutes around a regime change, no intraday call rule
existed (the index level row fires once, on the previous day's high) and the level rows ended on a failed read.

The trigger, CE (PE is the mirror), judged on each closed 5-minute candle of the index (today's 1-minute bars by the one
resampler, whole candles only) from ``start_after_minutes`` after the open:

* the close is above at least one of ``levels``: the session high before this candle, the opening-range high (the
  first ``opening_range_minutes``, once complete) or the recent swing (the highest of the last ``swing_closes``
  closes); the level is the highest one broken (its invalidation: a close back under it);
* expansion: the candle's range at least ``min_range_x`` x the index's own median 5-minute range FOR THAT TIME OF DAY
  (candles of the same ``bucket_minutes`` slot after the open in the last ``baseline_sessions`` earlier sessions; fewer
  than ``min_baseline_candles`` of them: no trigger). A small local baseline: develop held no shared time-of-day range
  profile on 16 Nov 2026 (collector/scanner.py has a volume profile only); move to one when it exists. No
  NIFTY-relative strength: an index is the market;
* the close in the top ``max_close_pct_of_range`` % of the candle;
* its OWN trend (never NIFTY's regime): on the index's own closed ``trend_minutes`` candles, a strong trend is ADX >=
  ``trend_adx_min`` and not falling on the last candle (``trend_needs_rising_adx``: a fading trend is not strong), the
  leading DI ahead by >= ``trend_di_gap`` and the fast average on the same side of the slow one. A call against the index's own strong DOWNtrend (a put against a strong uptrend) is skipped unless the candle is
  one of the ``reversal_classes`` (``engulfing``: its body covers the previous candle's opposite body; ``outside``: a
  higher high and a lower low than the previous candle, closing beyond its extreme on the side). A trend change never
  mutes anything (there is no transition state here).

Legs and re-arms: the first trigger of a side starts a leg; later triggers on the same side belong to it until the
price has closed back inside the leg's level (or broken out the other way) AND ``rearm_minutes`` have passed since the
leg began: then a new leg can alert again. One alert per leg; after a refusal the lane retries (fire.RETRIED_AFTER: our own failed read, a missed
close, a selection check, an alert never sent) up to ``retries`` more times on the leg's next triggering candle; at
most ``max_per_side_session`` alerts per index and side a session (only ALERTED decisions count: sent or still
confirming; one never sent frees its slot, record.decided_ids). Every value is UNCALIBRATED (config/ideas.yaml
option_lane.index_expansion, registry row rules.option_lane_index_expansion). Pure: candles and decisions are passed in.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.option_lane.fire import RETRIED_AFTER, TAKEN, Trigger, Window
from ideas.ideas.option_lane.watch import INDEX_EXPANSION, MODES, source_mode

CANDLE = timedelta(minutes=5)          # the trigger candle (config candle_minutes must say 5: the lane's index candle)
FAMILY = {"CE": "INDEX_BREAKOUT", "PE": "INDEX_BREAKDOWN"}
SIGN = {"CE": 1, "PE": -1}
LEVEL_KINDS = ("session", "opening_range", "swing")
LEVEL_WORDS = {"session": "session", "opening_range": "opening range", "swing": "recent swing"}
REVERSAL_CLASSES = ("engulfing", "outside")
MATURITIES = ("experimental", "shadow-validated", "approved")
MATURITY_WORDS = {"experimental": "EXPERIMENTAL", "shadow-validated": "SHADOW-VALIDATED", "approved": ""}
STRONG_UP, STRONG_DOWN, NO_STRONG = "strong uptrend", "strong downtrend", "no strong trend"
QUALIFIED_SCORE = 3.0   # its place in a close's ordering, equal to a qualified baseline row's "3 agree" (as shock's)
_NUMBERS = {"candle_minutes": (5, 5), "start_after_minutes": (0, 120), "opening_range_minutes": (5, 60),
            "swing_closes": (2, 50), "min_range_x": (1, 20), "bucket_minutes": (5, 60), "baseline_sessions": (1, 20),
            "min_baseline_candles": (1, 500), "max_close_pct_of_range": (0, 100), "trend_minutes": (5, 60),
            "trend_warm_days": (1, 30), "trend_adx_period": (2, 50), "trend_adx_min": (0, 100),
            "trend_di_gap": (0, 100), "trend_ema_fast": (2, 100), "trend_ema_slow": (3, 200), "rearm_minutes": (0, 240),
            "max_per_side_session": (1, 20), "retries": (0, 3)}
_STRIKES = ("atm", "itm")   # owner 16 Nov 2026: at the money or in the money (steps 1 = one strike in)


class ExpansionConfigError(ValueError):
    """option_lane.index_expansion is invalid: the source does nothing and says why (fails closed)."""


def settings(params: dict) -> dict | None:
    """``option_lane.index_expansion`` checked; None when absent or ``enabled: false`` (the lane exactly as before)."""
    block = ((params or {}).get("option_lane") or {}).get("index_expansion")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise ExpansionConfigError("option_lane index_expansion: enabled true or false")
    if not block["enabled"]:
        return None
    out: dict = {"enabled": True}
    for key, (low, high) in _NUMBERS.items():
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise ExpansionConfigError(f"option_lane index_expansion {key}: a number from {low} to {high}")
        out[key] = value
    if out["trend_ema_fast"] >= out["trend_ema_slow"]:
        raise ExpansionConfigError("option_lane index_expansion trend_ema_fast: below trend_ema_slow")
    levels = block.get("levels")
    if not isinstance(levels, list) or not levels or any(k not in LEVEL_KINDS for k in levels):
        raise ExpansionConfigError(f"option_lane index_expansion levels: some of {', '.join(LEVEL_KINDS)}")
    out["levels"] = tuple(dict.fromkeys(levels))
    if not isinstance(block.get("trend_needs_rising_adx"), bool):
        raise ExpansionConfigError("option_lane index_expansion trend_needs_rising_adx: true or false")
    out["trend_needs_rising_adx"] = block["trend_needs_rising_adx"]
    classes = block.get("reversal_classes")
    if not isinstance(classes, list) or any(k not in REVERSAL_CLASSES for k in classes):
        raise ExpansionConfigError(f"option_lane index_expansion reversal_classes: a list of {', '.join(REVERSAL_CLASSES)}")
    out["reversal_classes"] = tuple(dict.fromkeys(classes))
    if block.get("maturity") not in MATURITIES:
        raise ExpansionConfigError(f"option_lane index_expansion maturity: one of {', '.join(MATURITIES)}")
    out["maturity"] = block["maturity"]
    if (mode := source_mode(block, INDEX_EXPANSION)) is None:
        raise ExpansionConfigError(f"option_lane index_expansion mode: one of {', '.join(MODES)}")
    out["mode"] = mode
    rule = block.get("contract")
    steps = (rule or {}).get("steps", 0) if isinstance(rule, dict) else None
    if not isinstance(rule, dict) or rule.get("expiry") != "nearest" or rule.get("strike") not in _STRIKES \
            or isinstance(steps, bool) or not isinstance(steps, int) or not 0 <= steps <= 1 \
            or (rule["strike"] == "itm") != (steps == 1):
        raise ExpansionConfigError("option_lane index_expansion contract: expiry nearest (the lane's expiry rule), "
                                   "strike atm (steps 0) or itm (steps 1: one strike in the money)")
    out["contract"] = dict(rule)
    return out


def label(cfg: dict) -> str:
    return MATURITY_WORDS[cfg["maturity"]]


@dataclass(frozen=True)
class Hit:
    """One index candle that meets the trigger on one side (what ``hits`` found)."""
    root: str
    token: int
    side: str
    level: float
    level_kind: str
    close_at: datetime
    close: float
    high: float
    low: float
    range_x: float
    base_range: float
    close_pct: float
    trend: dict          # the index's own trend at the close (own_trend)
    reversal: str | None  # the reversal class that let it through a strong opposite trend (None: not needed)

    def facts(self) -> dict:
        return {"level": self.level, "level_kind": LEVEL_WORDS.get(self.level_kind, self.level_kind),
                "candle_close_at": self.close_at.isoformat(), "close": self.close, "high": self.high, "low": self.low,
                "range_x": round(self.range_x, 2), "normal_range": round(self.base_range, 2),
                "close_pct_of_range": round(self.close_pct, 1), "own_trend": self.trend,
                "reversal": self.reversal}

    def words(self) -> str:
        way = "breakdown" if self.side == "PE" else "breakout"
        extreme = "low" if self.side == "PE" else "high"
        trend = f"; own trend: {self.trend.get('state')}" if self.trend.get("state") else ""
        turn = f" ({self.reversal} reversal candle)" if self.reversal else ""
        return (f"Index {way} through the {LEVEL_WORDS.get(self.level_kind, self.level_kind)} {extreme} "
                f"{self.level:g}: range {self.range_x:.1f}x its normal for this time of day{turn}{trend}")


def _bucket(open_at: datetime, opened: datetime, minutes: int) -> int:
    return int((open_at - opened).total_seconds() // 60) // int(minutes)


def baseline(five_minute: list, day: date, cfg: dict, schedule=None) -> dict[int, tuple[float, int]]:
    """{time-of-day slot: (median 5-minute range, candles)} of the last ``baseline_sessions`` sessions before ``day``
    (``five_minute``: the index's 5-minute bars, ``ts`` = open; today's and later ones are ignored). The slot counts
    ``bucket_minutes`` from each session's open (shared.session.fetch_start: the era's open)."""
    by_day: dict[date, list] = {}
    for b in five_minute or ():
        d = b.ts.astimezone(shared.session.IST).date()
        if d < day and float(b.high) - float(b.low) > 0:
            by_day.setdefault(d, []).append(b)
    keep = sorted(by_day)[-int(cfg["baseline_sessions"]):]
    slots: dict[int, list[float]] = {}
    for d in keep:
        opened = shared.session.fetch_start(d, schedule=schedule)
        for b in by_day[d]:
            slots.setdefault(_bucket(b.ts, opened, cfg["bucket_minutes"]), []).append(float(b.high) - float(b.low))
    return {k: (statistics.median(v), len(v)) for k, v in slots.items()}


def own_trend(candles: list, cfg: dict) -> dict:
    """The index's own trend on its closed ``trend_minutes`` candles (oldest first): STRONG_UP when ADX >=
    ``trend_adx_min``, +DI ahead of -DI by >= ``trend_di_gap`` and the fast average above the slow; STRONG_DOWN the
    mirror; else NO_STRONG (too few candles too: an unknown trend never blocks)."""
    from shared.contracts import indicators as ind
    from shared.contracts import setup_evaluator as af
    from ideas.ideas.option_lane.qualify import trend_strength
    highs, lows, closes = [float(c.high) for c in candles], [float(c.low) for c in candles], [float(c.close) for c in candles]
    strength, plus, minus = trend_strength(highs, lows, closes, int(cfg["trend_adx_period"]))
    line = ind.adx(highs, lows, closes, int(cfg["trend_adx_period"])) if candles else []
    before = line[-2] if len(line) >= 2 else None
    fast = af.average_line("EMA", closes, int(cfg["trend_ema_fast"]))
    slow = af.average_line("EMA", closes, int(cfg["trend_ema_slow"]))
    gap = fast[-1] - slow[-1] if fast and slow and fast[-1] is not None and slow[-1] is not None else None
    out = {"state": NO_STRONG, "adx": None if strength is None else round(strength, 1),
           "adx_before": None if before is None else round(before, 1),
           "plus_di": None if plus is None else round(plus, 1), "minus_di": None if minus is None else round(minus, 1),
           "ema_gap": None if gap is None else round(gap, 2), "candles": len(candles)}
    if strength is None or plus is None or minus is None or gap is None or strength < cfg["trend_adx_min"]:
        return out
    if cfg["trend_needs_rising_adx"] and (before is None or strength < before):   # a fading trend is not strong
        return out
    if plus - minus >= cfg["trend_di_gap"] and gap > 0:
        out["state"] = STRONG_UP
    elif minus - plus >= cfg["trend_di_gap"] and gap < 0:
        out["state"] = STRONG_DOWN
    return out


def reversal(candle, previous, side: str) -> str | None:
    """The reversal class of ``candle`` on ``side`` against ``previous`` (None: none): ``engulfing`` (its body on the
    side covers the previous candle's opposite body) or ``outside`` (a higher high and a lower low, closing beyond the
    previous candle's extreme on the side)."""
    if previous is None:
        return None
    d = SIGN[side]
    o, c, po, pc = float(candle.open), float(candle.close), float(previous.open), float(previous.close)
    if d * (c - o) > 0 and d * (pc - po) < 0 and d * (c - po) >= 0 and d * (o - pc) <= 0:
        return "engulfing"
    beyond = float(previous.high) if d > 0 else float(previous.low)
    if float(candle.high) > float(previous.high) and float(candle.low) < float(previous.low) and d * (c - beyond) > 0:
        return "outside"
    return None


def hits(root: str, token: int, candles: list, base: dict, trend_at, opened: datetime, cfg: dict) -> list[Hit]:
    """Every candle of ``candles`` (today's closed whole 5-minute candles, oldest first: ``at`` = open) that meets the
    trigger, both sides, oldest first. ``base``: baseline(); ``trend_at(close_at)``: own_trend at that close."""
    out: list[Hit] = []
    start = opened + timedelta(minutes=cfg["start_after_minutes"])
    or_end = opened + timedelta(minutes=cfg["opening_range_minutes"])
    n_swing = int(cfg["swing_closes"])
    for i, last in enumerate(candles):
        close_at = last.at + CANDLE
        span = float(last.high) - float(last.low)
        if close_at < start or i == 0 or span <= 0:
            continue
        normal, count = base.get(_bucket(last.at, opened, cfg["bucket_minutes"]), (None, 0))
        if normal is None or count < cfg["min_baseline_candles"] or normal <= 0:
            continue
        range_x = span / normal
        if range_x < cfg["min_range_x"]:
            continue
        earlier = candles[:i]
        opening = [c for c in candles if c.at < or_end] if last.at >= or_end else []
        swing = earlier[-n_swing:] if len(earlier) >= n_swing else []
        close = float(last.close)
        for side, d in SIGN.items():
            pick = max if d > 0 else min
            levels = {"session": pick(float(c.high if d > 0 else c.low) for c in earlier),
                      "opening_range": pick((float(c.high if d > 0 else c.low) for c in opening), default=None),
                      "swing": pick((float(c.close) for c in swing), default=None)}
            broken = [(lvl, kind) for kind in cfg["levels"] if (lvl := levels[kind]) is not None and d * (close - lvl) > 0]
            if not broken:
                continue
            level, kind = (max if d > 0 else min)(broken)
            close_pct = ((float(last.high) - close) if d > 0 else (close - float(last.low))) / span * 100
            if close_pct > cfg["max_close_pct_of_range"]:
                continue
            trend = trend_at(close_at)
            against = STRONG_DOWN if d > 0 else STRONG_UP
            turn = None
            if trend.get("state") == against:
                turn = reversal(last, earlier[-1], side)
                if turn is None or turn not in cfg["reversal_classes"]:
                    continue
            out.append(Hit(root, int(token), side, round(level, 2), kind, close_at, close, float(last.high),
                           float(last.low), range_x, normal, close_pct, trend, turn))
    return out


def legs(found: list[Hit], candles: list, side: str, cfg: dict) -> list[list[Hit]]:
    """The legs of one side: a leg starts on a hit when none is open, or when, since the open leg began, the price
    closed back inside its level or broke out the other way (a hit on the other side), and ``rearm_minutes`` have
    passed since its first hit; every other hit joins the open leg (its retry candles)."""
    d, rearm = SIGN[side], timedelta(minutes=cfg["rearm_minutes"])
    at_close = {h.close_at: h for h in found if h.side == side}
    turned = {h.close_at for h in found if h.side != side}
    out: list[list[Hit]] = []
    current: list[Hit] | None = None
    back_inside = False
    for c in candles:
        close_at = c.at + CANDLE
        if current is not None and close_at > current[0].close_at and (
                d * (float(c.close) - current[0].level) <= 0 or close_at in turned):
            back_inside = True
        h = at_close.get(close_at)
        if h is None:
            continue
        if current is None or (back_inside and close_at - current[0].close_at >= rearm):
            current, back_inside = [h], False
            out.append(current)
        else:
            current.append(h)
    return out


def trigger_id(session: date, root: str, side: str, close_at: datetime) -> str:
    return stable_id("option_lane", session.isoformat(), INDEX_EXPANSION, FAMILY[side], root, side, close_at.isoformat())


def _trigger(h: Hit, session: date, cfg: dict) -> Trigger:
    signal = {"token": h.token, "expansion": h.facts(), "maturity": cfg["maturity"], "words": h.words()}
    return Trigger(trigger_id(session, h.root, h.side, h.close_at), h.root, h.side, FAMILY[h.side], INDEX_EXPANSION,
                   h.level, h.close_at, h.close, h.level, "Not graded", None, signal)


def alerted(found: list[Hit], side: str, decided: dict, session: date) -> int:
    """This index and side's alerts of the session (ALERTED in record.decided_ids: sent or still confirming; in paper
    mode its paper decisions, fire.TAKEN)."""
    return sum(1 for h in found if h.side == side and decided.get(trigger_id(session, h.root, side, h.close_at)) in TAKEN)


def triggers(found: list[Hit], candles: list, decided: dict, session: date, at: datetime, win: Window,
             cfg: dict) -> list[Trigger]:
    """This close's triggers of one index (``found``: its hits of the session, ``candles``: its closed candles).
    Per side, in each leg: the first hit; after a RETRIED_AFTER refusal the leg's next hit, up to ``retries`` more; an
    alert or any other refusal ends the leg. Nothing once the side holds ``max_per_side_session`` alerts. Inside the
    window and closed by ``at`` only."""
    out = []
    for side in SIGN:
        if alerted(found, side, decided, session) >= cfg["max_per_side_session"]:
            continue
        for leg in legs(found, candles, side, cfg):
            tries = 0
            for h in leg:
                state = decided.get(trigger_id(session, h.root, side, h.close_at))
                if state is None:
                    if win.start <= h.close_at <= win.end and h.close_at <= at:
                        out.append(_trigger(h, session, cfg))
                    break
                if state not in RETRIED_AFTER or tries >= cfg["retries"]:
                    break
                tries += 1
    return out
