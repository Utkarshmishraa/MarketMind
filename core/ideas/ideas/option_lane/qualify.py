"""Stage 3b: the qualification step (T-3291, owner 10 Nov 2026: "too many alerts reaching the desk ... make sure the list is
short and only qualified alerts reach the desk").

Before a trigger is priced, it is scored on its underlying's bars at the trigger candle's close: closed candles only, no
bar opened at or after that close is read (``setup_evaluator.KnownBars`` cuts the series there). Each component agrees with the
trigger's side (CE up, PE down), disagrees, or has no data (counted as not agreeing):

* ``adx``: Wilder ADX(``adx_period``) on the qualification candles at least ``adx_min``, with +DI over -DI for a CE (under
  for a PE): a trend, and on the trigger's side;
* ``supertrend``: Supertrend(``supertrend_period``, ``supertrend_multiplier``) direction on the trigger's side;
* ``breakout``: the trigger candle's close beyond the previous session's high (CE) / low (PE) or beyond the opening range
  (the first ``opening_range_minutes`` of the session); a list or index row's level IS the previous day's level, so its
  trigger agrees by construction (the lane's watch level, reused). T-3513: that reading restates the trigger, so it is
  marked ``independent: False`` and ``judge`` does not count it as a confirmation (see the rule below);
* ``ema``: the fast average (``ema_average`` EMA or DEMA, the My strategies' own line, shared.contracts.setup_evaluator.average_line)
  over the slow one on the trigger's side, on the qualification candles;
* ``fisher``: Ehlers' Fisher transform(``fisher_period``) rising (CE) / falling (PE) on the last closed candle;
* ``edge``: the trigger's own grade is Proven or Small edge (the research library's one grader, backtest.research_rules);
* ``market``: NIFTY's move since the session's first bar, up to the trigger candle's close, on the trigger's side (the
  alert filter's "NIFTY since the open with the idea" reading, shared.contracts.setup_evaluator extras.nifty).

Rule (config/ideas.yaml ``option_lane.qualification``): at least ``min_agree`` of the ``components`` counted agree, and every
component in ``required`` agrees. T-3513: a reading that is the trigger itself (a list / index row's breakout) is no
independent confirmation: it is left out of the count and the bar drops by one, so "3 of [adx, breakout, ema, market]"
reads, for a level row, "2 of 3 independent (ADX, average, NIFTY); the breakout is the trigger itself" - the same rows
pass as before (no replay evidence picks a replacement measure yet), the card no longer claims three confirmations. The score is the number agreeing (ADX the tie-break) and ranks one close's qualified
triggers for the session's short list (runner: ``max_alerts_per_session``). Every value is UNCALIBRATED until a replay
proves it (settings registry). Pure: bars in, a verdict out; nothing here reads a file or a clock.

Regime router (T-3291, owner 10 Nov 2026: "the system knows when to trade, which rule to use, and when to stay out"):
with ``by_regime`` the rule is chosen by NIFTY's regime at the trigger close, from the live classifier
(ideas.ideas.regime_window.regime_at: ideas.ideas.regime.classify_regime on NIFTY's CLOSED 5-minute bars, the
classifier the qualification matrix split its 13 recorded days by; T-3377: owned by ideas, the replay imports it). Each regime block overrides the rule keys of the
base (``RULE_KEYS``); ``off`` = no lane alert in that regime (REFUSED, check ``regime``); an unknown regime (no closed
bars, no snapshot, a label with no trend meaning) fails closed the same way. Without ``by_regime`` the single rule runs
as before. Parity (owner 10 Nov 2026: "the same 260 closed 5-minute NIFTY bars as replay"): the classifier reads exactly
the last ``regime_bars`` CLOSED NIFTY 5-minute bars at the trigger close through the replay's own preparation
(ideas.ideas.regime_window.prepare + classifier_window); fewer is unknown, refused "fewer than N closed NIFTY 5-minute
bars". The runner asks for the bars by count (qualify_read.nifty_regime_bars). Evidence: local-data/reviews/2026-11-10-qualification-matrix-BASELINE.md (SIMULATED, UNCALIBRATED).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Sequence

from shared.contracts.engine_bars import FIRST_BAR_PROVISIONAL, first_bar_provisional

OR_PROVISIONAL = f"opening range {FIRST_BAR_PROVISIONAL}"   # T-3594: beside a breakout read on a provisional first bar
COMPONENTS = ("adx", "supertrend", "breakout", "ema", "fisher", "edge", "market")
QUALIFICATION = "qualification"     # the lane log's failed_check of a trigger that did not qualify
LIST_FULL = "daily_list_full"       # the lane log's failed_check of a qualified trigger past the session's short list
REGIME = "regime"                   # the lane log's failed_check of a trigger refused by NIFTY's regime (router)
REGIMES = ("uptrend", "downtrend", "sideways")
# the classifier's gate label in the owner's words (owner 10 Nov 2026: uptrend, downtrend or sideways)
REGIME_WORDS = {"TREND_UP": "uptrend", "TREND_DOWN": "downtrend", "RANGE": "sideways", "unknown": "unknown"}
RULE_KEYS = ("components", "required", "min_agree", "adx_min", "min_di_gap")   # what a regime block may change
OFF_WORDS = {"downtrend": "NIFTY in a downtrend: no tested rule makes money here",
             "sideways": "NIFTY sideways: this month's alerts in a sideways market mostly hit the stop"}   # owner 9 Dec 2026 (ideas.yaml by_regime)
EDGE_GRADES = frozenset({"Proven", "Small edge"})   # my_strategies.GRADES of research_rules PROVEN / SMALL EDGE
WORDS = {"adx": "ADX", "supertrend": "Supertrend", "breakout": "breakout", "ema": "average", "fisher": "Fisher",
         "edge": "graded edge", "market": "NIFTY"}
_NUMBERS = {"timeframe_minutes": (1, 60), "min_agree": (0, len(COMPONENTS)), "adx_period": (2, 50), "adx_min": (0, 100),
            "supertrend_period": (2, 50), "supertrend_multiplier": (0.5, 10), "ema_fast": (2, 100), "ema_slow": (3, 200),
            "fisher_period": (2, 50), "opening_range_minutes": (1, 120), "warm_days": (1, 60),
            "regime_bars": (50, 2000)}


class QualifyConfigError(ValueError):
    """option_lane.qualification is invalid: the lane fails closed (no alert) and says why."""


def settings(params: dict) -> dict | None:
    """The qualification settings, or None when ``option_lane.qualification`` is absent or ``enabled: false``."""
    block = ((params or {}).get("option_lane") or {}).get("qualification")
    if block is None or (isinstance(block, dict) and block.get("enabled") is False):
        return None
    if not isinstance(block, dict) or block.get("enabled") is not True:
        raise QualifyConfigError("option_lane qualification: enabled true or false")
    out: dict = {"enabled": True}
    for key, (low, high) in _NUMBERS.items():
        value = block.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                or not low <= value <= high:
            raise QualifyConfigError(f"option_lane qualification {key}: a number from {low} to {high}")
        out[key] = value
    # optional count limits (owner 10 Nov 2026: the list is short because only the strongest pass, not by a count;
    # absent = no limit): at most this many lane alerts a session / a close, best score first
    for key in ("max_alerts_per_session", "max_alerts_per_close"):
        value, low, high = block.get(key), 1, 1000
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high):
            raise QualifyConfigError(f"option_lane qualification {key}: absent, or a whole number from {low} to {high}")
        out[key] = value
    for key in ("components", "required"):
        names = block.get(key)
        if not isinstance(names, list) or any(n not in COMPONENTS for n in names):
            raise QualifyConfigError(f"option_lane qualification {key}: a list of {', '.join(COMPONENTS)}")
        out[key] = tuple(dict.fromkeys(names))
    if not set(out["required"]) <= set(out["components"]) or out["min_agree"] > len(out["components"]):
        raise QualifyConfigError("option_lane qualification: required within components, min_agree at most their count")
    if block.get("ema_average") not in ("EMA", "DEMA") or out["ema_fast"] >= out["ema_slow"]:
        raise QualifyConfigError("option_lane qualification ema_average EMA or DEMA, ema_fast below ema_slow")
    out["ema_average"] = block["ema_average"]
    gap = block.get("min_di_gap", 0)   # optional: +DI must lead -DI (CE; the mirror for PE) by more than this
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not 0 <= gap <= 100:
        raise QualifyConfigError("option_lane qualification min_di_gap: absent, or a number from 0 to 100")
    out["min_di_gap"] = gap
    out["by_regime"] = _by_regime(block) if block.get("by_regime") is not None else None
    out["version"] = version(block)
    return out


def version(block: dict) -> str:
    """The rule's version: a short hash of the whole qualification block as configured (any change, a new version)."""
    text = json.dumps(block, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _by_regime(block: dict) -> dict:
    """{regime: the full settings of its rule | None (off)}: each block is the base with its RULE_KEYS overridden and
    checked by the same validation; every regime must be named."""
    table = block["by_regime"]
    if not isinstance(table, dict) or set(table) != set(REGIMES):
        raise QualifyConfigError(f"option_lane qualification by_regime: exactly {', '.join(REGIMES)}")
    out = {}
    for name in REGIMES:
        entry = table[name]
        if entry is False or entry == "off":
            out[name] = None
            continue
        if not isinstance(entry, dict) or not entry or set(entry) - set(RULE_KEYS):
            raise QualifyConfigError(f"option_lane qualification by_regime {name}: off, or some of {', '.join(RULE_KEYS)}")
        merged = {k: v for k, v in block.items() if k != "by_regime"}
        merged.update(entry)
        rule = settings({"option_lane": {"qualification": merged}})
        rule["name"] = f"{name}: " + rule_words(rule)
        out[name] = rule
    return out


def rule_words(cfg: dict) -> str:
    """'3 of [adx, breakout, ema, market], ADX 20, DI gap 10' (the rule's name in the log)."""
    words = f"{int(cfg['min_agree'])} of [{', '.join(cfg['components'])}], ADX {cfg['adx_min']:g}"
    words += f", DI gap {cfg['min_di_gap']:g}" if cfg.get("min_di_gap") else ""
    return words + (f", {', '.join(cfg['required'])} required" if cfg.get("required") else "")


def regime_of(five_minute: Sequence, at: datetime, bars: int) -> tuple[str, dict]:
    """NIFTY's regime at ``at`` in the owner's words (uptrend / downtrend / sideways / unknown) and the classifier's
    inputs, from exactly the last ``bars`` (``regime_bars``) NIFTY 5-minute bars CLOSED by ``at``
    (ideas.ideas.regime_window.regime_at: the replay's own preparation and classifier); fewer is unknown."""
    from ideas.ideas.regime_window import regime_at
    if not five_minute:
        return "unknown", {"why": "no NIFTY 5-minute bars"}
    label, inputs = regime_at(list(five_minute), at, bars)
    return REGIME_WORDS.get(label, "unknown"), {**inputs, "label": label}


def closed_bars(five_minute: Sequence, at: datetime) -> int:
    """How many of ``five_minute`` (one bar per open) are CLOSED by ``at``: the runner's count while it walks back."""
    from ideas.ideas.regime_window import prepare
    return sum(1 for c in prepare(list(five_minute)) if c.close_time <= at)


def route(cfg: dict, regime: str | None, inputs: dict | None) -> tuple[dict | None, dict]:
    """The rule for ``regime`` (None: no lane alert) and the routing facts every log row carries."""
    facts = {"regime": regime, "classifier_inputs": inputs, "version": cfg.get("version")}
    table = cfg.get("by_regime")
    if table is None:
        return cfg, {**facts, "rule": "single: " + rule_words(cfg)}
    rule = table.get(regime)
    if rule is None:
        return None, {**facts, "rule": f"{regime}: off" if regime in table else "unknown regime: fail closed"}
    return rule, {**facts, "rule": rule["name"]}


def refused_by_regime(regime: str, facts: dict) -> "Qualification":
    """The verdict of a trigger the router stops: an ``off`` regime (downtrend) or an unknown one (fail closed)."""
    if regime in OFF_WORDS:
        why = OFF_WORDS[regime]
    elif regime in REGIMES:
        why = f"NIFTY {regime}: this regime has no lane rule"
    elif (facts.get("classifier_inputs") or {}).get("closed_bars") is not None:
        why = facts["classifier_inputs"]["why"]   # "fewer than 260 closed NIFTY 5-minute bars" (counted)
    elif (facts.get("classifier_inputs") or {}).get("classifier"):
        # replay 9 + 13 Nov 2026 09:20: the bars were all there and the classifier named a state the router has no rule
        # for (UNCERTAIN, BREAKOUT, ...; ideas.regime_vocab leaves them unmapped): still no alert, but never "no bars"
        inputs = facts["classifier_inputs"]
        read = f"{inputs['candles']} closed NIFTY 5-minute bars" if inputs.get("candles") else "the NIFTY 5-minute bars"
        why = (f"NIFTY's regime is uncertain (the classifier read {read} and said {inputs['classifier']}, "
               "which has no lane rule): no lane alert")
    else:
        why = "NIFTY's regime is unknown (no closed 5-minute bars to classify): no lane alert"
    return Qualification(False, 0.0, f"Not alerted: {why}", {**facts, "agree": 0, "passed": False, "refusal": why},
                         REGIME)


@dataclass(frozen=True)
class Qualification:
    passed: bool
    score: float                 # components agreeing (+ ADX / 1000 as the tie-break)
    words: str                   # "Qualified: 3 of 4 agree (ADX 27, Supertrend, breakout)" / "Not alerted: ..."
    facts: dict = field(default_factory=dict)   # {component: {agree, value, why}}, agree count, rule
    failed: str = QUALIFICATION                 # the lane log's failed_check when not passed (REGIME: the router)


def _hlc(rows) -> tuple[list[float], list[float], list[float]]:
    return [b.high for b in rows], [b.low for b in rows], [b.close for b in rows]


def _last(values: Sequence) -> float | None:
    return values[-1] if values and values[-1] is not None else None


def _part(agree: bool | None, value=None, why: str = "") -> dict:
    return {"agree": agree, "value": value, "why": why}


def trend_strength(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
                   period: int) -> tuple[float | None, float | None, float | None]:
    """(ADX, +DI, -DI) on the last candle: Wilder ADX (shared.contracts.indicators) and the research DMI
    (shared.contracts.indicators.dmi), the one reading of the ``adx`` component (the Next up scanner reads it too)."""
    from shared.contracts import indicators as ind
    plus, minus = ind.dmi(highs, lows, closes, period)
    return _last(ind.adx(highs, lows, closes, period)), _last(plus), _last(minus)


def components(trigger, bars: Sequence, cfg: dict, market: Sequence | None = None,
               first_bar: dict | None = None) -> dict[str, dict]:
    """Every component's reading of ``trigger`` on ``bars`` (the underlying's closed 15-minute history then today's
    1-minute bars, my_strategies.series_of), cut at the trigger candle's close. ``first_bar``: T-3594, the underlying's
    GET /bars first_bar block (None: not known); an opening range on a provisional first bar says so."""
    from shared.contracts import setup_evaluator as af
    from shared.contracts import indicators as ind
    d = 1 if trigger.side == "CE" else -1
    at = trigger.bar_close_at
    view = af.KnownBars(trigger.root, list(bars), at, {})
    candles = view.candles(int(cfg["timeframe_minutes"]))
    out: dict[str, dict] = {}
    highs, lows, closes = _hlc(candles)
    n = int(cfg["adx_period"])
    strength, plus, minus = trend_strength(highs, lows, closes, n)
    if strength is None or plus is None or minus is None:
        out["adx"] = _part(None, None, f"fewer than {2 * n} closed candles")
    else:
        side_ok = d * (plus - minus) > cfg.get("min_di_gap", 0)
        ok = strength >= cfg["adx_min"] and side_ok
        out["adx"] = {**_part(ok, round(strength, 1), "" if ok else f"below {cfg['adx_min']:g}"
                              if strength < cfg["adx_min"] else "the other side leads (DI)"),
                      "plus_di": round(plus, 2), "minus_di": round(minus, 2)}   # the DI pair (matrix re-scoring)
    way = _last(ind.supertrend(highs, lows, closes, int(cfg["supertrend_period"]), float(cfg["supertrend_multiplier"]))[1])
    out["supertrend"] = _part(None, None, "too few closed candles") if way is None else \
        _part(way == d, "up" if way == 1 else "down", "" if way == d else "against the side")
    out["breakout"] = _breakout(trigger, view.bars, at, d, cfg, first_bar)
    fast = _last(af.average_line(cfg["ema_average"], closes, int(cfg["ema_fast"])))
    slow = _last(af.average_line(cfg["ema_average"], closes, int(cfg["ema_slow"])))
    out["ema"] = _part(None, None, "too few closed candles") if fast is None or slow is None else \
        _part(d * (fast - slow) > 0, round(fast - slow, 2), "" if d * (fast - slow) > 0 else "the fast average is on the other side")
    line = ind.fisher(highs, lows, int(cfg["fisher_period"]))
    if len(line) < 2 or line[-1] is None or line[-2] is None:
        out["fisher"] = _part(None, None, "too few closed candles")
    else:
        rising = d * (line[-1] - line[-2]) > 0
        out["fisher"] = _part(rising, round(line[-1], 2), "" if rising else "turning against the side")
    out["edge"] = _part(trigger.grade in EDGE_GRADES, trigger.grade, "" if trigger.grade in EDGE_GRADES else "not graded an edge")
    out["market"] = _market(market, at, d)
    return out


def _breakout(trigger, bars: Sequence, at: datetime, d: int, cfg: dict, first_bar: dict | None = None) -> dict:
    if trigger.level is not None:   # a list / index row: its level is the previous day's high or low (watch.py)
        # T-3513: true by construction (the trigger IS the level crossing): not an independent confirmation
        return {**_part(True, trigger.level, "beyond the watch level"), "independent": False}
    from ideas.clock import IST
    rows = [b for b in bars if b.ts < at]
    if not rows:
        return _part(None, None, "no bars")
    day = at.astimezone(IST).date()
    before = [b for b in rows if b.session < day]
    levels = []
    if before:
        prev = before[-1].session
        last_day = [b for b in before if b.session == prev]
        levels.append(("previous day", max(b.high for b in last_day) if d > 0 else min(b.low for b in last_day)))
    session = [b for b in rows if b.session == day]
    if session:
        cut = session[0].ts + timedelta(minutes=int(cfg["opening_range_minutes"]))
        if at >= cut:
            opening = [b for b in session if b.ts < cut]
            levels.append(("opening range", max(b.high for b in opening) if d > 0 else min(b.low for b in opening)))
    if not levels:
        return _part(None, None, "no previous day or opening range yet")
    beyond = [name for name, level in levels if d * (trigger.spot - level) > 0]
    out = _part(bool(beyond), beyond[0] if beyond else None, "" if beyond else "inside the previous day and opening range")
    # T-3594: an opening range resting on the tick-built first bar (Kite's settled candle not read yet) says so
    if "opening range" in (beyond or [name for name, _ in levels]) and first_bar_provisional(first_bar):
        out["provisional"] = OR_PROVISIONAL
        if out["why"]:
            out["why"] += f" ({OR_PROVISIONAL})"
    return out


def _market(market: Sequence | None, at: datetime, d: int) -> dict:
    """NIFTY since the session's first bar (its open) to the last bar closed by ``at``, signed with the side."""
    from ideas.clock import IST
    day = at.astimezone(IST).date()
    rows = [b for b in market or () if b.ts < at and b.session == day]
    if not rows:
        return _part(None, None, "no NIFTY bars")
    move = round((rows[-1].close - rows[0].open) / rows[0].open * 100, 2)
    return _part(d * move > 0, move, "" if d * move > 0 else "moving the other way")


def judge(trigger, bars: Sequence, cfg: dict, market: Sequence | None = None, routed: dict | None = None,
          first_bar: dict | None = None) -> Qualification:
    """The rule on ``trigger``'s components: at least ``min_agree`` of ``components`` agree and every ``required`` one.
    ``routed``: the router's facts (regime, classifier inputs, rule name, version), kept in the verdict's facts.
    ``first_bar``: T-3594, the underlying's GET /bars first_bar block (components)."""
    parts = components(trigger, bars, cfg, market, first_bar)
    # T-3513: a reading that is the trigger itself (a list / index row's breakout) is not counted as a confirmation; the
    # bar drops by the votes it would have given, so the same rows pass and the words count only independent checks
    itself = [c for c in cfg["components"] if parts[c].get("independent") is False]
    counted = [c for c in cfg["components"] if c not in itself]
    agree = [c for c in counted if parts[c]["agree"] is True]
    given = sum(1 for c in itself if parts[c]["agree"] is True)
    need = max(int(cfg["min_agree"]) - given, 0)
    missing = [c for c in cfg["required"] if parts[c]["agree"] is not True]
    adx = parts["adx"]["value"] or 0.0
    score = len(agree) + given + min(float(adx), 99.0) / 1000.0   # the ranking is unchanged (T-3513: words only)
    passed = len(agree) >= need and not missing
    named = ", ".join(f"ADX {parts['adx']['value']:g}" if c == "adx" else
                      f"{WORDS[c]} ({parts[c]['provisional']})" if parts[c].get("provisional") else WORDS[c]
                      for c in agree) or "none"
    kind = " independent" if itself else ""
    note = "; " + ", ".join(f"the {WORDS[c]} is the trigger itself" for c in itself) if itself else ""
    facts = {"rule": f"{need} of {len(counted)}{kind}" + (f", {', '.join(cfg['required'])} required"
                                                          if cfg["required"] else ""),
             "agree": len(agree), "counted": list(counted), "score": round(score, 3), "parts": parts,
             **({"not_counted": itself} if itself else {}), **(routed or {}), "passed": passed}
    where = f" (NIFTY {routed['regime']})" if routed and cfg.get("name") else ""
    if passed:
        return Qualification(True, score, f"Qualified{where}: {len(agree)} of {len(counted)}{kind} agree ({named}){note}",
                             facts)
    why = "; ".join(f"{WORDS[c]} {parts[c]['why'] or 'no'}" for c in counted if parts[c]["agree"] is not True)
    words = f"Not alerted{where}: {len(agree)} of {len(counted)}{kind} agree (min {need}): {why}{note}"
    return Qualification(False, score, words, {**facts, "refusal": why})
