"""T-4239 / T-3734 (owner 19 Nov 2026: clean, evidence-first off-screen messages; delivery in the owner's own browser): the facts
an idea alert's message is worded from (ideas/alerts/notice.py), stamped on the alert card. SIMULATED row, fixed clock and an
injected record and session window: no network, no Kite, no order. Fails on the old code: the card carried no levels' range,
signal time, move since, record sample or session answer, so each surface said its own filler words."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import notice
from ideas.ideas import desk_action

UTC = timezone.utc
NOW = datetime(2026, 11, 17, 5, 2, tzinfo=UTC)   # 10:32 IST, Tuesday 17 Nov 2026


def _row(**over) -> dict:
    row = {"event_id": "e1", "event_at": "2026-11-17T04:45:00+00:00", "category": "OPTION_IDEA", "symbol": "NIFTY",
           "payload": {"idea_id": "I-1", "symbol": "NIFTY", "family": "MY_ORB", "side": "BUY", "price": 120.0,
                       "contract": {"tradingsymbol": "NIFTY26NOV25300CE", "option_type": "CE", "tick_size": 0.05},
                       "detail": {"stop": 98.0, "targets": [140.0, 160.0],
                                  "my_strategy": {"name": "Opening range breakout", "line": "5-min close above 25,300"}}},
           "risk_gate": {"checks": [{"name": "premium_chase", "status": "PASS", "limit": 3.4, "value": 0.5}]},
           "liquidity": {"ltp": 120.5, "verdict": "OK"}}
    row.update(over)
    return row


def _cells(**kw):
    return lambda key: {"min_n": 30, "sent": {"n": 31, "t1": 18, "modelled": 0, "net_rs": 0.0}, **kw}


def _facts(row=None, **kw):
    kw.setdefault("lookup", _cells())
    kw.setdefault("in_session", lambda _now: True)
    return notice.facts_of(row or _row(), NOW, **kw)


def test_the_facts_of_a_ready_idea_are_the_cards_own_figures():
    got = _facts()
    assert got["dir"] == 1 and got["rule"] == "Opening range breakout" and got["signal"] == "5-min close above 25,300"
    assert (got["entry"], got["top"], got["stop"], got["targets"]) == (120.0, 124.05, 98.0, [140.0, 160.0])   # 120 + 3.4 %, down to a tick
    assert got["at"] == "2026-11-17T04:45:00+00:00" and got["since"] == 0.4 and got["live"] is True
    assert got["record"] == {"state": "rate", "n": 31, "wins": 18, "pct": 58, "low": 41, "high": 74, "line": "sent", "min": 30, "small": True}


def test_the_stop_in_force_and_where_it_was_trailed_from_are_the_cards():
    row = _row(stop_pair={"stop_initial": 90.0, "stop_now": 104.0, "stop_trailed": True, "stop_moved_at": "2026-11-17T04:50:00+00:00"})
    got = _facts(row)
    assert got["stop"] == 104.0 and "90.00" in got["stop_note"]   # desk_action.stop_shown: the one stop every surface shows


def test_a_fact_the_row_does_not_hold_is_left_out_and_nothing_is_invented():
    bare = {"event_id": "e2", "payload": {"idea_id": "I-2", "symbol": "RELIANCE", "contract": {"tradingsymbol": "RELIANCE26NOV1300CE", "option_type": "CE"},
                                          "price": 50.0, "detail": {}}}
    got = _facts(bare, lookup=lambda key: None)
    assert got["entry"] == 50.0 and got["record"] == {"state": "none"} and got["live"] is True
    for key in ("stop", "targets", "top", "since", "at", "signal", "rule"):
        assert key not in got


def test_the_record_never_gives_a_rate_under_the_reporting_minimum():
    few = _facts(lookup=_cells(sent={"n": 12, "t1": 9, "modelled": 0}))["record"]
    assert few == {"state": "few", "n": 12, "wins": 9, "line": "sent", "min": 30}
    paper = _facts(lookup=lambda key: {"min_n": 30, "paper": {"n": 300, "t1": 120, "modelled": 12}})["record"]
    assert paper["line"] == "paper" and paper["small"] is False and paper["modelled"] == 12 and 34 <= paper["low"] < 40 < paper["high"] <= 46


def test_live_is_the_session_owners_answer_and_off_market_fails_closed():
    assert _facts(in_session=lambda now: False)["live"] is False
    saturday = notice.facts_of(_row(), datetime(2026, 11, 21, 5, 0, tzinfo=UTC), lookup=_cells())   # the real session owner
    assert saturday["live"] is False
    assert notice.facts_of(_row(), NOW, lookup=_cells())["live"] is True


def test_the_entry_range_and_the_move_since_are_plain_arithmetic():
    assert notice.entry_top(120.0, 3.4, 0.05) == 124.05 and notice.entry_top(120.0, None, 0.05) is None
    assert notice.entry_top(120.0, 0, 0.05) is None
    assert notice.moved_since(120.0, 120.5) == 0.4 and notice.moved_since(120.0, 114.0) == -5.0 and notice.moved_since(None, 1.0) is None


def test_the_alert_card_carries_the_notice_of_a_takeable_idea_only_and_a_failure_costs_the_block_only(monkeypatch):
    monkeypatch.setattr(notice, "current_cells", _cells())
    monkeypatch.setattr(notice, "_in_session", lambda now: True)
    take = _row(desk_action=desk_action.TAKE)
    card = desk_action._alert_card(take)
    assert card["notice"]["entry"] == 120.0 and card["event_id"] == "e1"
    assert "notice" not in desk_action._alert_card(_row())   # a watch idea: no block (the /monitor body keeps its size budget)
    monkeypatch.setattr(notice, "facts_of", lambda *a, **k: (_ for _ in ()).throw(ValueError("unreadable")))
    broken = desk_action._alert_card(take)
    assert "notice" not in broken and broken["event_id"] == "e1"
