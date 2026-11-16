"""MM-MVP-019 (owner 11 Nov 2026): the audit of every lane decision, alert or refusal.

One dict per decision, stored with it (record._log: the lane log's quote_json ``audit``, the Desk payload): the
regime, the scenario (id, version, maturity, config hash), the strategy id and config hash, the inputs judged, the
contract choice with its rejected alternatives, the quote and liquidity facts, the execution prices and estimated cost
(execution.costs: entry at the ask, exit at the bid), entry / stop / targets / time exit, the warnings, the reason and
the words "decision support only". Pure.
"""
from __future__ import annotations

from ideas.ideas.option_lane import execution, qualify, record
from ideas.ideas.option_lane.shock import MATURITY_WORDS
from ideas.ideas.option_lane.watch import INDEX_EXPANSION, SHOCK

# the sources judged by their own rule, not the regime's baseline scenario: (scenario id, name) in the audit
OWN_RULE_SOURCES = {SHOCK: ("SHOCK", "F&O breakout/breakdown"),
                    INDEX_EXPANSION: ("INDEX_EXPANSION", "Index breakout/breakdown")}
# owner 12 Nov 2026 (option_lane.exit_plan close): the recorded time-exit rule of an alert held to the F&O close; the
# scorecard reads it back to price each session with the exit plan in force that day (lane_outcome.recorded_exit_variant)
HOLD_TO_CLOSE_RULE = "hold to the session close (the F&O close)"
# T-3361: an alert whose My strategy holds overnight records its plan and the session it ends in, so the scorecard
# judges the whole hold (overnight gap, decay and IV as the recorded premiums moved), never the entry day alone
HOLD_PLAN_RULE = "the My strategy's own hold plan"
NEXT_OPEN, SESSIONS = "next_open", "sessions"
LIQUIDITY_FACTS = ("quote_age_s", "bid", "ask", "mid", "spread_rs", "spread_pct", "half_spread_rs", "half_spread_pct",
                   "oi_lots", "volume", "bid_qty", "ask_qty", "lot_size", "source", "quote_at", "extra_limits",
                   "judged_on", "minutes_left")


def build(d: record.Decision, *, strategy_id, config_hash, scenario: dict | None, regime: dict, inputs: dict,
          choice: dict | None, xcfg: dict, time_exit: dict | None, warnings: list) -> dict:
    """Every fact behind one decision: what was judged, on what, with which settings, and why."""
    facts = {k: v for k, v in (d.verdict.facts if d.verdict else {}).items() if k != qualify.QUALIFICATION}
    lot, tick = getattr(d.contract, "lot_size", None), getattr(d.contract, "tick_size", None)
    return {"decision_support": record.DECISION_SUPPORT, "state": d.state, "reason": d.words,
            "failed_check": d.verdict.failed if d.verdict else None,
            "strategy_id": strategy_id, "config_hash": config_hash, "scenario": scenario,
            "maturity": (scenario or {}).get("maturity"), "regime": regime, "inputs": inputs, "contract": choice,
            "quote": {k: facts.get(k) for k in LIQUIDITY_FACTS if k in facts},
            "execution": execution.costs(facts, lot, tick, xcfg),
            "levels": {"entry": d.entry, "stop": d.stop, "targets": list(d.targets), "time_exit": time_exit,
                       "underlying_invalidation": d.trigger.invalidation},
            "warnings": list(warnings)}


def hold_exit(strategy, bar_close_at) -> dict:
    """The recorded time exit of an overnight hold: {rule, at None, hold NEXT_OPEN | SESSIONS, until: the ISO session the
    plan ends in (my_strategies.Strategy.exit_session, from the session owner)}."""
    from ideas.clock import IST
    session = bar_close_at.astimezone(IST).date()
    return {"rule": HOLD_PLAN_RULE, "at": None, "hold": NEXT_OPEN if strategy.holds_to_next_open else SESSIONS,
            "until": strategy.exit_session(session).isoformat()}


def baseline(d: record.Decision, book, qcfg: dict | None, choice: dict | None, xcfg: dict, win,
             exit_at=None) -> dict:
    """The audit of a baseline lane decision: the live router's regime and rule, labelled B1 / R by the registry.
    ``exit_at``: the end of the lane's exit plan (runner.lane_exit_at; None = the F&O close)."""
    facts = d.verdict.facts if d.verdict else {}
    q = facts.get(qualify.QUALIFICATION) or {}
    regime = q.get("regime")
    entry = book.baseline_for(regime) if book is not None else None
    warnings = []
    if book is not None and not book.baseline["matches"]:
        warnings.append(f"the qualification block (hash {book.baseline['live_hash']}) is not the frozen baseline "
                        f"{book.baseline['config_hash']}")
    if facts.get("judged_on") == "bars":
        warnings.append("replay priced from a 1-minute bar: not a fill; spread and open interest not recorded")
    held = d.strategy is not None and d.strategy.holds_overnight
    if held:
        time_exit = hold_exit(d.strategy, d.trigger.bar_close_at)
    elif d.hold_to_close or exit_at is None or exit_at >= win.close:   # owner 12 Nov 2026: option_lane.exit_plan close
        time_exit = {"rule": HOLD_TO_CLOSE_RULE, "at": win.close.isoformat()}
    else:
        time_exit = {"rule": "the plan exit", "at": exit_at.isoformat()}
    scenario = {**entry.facts(), "label": entry.label} if entry is not None else None
    own = OWN_RULE_SOURCES.get(d.trigger.source)   # T-3704 shock, owner 16 Nov 2026 index expansion: never B1 / R / D
    if own is not None:
        maturity = str((d.trigger.signal or {}).get("maturity") or "experimental")
        scenario = {"id": own[0], "name": own[1], "engine": d.trigger.source, "version": 1,
                    "maturity": maturity, "label": MATURITY_WORDS.get(maturity, maturity.upper())}
    return build(d, strategy_id=book.baseline["strategy_id"] if book is not None else None,
                 config_hash=(qcfg or {}).get("version"),
                 scenario=scenario,
                 regime={"state": regime, "rule": q.get("rule"), "classifier_inputs": q.get("classifier_inputs")},
                 inputs={k: q.get(k) for k in ("rule", "agree", "counted", "score", "passed", "refusal") if k in q},
                 choice=choice, xcfg=xcfg, time_exit=time_exit, warnings=warnings)
