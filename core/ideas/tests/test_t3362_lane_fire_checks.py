"""T-3362: every options-lane alert is checked when it fires. Old code: the lane had no ban list, results or market check
(the ban list ran only when a card was annotated or approved), no rupee risk on the alert, and three same-side alerts on
one minute took three slots of the open cap. Fixed data, no clock, no network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from types import SimpleNamespace

from ideas.ideas.option_lane import check, fire_context as fc, open_cap, record
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 13)
AT = datetime.fromisoformat("2026-11-13T10:15:05+05:30")
TODAY_LIST = {"date": DAY.isoformat(), "loaded": True, "symbols": frozenset({"ABB"}), "basis": "TODAY",
              "basis_date": DAY.isoformat(), "label": None, "information_only": False}
UNLOADED = {**TODAY_LIST, "loaded": False, "symbols": frozenset(), "basis": "NONE", "basis_date": None}


def decision(root: str, option_type: str = "CE", tid: str | None = None, state: str = record.ALERTED):
    trigger = SimpleNamespace(root=root, trigger_id=tid or f"{root}-{option_type}", side=option_type)
    contract = SimpleNamespace(expiry=date(2026, 11, 25), option_type=option_type)
    return record.Decision(trigger, state, "Checks passed", AT, 0.0, contract=contract,
                           verdict=check.Verdict(True, None, True, "Checks passed", {"ask": 20.0}), entry=20.0,
                           stop=16.5, targets=(23.5,), context={"risk_rs_per_lot": 437.5})


def run(decisions, ban, regimes=None, monkeypatch=None, event=None):
    if monkeypatch is not None:
        monkeypatch.setattr(fc, "event_check_for", lambda *a: event)
    deps = SimpleNamespace(ban=(lambda day: ban) if ban is not None else None)
    return asyncio.run(fc.check_all(decisions, deps, DAY, AT, regimes))


def test_a_banned_stock_is_refused_at_fire_time_and_an_unknown_list_fails_closed(monkeypatch):
    got = run([decision("ABB"), decision("RELIANCE")], TODAY_LIST, monkeypatch=monkeypatch, event={"events": []})
    assert got[0].state == record.REFUSED and got[0].verdict.failed == fc.FO_BAN and "ban period" in got[0].words
    assert got[0].entry is None and got[1].state == record.ALERTED
    unknown = run([decision("RELIANCE"), decision("NIFTY")], UNLOADED, monkeypatch=monkeypatch, event={"events": []})
    assert unknown[0].state == record.REFUSED and "not loaded" in unknown[0].words
    assert unknown[1].state == record.ALERTED                       # an index is never in a ban period


def test_without_a_ban_reader_a_replay_is_not_judged(monkeypatch):
    assert run([decision("ABB")], None, monkeypatch=monkeypatch, event={"events": []})[0].state == record.ALERTED


def test_t3494_a_live_lane_whose_ban_reader_has_no_store_refuses_a_stock(monkeypatch):
    """T-3494: in LIVE a ban reader with no store behind it (ban_gate.status -> None) is unknown, never 'not judged':
    the stock is REFUSED fo_ban (fails closed); an index is never in a ban period. A REPLAY store keeps not judged."""
    monkeypatch.setattr(fc, "event_check_for", lambda *a: {"events": []})

    def go(mode):
        deps = SimpleNamespace(ban=lambda day: None, recorder=SimpleNamespace(store=SimpleNamespace(mode=mode)))
        return asyncio.run(fc.check_all([decision("ABB"), decision("NIFTY")], deps, DAY, AT, None))
    stock, index = go("LIVE")
    assert stock.state == record.REFUSED and stock.verdict.failed == fc.FO_BAN and "not loaded" in stock.words
    assert index.state == record.ALERTED
    assert [d.state for d in go("REPLAY")] == [record.ALERTED, record.ALERTED]


def test_results_before_expiry_and_a_put_in_an_uptrend_are_said_on_the_alert(monkeypatch):
    event = {"state": "EVENT_IN_WINDOW", "events": [{"kind": "RESULTS", "date": "2026-11-18"}]}
    got = run([decision("TCS", "PE", tid="t1")], TODAY_LIST, {"t1": "uptrend"}, monkeypatch, event)[0]
    assert got.state == record.ALERTED
    assert got.context["results"].startswith("Results on 2026-11-18")
    assert got.context["against_market"] == "A put while NIFTY is in an uptrend (the lane's regime)"
    assert got.context["risk_rs_per_lot"] is None                   # no lot size in this fixture: not guessed
    unread = run([decision("TCS")], TODAY_LIST, monkeypatch=monkeypatch,
                 event={"state": "UNAVAILABLE", "events": [], "detail": "event data unavailable: stale"})[0]
    assert unread.context["results"] == "Results date unknown: event data unavailable: stale"   # never "no results"


def test_the_alert_says_its_risk_iv_and_decay_in_rupees():
    # T-3595: the expiry instant is the contract's own (Contract.expiry_at, a stock option's by shared.session), so the
    # test prices a real ideas Contract (a bare namespace has no expiry_at: every figure came back unknown)
    contract = Contract("X26NOV5000CE", 1, "X", date(2026, 11, 25), 5000.0, "CE", 125)
    facts = fc.price_facts(4980.0, contract, 40.0, 33.0, AT, {"options": {"risk_free_rate": 0.065}})
    assert facts["risk_rs_per_lot"] == 875.0 and 5 < facts["iv_pct"] < 100
    assert facts["theta_rs_per_lot_day"] < 0
    words = fc.lines({**facts, "results": None, "against_market": None})
    assert words[0] == "Risk to the stop ₹875 a lot" and words[1].startswith(f"IV {facts['iv_pct']:g}% · time decay about ₹")
    unknown = fc.price_facts(None, contract, 40.0, 33.0, AT, {"options": {"risk_free_rate": 0.065}})
    assert unknown["iv_pct"] is None and fc.lines(unknown)[1].startswith("IV not known · time decay not known")


def test_same_minute_same_side_alerts_take_one_slot_of_the_open_cap():
    minute = datetime.fromisoformat("2026-11-13T09:30:05+05:30")
    alerts = [{"fired_at": minute, "side": "PE"}, {"fired_at": minute.replace(second=40), "side": "PE"},
              {"fired_at": minute, "side": "CE"}, {"fired_at": minute.replace(minute=45), "side": "PE"}]
    assert len({open_cap.slot_of(a) for a in alerts}) == 3


def test_an_alert_against_niftys_trend_is_held_to_paper_and_one_with_it_is_not():
    from types import SimpleNamespace as NS

    from ideas.ideas.option_lane import paper, watch

    def held(source, words):
        return paper.counter_trend(NS(trigger=NS(source=source), context={"against_market": words}))
    assert held("my_strategy", "A put while NIFTY is in an uptrend (the lane's regime)")
    assert not held("my_strategy", None)
    assert not held(watch.SHOCK, "A put while NIFTY is in an uptrend (the lane's regime)")
