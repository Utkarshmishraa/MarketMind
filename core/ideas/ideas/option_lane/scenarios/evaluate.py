"""One scenario on one underlying and side at one close (MM-MVP-014, 015), isolated from every other scenario.

``judge(scenario, view, side)`` gives an Outcome:

* ``NONE``: the trigger was not seen (nothing to record);
* ``NOT_QUALIFIED``: the trigger was seen, a filter or the confirmations failed: refused with every condition;
* ``SETUP``: trigger, filters and ``min_confirmations`` of the confirmations passed: the runner prices it;
* ``DATA``: the runtime data cannot be judged (too few closed candles, no invalidation level): refused with the reason;
* ``UNAVAILABLE``: the scenario's own code failed: refused with the error's name; the other scenarios carry on.

A missing research sample never blocks (MM-MVP-015): it is a warning on the audit. Pure: a View in, an Outcome out.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from ideas.ideas.option_lane.scenarios import rules
from ideas.ideas.option_lane.scenarios.registry import Scenario

NONE, NOT_QUALIFIED, SETUP, DATA, UNAVAILABLE = "NONE", "NOT_QUALIFIED", "SETUP", "DATA", "UNAVAILABLE"


@dataclass(frozen=True)
class Outcome:
    scenario: Scenario
    root: str
    side: str
    kind: str
    reason: str
    variant: str | None = None
    conditions: dict = field(default_factory=dict)   # {trigger: [...], filters: [...], confirmations: [...], ...}
    candle_close: object = None                     # the judged candle's close (aware datetime)
    spot: float | None = None                        # its close
    invalidation: float | None = None                # the underlying level that ends the setup
    warnings: tuple = ()


def _ok(c: dict) -> bool:
    return c["passed"] is True or c["passed"] == "skip"


def confirmations(view, s: dict, side: str, last) -> list[dict]:
    """The scenario's listed confirmations (registry.CONFIRMATIONS), each on the judged candle."""
    d = rules.SIGN[side]
    out = []
    t = view.trend(s)
    for name in s["confirmations"]:
        if name == "vwap_side":
            out.append(rules._vwap_side(view, s, last.close, d, "vwap_side"))
        elif name == "ema_side":
            gap = t.get("ema_gap")
            out.append(rules.cond(name, None if gap is None else d * gap > 0, rules._r(gap), None))
        elif name == "di_side":
            p, m = t.get("plus_di"), t.get("minus_di")
            out.append(rules.cond(name, None if p is None or m is None else d * (p - m) > 0,
                                  None if p is None or m is None else rules._r(p - m), None))
        elif name == "candle_body":
            span = last.high - last.low
            body = d * (last.close - last.open) / span * 100 if span > 0 else 0.0
            out.append(rules.cond(name, body >= s["min_body_pct"], rules._r(body), s["min_body_pct"],
                                  "% of the candle's range, on the side"))
        elif name == "market_side":
            move = t.get("market_move")
            out.append(rules.cond(name, None if move is None else d * move > 0, move, None, "NIFTY since the open"))
    return out


def judge(scenario: Scenario, view, side: str) -> Outcome:
    s = scenario.settings
    warnings = () if s.get("research_sample") else ("no research sample recorded: experimental evidence only",)
    try:
        result = rules.RULES[scenario.scenario_id](view, s, side)
        candles = view.candles(s["timeframe_minutes"])
        if not candles or any(c["passed"] is None for c in result.trigger):
            why = "; ".join(c["why"] for c in result.trigger if c["passed"] is None) or "no closed candle"
            return Outcome(scenario, view.root, side, DATA, f"{scenario.scenario_id}: cannot judge yet: {why}",
                           result.variant, {"trigger": result.trigger}, warnings=warnings)
        last = candles[-1]
        close_at = last.at + timedelta(minutes=s["timeframe_minutes"])
        base = dict(variant=result.variant, candle_close=close_at, spot=float(last.close), warnings=warnings)
        if not all(_ok(c) for c in result.trigger):
            return Outcome(scenario, view.root, side, NONE, "trigger not seen",
                           conditions={"trigger": result.trigger}, **base)
        confirms = confirmations(view, s, side, last)
        passed = sum(1 for c in confirms if c["passed"] is True)
        conditions = {"trigger": result.trigger, "filters": result.filters, "confirmations": confirms,
                      "confirmations_passed": passed, "min_confirmations": s["min_confirmations"]}
        failed = [c for c in result.filters if not _ok(c)]
        if failed or passed < s["min_confirmations"]:
            words = "; ".join(f"{c['name']} {c['why'] or 'failed'}" if c["passed"] is not None
                              else f"{c['name']} no data ({c['why']})" for c in failed)
            if passed < s["min_confirmations"]:
                words = "; ".join(x for x in (words, f"{passed} of {s['min_confirmations']} confirmations") if x)
            return Outcome(scenario, view.root, side, NOT_QUALIFIED, f"Not alerted: {scenario.scenario_id} {words}",
                           conditions=conditions, invalidation=result.invalidation, **base)
        if result.invalidation is None or (side == "CE") != (result.invalidation < last.close):
            return Outcome(scenario, view.root, side, DATA,
                           f"{scenario.scenario_id}: no invalidation level on the right side of the price",
                           conditions=conditions, invalidation=result.invalidation, **base)
        return Outcome(scenario, view.root, side, SETUP, f"{scenario.scenario_id} qualified", conditions=conditions,
                       invalidation=float(result.invalidation), **base)
    except Exception as exc:   # one scenario's failure never stops another (MM-MVP-015); refused with its reason
        return Outcome(scenario, view.root, side, UNAVAILABLE,
                       f"{scenario.scenario_id} unavailable: {type(exc).__name__}: {exc}", warnings=warnings)
