"""T-3460 (13 Nov 2026 09:50-09:54 IST: NEW_IDEA RADICO 4650 CE; the owner bought RADICO26NOV4750CE, budget, and the
trade got no idea link). A leg on a nearby strike of an idea's option (same underlying, type, expiry, side, window) is
linked to that idea, labelled 'from the RADICO 4650 CE idea, other strike', never as the exact idea and never priced
against the idea's entry. Fixed clock, SIMULATED ideas and legs; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from shared.contracts import nearby_strike
from trades import idea_match
from trades.tests.test_t2512_idea_match import _leg, _rows, _store_leg, _tracker

UTC = timezone.utc
SHOWN = datetime(2026, 11, 13, 4, 20, tzinfo=UTC)          # 09:50 IST, SIMULATED
WINDOW = 60.0
RULE = {"max_steps": 2, "fallback_step_pct": 1.0, "steps": {"NIFTY": 50.0}}


def _radico(idea_id="radico", symbol="RADICO26NOV4650CE", shown=SHOWN) -> dict:
    return {"idea_id": idea_id, "kind": "OPTION", "symbol": "RADICO", "side": "BUY", "family": "ORB_BREAKOUT",
            "entry": 117.0, "contract": {"tradingsymbol": symbol, "exchange": "NFO"},
            "events": [{"event_id": f"e-{idea_id}", "type": "NEW_IDEA", "at": shown.isoformat()}]}


def _bought(symbol="RADICO26NOV4750CE", minutes=4, leg_id="p1") -> dict:
    return _leg(SHOWN + timedelta(minutes=minutes), symbol=symbol, leg_id=leg_id)


def test_the_owner_trade_on_a_nearby_strike_is_linked_and_labelled():
    found = idea_match.match_leg(_bought(), [_radico()], WINDOW, RULE)
    assert (found["state"], found["idea_id"]) == ("IDEA", "radico")
    assert found["nearby_label"] == "from the RADICO 4650 CE idea, other strike (4750)"
    assert found["idea_entry"] is None, "another strike's premium is never compared with the idea's entry"
    match, basis = idea_match.decide({**_bought(), "_user_link": None}, [_radico()], WINDOW, RULE)
    assert basis == "NEARBY_STRIKE" and match["idea_id"] == "radico"


def test_without_the_rule_or_outside_it_there_is_no_link():
    assert idea_match.match_leg(_bought(), [_radico()], WINDOW)["state"] == "OWN_CALL"      # old behaviour, no rule
    for symbol in ("RADICO26NOV4900CE",     # 5 steps of 46.5 away: too far
                   "RADICO26NOV4750PE",     # the other option type
                   "RADICO26DEC4750CE",     # another expiry
                   "UBL26NOV4750CE"):       # another underlying
        assert idea_match.match_leg(_bought(symbol), [_radico()], WINDOW, RULE)["state"] == "OWN_CALL", symbol
    late = idea_match.match_leg(_bought(minutes=61), [_radico()], WINDOW, RULE)
    assert late["state"] == "OWN_CALL", "the time window still applies"


def test_the_exact_contract_always_wins_over_a_nearby_one():
    ideas = [_radico("near", "RADICO26NOV4650CE", SHOWN + timedelta(minutes=2)), _radico("exact", "RADICO26NOV4750CE")]
    found = idea_match.match_leg(_bought(), ideas, WINDOW, RULE)
    assert found["idea_id"] == "exact" and found["nearby_label"] is None and found["idea_entry"] == 117.0


def test_an_index_counts_steps_on_its_own_strike_step():
    nifty = _radico("n", "NIFTY26NOV24500CE")
    assert idea_match.match_leg(_bought("NIFTY26NOV24600CE"), [nifty], WINDOW, RULE)["idea_id"] == "n"   # 2 x 50
    assert idea_match.match_leg(_bought("NIFTY26NOV24650CE"), [nifty], WINDOW, RULE)["state"] == "OWN_CALL"


def test_the_rule_is_the_one_config_value():
    rule = nearby_strike.load_rule()
    assert rule["max_steps"] == 2 and rule["fallback_step_pct"] == 1.0 and rule["steps"]["NIFTY"] == 50.0


def test_the_tracker_records_the_nearby_link_and_the_trades_file_shows_it(tmp_path):
    t = _tracker(tmp_path, {"2026-11-13": [_radico()]})
    _store_leg(t, "radico-leg", SHOWN + timedelta(minutes=4), symbol="RADICO26NOV4750CE")
    assert asyncio.run(t.match_ideas(SHOWN + timedelta(hours=2))) == 1
    row = _rows(t)["radico-leg"]
    assert (row["state"], row["idea_id"], row["basis"]) == ("IDEA", "radico", "NEARBY_STRIKE")
    assert row["nearby_label"] == "from the RADICO 4650 CE idea, other strike (4750)"
    assert t.trade_idea("radico-leg") == {"idea_id": "radico", "basis": "NEARBY_STRIKE", "idea_entry": None,
                                          "nearby_label": "from the RADICO 4650 CE idea, other strike (4750)"}
