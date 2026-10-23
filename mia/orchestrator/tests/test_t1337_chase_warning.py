"""T-1337: the chase warning on the entry card and on your own trade (live 22 Oct 2026: RADICO NOV 4200 PE bought at
134.00, 10.6% above MIA's 121.15 entry; MIA's stop 99.90 and T1 142.40 left a reward:risk of about 0.25 from 134).
A label only (D-006): nothing is blocked. Every price, contract and position here is SIMULATED. Fails on the old code
(no ``chase`` on the plain block, the compact list form or the /monitor active rows)."""
from __future__ import annotations

from orchestrator.ideas import plain_facts
from orchestrator.ideas.chase import ADVISORY, NOT_PAST, PAST, STALE, chase_fact
from orchestrator.ideas.monitor import position_chase
from orchestrator.tests.test_monitor_links import build, env, make_idea, position  # noqa: F401 - env is a fixture

LIM = {"min_rr": 1.5, "chase_pct": 10.0, "quote_age_s": 15.0, "min_bt_trades": None, "min_bt_exp": None}


def card(ask=134.0, age=3.0, event="IDEA", status="PENDING_APPROVAL") -> dict:
    return {"category": "OPTION_IDEA", "status": status, "event_at": "2026-10-22T13:31:51+05:30",
            "payload": {"idea_id": "radico-sim", "event_type": event, "price": 121.15, "kind": "OPTION",
                        "contract": {"tradingsymbol": "RADICOSIM26NOV4200PE", "lot_size": 50},
                        "detail": {"stop": 99.9, "targets": [142.4, 160.0], "condition": "above"}},
            "liquidity": {"verdict": "OK", "ltp": ask - 0.1, "bid": ask - 0.2, "ask": ask, "age_s": age}}


def test_chase_warning_entry_card_in_rupees_per_lot_and_share_of_the_way_to_t1():
    ch = plain_facts.plain_block(card(), LIM)["chase"]
    assert ch["state"] == PAST and ch["basis"] == "live buy price" and ch["age_s"] == 3.0
    assert ch["price"] == 134.0 and ch["entry"] == 121.15 and ch["moved"] == 12.85
    assert ch["per_lot"] == 642.5 and ch["pct"] == 10.6 and ch["share_of_t1"] == 60
    assert ch["rr_t1"] == 0.25 and ch["rr_t2"] == 0.76 and ch["t1"] == 142.4
    assert ch["tone"] == "act" and ch["advisory"] == ADVISORY       # past the 10% chase limit, R:R under 1.5


def test_chase_warning_stale_quote_gives_no_fresh_looking_figure():
    ch = plain_facts.plain_block(card(age=40.0), LIM)["chase"]
    assert ch["state"] == STALE and ch["age_s"] == 40.0 and ch["price"] is None and "moved" not in ch
    unknown = card()
    unknown["liquidity"].pop("age_s")
    assert plain_facts.plain_block(unknown, LIM)["chase"]["state"] == STALE   # no age = never shown as fresh


def test_chase_warning_below_the_entry_is_a_plain_fact_not_a_warning():
    ch = plain_facts.plain_block(card(ask=118.0), LIM)["chase"]
    assert ch["state"] == NOT_PAST and ch["moved"] == -3.15 and ch["tone"] == "info"


def test_chase_warning_only_on_an_open_card_with_an_entry():
    assert plain_facts.plain_block(card(event="WATCHLIST"), LIM)["chase"] is None
    assert plain_facts.plain_block(card(status="REJECTED"), LIM)["chase"] is None
    assert plain_facts.plain_block(card(event="STOP_HIT"), LIM)["chase"] is None


def test_chase_warning_is_on_the_desk_list_form():
    ch = plain_facts.compact(plain_facts.plain_block(card(), LIM))["ch"]
    assert ch == [PAST, 134.0, 121.15, 12.85, 642.5, 10.6, 60, 0.25, 0.76, "act", "live buy price", 3.0]


def test_chase_warning_within_the_limits_is_info_tone():
    ch = chase_fact(entry=100.0, stop=90.0, targets=[130.0], price=101.0, lot=50, basis="live buy price", age_s=1,
                    chase_limit_pct=10.0, min_rr=1.5)
    assert ch["tone"] == "info" and ch["rr_t1"] == 2.64 and ch["per_lot"] == 50.0


def test_chase_warning_own_trade_linked_or_matched_to_an_idea(env):  # noqa: F811
    store, tracker = env
    store.save_ideas([make_idea("u", "X26OCT100CE", 1)])            # entry 10, stop 8, T1 11, lot 100 (SIMULATED)
    tracker.items = [{**position("p1", "X26OCT100CE", "10:20"), "avg_price": 10.6}]
    row = build(store, "10:21")["active"][0]
    ch = row["chase"]                                                 # old: no chase on the row
    assert ch["basis"] == "your average fill" and ch["idea_id"] == "u" and ch["state"] == PAST
    assert ch["moved"] == 0.6 and ch["per_lot"] == 60.0 and ch["share_of_t1"] == 60 and ch["rr_t1"] == 0.15
    assert ch["tone"] == "act"


def test_chase_warning_own_trade_on_another_contract_or_side_has_none():
    idea = {"idea_id": "u", "side": "BUY", "entry": 10.0, "stop": 8.0, "targets": [11.0],
            "contract": {"tradingsymbol": "X26OCT100CE", "lot_size": 100}}
    mine = {"status": "OPEN", "kind": "OPTION", "side": "BUY", "avg_price": 10.6, "lot_size": 100,
            "tradingsymbol": "X26OCT100CE"}
    assert position_chase(mine, idea, LIM)["per_lot"] == 60.0
    assert position_chase({**mine, "tradingsymbol": "X26OCT105CE"}, idea, LIM) is None
    assert position_chase({**mine, "side": "SELL"}, idea, LIM) is None
    assert position_chase({**mine, "status": "CLOSED"}, idea, LIM) is None
    assert position_chase(mine, None, LIM) is None
