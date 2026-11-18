"""Owner 16 Nov 2026 night, the Ideas side of the expedited multi-leg certification: the card says a credit structure's
stop as "received Rs X, exit if it costs Rs 2X to close" (a debit one as a share of the debit paid); a TAKEABLE Strategy
idea (certified and owner-approved) is Act now, everything else Watch; every leg a close evaluates is handed to the
lane's followed contracts at once, so the tape holds it from the decision on. Fixed clock, fixture chain, SIMULATED.

Old behaviour: no stop line on the card, every Strategy idea was Watch (never Act now), and a leg was taped only from the
next grid close after its idea was posted."""
from __future__ import annotations

from ideas import desk_view
from ideas import desk_view_words
from ideas.ideas.strategy_ideas import card as card_mod, live
from ideas.tests import test_t3612_multileg_alert as t3612


def test_a_credit_structure_card_states_its_stop_as_twice_the_credit_to_close():
    idea = t3612._attached("BEAR_CALL_CREDIT")
    assert idea["net"] == "CREDIT" and idea["exits"]["stop_credit_multiple"] == 2.0
    c = card_mod.card(idea)
    credit = idea["net_rupees"]
    line = next(x for x in c["lines"] if x.startswith("Stop:"))
    from shared.contracts.money import rupees
    want_loss = min(credit, idea["max_loss"])
    assert line.startswith(f"Stop: received {rupees(credit)}, exit if it costs {rupees(credit + want_loss)} to close")
    assert len(line) < 100
    condor = card_mod.card(t3612._attached("IRON_CONDOR"))
    assert any(x.startswith("Stop: received ") and "to close" in x for x in condor["lines"])


def test_a_debit_structure_card_states_its_stop_as_a_share_of_the_debit_paid():
    idea = t3612._attached("BULL_CALL_DEBIT")
    from shared.contracts.money import rupees
    paid = idea["net_rupees"]
    line = next(x for x in card_mod.card(idea)["lines"] if x.startswith("Stop:"))
    assert line == (f"Stop: paid {rupees(paid)}, exit if it is worth {rupees(round(paid * 0.5, 2))} or less "
                    f"(a loss of {rupees(round(paid * 0.5, 2))})")


def _row(takeable: bool, seen: bool = False) -> dict:
    idea = t3612._attached("IRON_CONDOR")
    if takeable:
        idea = {**idea, "takeable": True, "certification": {"state": "TAKEABLE", "takeable": True,
                                                            "words": "Certified and approved by you: takeable"}}
    alert = {"alert_id": "s1", "symbol": "NIFTY", "fired_at": t3612.NOW.isoformat(),
             "alert_detail": {"idea": idea, "card": card_mod.card(idea)}}
    return desk_view.strategy_row(alert, card_mod.card(idea), seen)


def test_a_takeable_strategy_idea_is_act_now_everything_else_watch():
    assert _row(True)["band"] == desk_view_words.ACT
    assert _row(False)["band"] == desk_view_words.WATCH
    assert _row(True, seen=True)["band"] == desk_view_words.INFO


def test_every_evaluated_leg_is_followed_from_the_decision_on(tmp_path):
    from ideas.ideas.store import IdeaStore
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    followed: list[str] = []
    calls = {"quotes": 0, "margin": 0}
    real = live.run_close

    async def run_with_follow(*a, **k):
        return await real(*a, **k, follow=lambda payloads: followed.extend(p["tradingsymbol"] for p in payloads))
    live.run_close = run_with_follow
    try:
        out = t3612._run(store, None, calls)
    finally:
        live.run_close = real
    legs = {leg["tradingsymbol"] for p in out["posted"] for leg in _legs_of(store, p["template"])}
    assert legs and legs <= set(followed)
    assert len(followed) >= len(legs)


def _legs_of(store, template):
    from ideas.alerts import service
    with store.connect() as conn:
        rows = [a for a in service.read(conn, now=t3612.NOW) if a["kind"] == "STRATEGY_IDEA"]
    return next(a["detail"]["idea"]["legs"] for a in rows if a["detail"]["idea"]["template"] == template)


def test_the_row_reads_the_status_and_says_when_it_could_be_certifiable(tmp_path):
    import json
    path = tmp_path / live.CERTIFICATION
    path.parent.mkdir(parents=True)
    words = "not in this window: 19 more forward sessions needed, 18 left before 15 Dec 2026"
    path.write_text(json.dumps({"cells": {"IRON_CONDOR|NIFTY": {
        "state": "PAPER_RECORD", "words": "Paper record: 1 of 20 sessions",
        "status": {"earliest": None, "earliest_words": words}}}}), encoding="utf-8")
    cert = live.certification_reader(tmp_path)("IRON_CONDOR", "NIFTY")
    assert cert["earliest_words"] == words and cert["takeable"] is False
    idea = {**t3612._attached("IRON_CONDOR"), "certification": cert}
    lines = card_mod.card(idea)["lines"]
    assert f"When: {words}" in lines and all(len(x) < 100 for x in lines)
