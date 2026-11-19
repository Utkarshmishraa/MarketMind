"""T-4012 item 2 (19 Nov 2026 scorecard: 57 % of lane decisions were refused or missed - spread 54 %, seen too late 26 %,
quote unreadable 13 % - and a refused row carried no entry, stop or target, so nobody could test whether the refusals
blocked winners): every refused or missed lane decision keeps the setup's levels and facts, and a refusal that has a quote
becomes a SILENT PAPER idea the paper ledger scores exactly as it scores a sent alert.

* ``mark`` (the runner, before the audit is built): the setup facts go on the decision (``Decision.refused_paper``: the
  reason in words and as its check, the source rule and family, the signal candle, the underlying level, spot and
  invalidation, the contract, and the spread, open interest, volume, depth and quote age at the refusal); where the quote
  gave an ask, the premium levels are priced exactly as an alert's (the ask plus the configured slippage, the same
  ``contract.levels``), so entry, stop and targets are on the decision too.
* ``write`` (record.record, in the refusal's own transaction): a priced refusal is stored as an OPTION idea at those levels
  (the lane's own idea walk and the paper ledger track it from its stored levels), silent (``paper_only.REFUSED_SILENT``:
  no inbox row, no alert, never Ready, never approvable) and labelled "Refused (paper)" with the refusal reason. The paper
  ledger gives its row the provenance REFUSED_PAPER (session_outcomes.provenance): it is listed with its refusal check and
  reason but is in NO live total, so a sent alert's record never moves. An unpriced refusal (no quote was read: seen too
  late, quote unreadable, not qualified, no contract) keeps its setup facts in the lane log row (levels_json ``setup``)
  and is counted as not scoreable, never scored on a guess.

Decision support only: nothing is placed; a paper row is not a recommendation. UNCALIBRATED: whether the refusals were
right is exactly what these rows will measure.
"""
from __future__ import annotations

from dataclasses import replace

from ideas.clock import IST
from ideas.ideas import paper_only
from ideas.ideas.lifecycle import HOLD_TO_CLOSE, HOLD_TO_NEXT_OPEN, HOLD_UNTIL, holds_overnight, open_idea, stable_id
from ideas.ideas.option_lane import check, contract as pick_contract, execution

# the decisions that are refusals (record.REFUSED / MISSED / NO_CONTRACT / NO_LEVELS; record imports this module)
STATES = ("REFUSED", "MISSED", "NO_CONTRACT", "NO_LEVELS")
# a refused decision that is not a refusal of the setup itself: a duplicate or a paper decision of the lane
OWN_CHECKS = ("paper", "same_side")
QUOTE_FACTS = ("ask", "bid", "spread_pct", "half_spread_pct", "spread_rs", "oi_lots", "volume_lots", "bid_qty", "ask_qty",
               "quote_age_s", "quote_at", "minutes_left", "source")


def is_refusal(d) -> bool:
    return d.state in STATES and not (d.verdict is not None and d.verdict.failed in OWN_CHECKS)


def levels_of(d) -> dict | None:
    """The levels a still-ALERTED decision holds (kept when the list or the cap then refuses it), else None."""
    return None if d.entry is None else {"entry": d.entry, "stop": d.stop, "targets": list(d.targets), "stop_note": d.stop_note}


def setup_facts(d) -> dict:
    t, facts, c = d.trigger, (d.verdict.facts if d.verdict else {}), d.contract
    return {"reason": d.words, "failed_check": d.verdict.failed if d.verdict else d.state.lower(), "state": d.state,
            "source": t.source, "family": t.family, "root": t.root, "side": t.side,
            "signal_candle_close": t.bar_close_at.isoformat(), "level": t.level, "spot": t.spot,
            "invalidation": t.invalidation, "target_level": t.target_level, "decided_at": d.fired_at.isoformat(),
            "contract": None if c is None else {"tradingsymbol": c.tradingsymbol, "strike": c.strike,
                                                "option_type": c.option_type, "expiry": c.expiry.isoformat(),
                                                "lot_size": c.lot_size},
            "at_refusal": {k: facts.get(k) for k in QUOTE_FACTS if facts.get(k) is not None}}


def mark(d, params: dict, xcfg: dict, was: dict | None = None):
    """``d`` (a refusal) with its setup facts and, where its quote gave an ask, its priced levels. ``was``: the levels it
    held before the list or cap refused it. Any other decision is returned unchanged."""
    if not is_refusal(d) or d.refused_paper is not None:
        return d
    setup = setup_facts(d)
    levels = was
    # an ask counts only from a quote that was READ and judged (spread, OI, volume, depth, quality): a stale or missing
    # quote (check price) has no price to enter at
    ask = (d.verdict.facts if d.verdict and d.verdict.failed not in (check.PRICE, check.TIME) else {}).get("ask")
    if levels is None and d.contract is not None and isinstance(ask, (int, float)) and ask > 0:
        entry = execution.entry_price(float(ask), d.contract.tick_size, xcfg)
        priced = pick_contract.levels(d.trigger, d.contract, entry, d.fired_at, params, d.strategy)
        if priced is not None:
            levels = {"entry": priced[0].entry, "stop": priced[0].stop, "targets": list(priced[1]),
                      "stop_note": priced[0].stop_note}
    setup["priced"] = levels is not None
    if levels is None:
        return replace(d, refused_paper=setup)
    setup["levels"] = {k: levels[k] for k in ("entry", "stop", "targets")}
    return replace(d, refused_paper=setup, entry=levels["entry"], stop=levels["stop"], targets=tuple(levels["targets"]),
                   stop_note=levels.get("stop_note"))


def write(store, conn, d, label: str, facts: dict) -> str | None:
    """Store a priced refusal as a silent paper idea in the caller's transaction; the idea id, or None when it has no
    levels or is already stored. ``facts``: the lane facts of the row (record._lane_facts); ``label``: its row label."""
    from ideas.ideas.option_lane.record import PAYLOAD_KEY, SOURCE_WORDS, contract_payload
    setup = d.refused_paper
    if setup is None or not setup.get("priced") or d.entry is None or d.stop is None or d.contract is None:
        return None
    if not getattr(store, "desk_confirms", True):   # a replay's sandbox store (run_day): its idea counts stay as they were
        return None
    t = d.trigger
    session = t.bar_close_at.astimezone(IST).date()
    idea = open_idea(idea_id=stable_id("option_lane", "idea", t.trigger_id), kind="OPTION", symbol=t.root, side="BUY",
                     family=t.family, horizon="OPTION", entry=d.entry, entry_at=t.bar_close_at, stop=d.stop,
                     targets=list(d.targets), reasons=[f"{SOURCE_WORDS.get(t.source, t.source)} · {t.grade}"],
                     opened_session=session, contract=contract_payload(d.contract), underlying_invalidation=t.invalidation)
    idea.notify = False
    idea.silent_reasons["*"] = {"reason": paper_only.REFUSED_SILENT, "why": d.words}
    first = idea.events[0]
    first.detail.update({PAYLOAD_KEY: {**facts, "mode": paper_only.LANE_MODE, "refused_paper": setup,
                                       "words": f"{paper_only.REFUSED_LABEL}: {d.words}"}, "words": label})
    if d.strategy is not None:   # the same holds as the alert would have had
        if d.strategy.holds_to_next_open:
            idea.exit_state[HOLD_TO_NEXT_OPEN] = True
        elif d.strategy.hold_sessions:
            idea.exit_state[HOLD_UNTIL] = d.strategy.exit_session(session).isoformat()
    if d.hold_to_close and not holds_overnight(idea.exit_state):
        idea.exit_state[HOLD_TO_CLOSE] = True
    return idea.idea_id if store.record_lane_idea(conn, idea, d.fired_at) else None
