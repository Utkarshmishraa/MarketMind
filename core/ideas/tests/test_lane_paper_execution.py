"""Owner 12 Nov 2026 (paper tests follow the execution model: ask in, bid out, costs): an options-lane alert's card entry
IS the live ask it was priced from (MM-MVP-018), so a paper result must not charge the unquoted side's spread on that
entry a second time. Fails on the code before: the card entry was FALLBACK / CARD and paid the measured spread again.
PAPER / SIMULATED figures, fixed instants, no store."""
from __future__ import annotations

from ideas import paper_ledger as pl
from ideas.ideas import paper_today as pt

SESSION = "2026-11-11"
AT = f"{SESSION}T10:15:00+05:30"


def lane_item(execution=None):
    lane = {"audit": {"execution": execution if execution is not None else
                      {"entry_basis": "ask", "entry_fill_estimate": 12.5, "quote_at": AT}}}
    return {"idea_id": "x", "kind": "OPTION", "side": "BUY", "entry": 12.5, "initial_stop": 10.0, "entry_at": AT,
            "contract": {"tradingsymbol": "ABB26NOV6800CE", "lot_size": 125},
            "events": [{"type": "NEW_IDEA", "at": AT, "price": 12.5, "detail": {"option_lane": lane}}]}


def test_a_lane_alert_priced_from_the_ask_is_a_quoted_entry():
    assert pl.lane_ask_entry(lane_item()) and pl.LANE_ASK in pl.QUOTED_ENTRY
    replay = lane_item({"entry_basis": "replay bar close (not a fill)", "entry_fill_estimate": None})
    assert not pl.lane_ask_entry(replay)
    assert not pl.lane_ask_entry({"events": [{"type": "NEW_IDEA", "detail": {}}]})


def test_the_ledger_fill_uses_the_lane_ask_when_no_quote_was_recorded():
    row = {"side": "BUY", "entry": 12.5, "entry_at": AT, "tradingsymbol": "ABB26NOV6800CE", "journal": {},
           "lane_ask": True}
    assert pl.entry_fill(row, None) == (12.5, pl.LANE_ASK, None)
    assert pl.entry_fill({**row, "lane_ask": False}, None)[1] == "FALLBACK"


def test_paper_today_sends_the_price_its_pnl_was_booked_from():
    """T-4468: the screen shows the signal entry; the P&L may use another price (a recorded fill), so the row sends it."""
    costs = {"entry_fill": {"price": 11.4, "basis": "TAPE"}}
    row = pt.price_result(lane_item(), 15.0, None, None, fills=costs)
    assert row["entry_price"] == 11.4 and row["fill_basis"] == "TAPE"


def test_paper_today_charges_the_entry_spread_once_for_a_lane_alert():
    costs, base = pl.load_costs_config(), pl.cost_base(SESSION)
    lane = pt.price_result(lane_item(), 15.0, costs, base)
    plain = pt.price_result({**lane_item(), "events": []}, 15.0, costs, base)
    assert lane["fill_basis"] == pl.LANE_ASK and plain["fill_basis"] == "CARD"
    assert lane["costs_rupees"] < plain["costs_rupees"]          # the unquoted entry's spread is no longer added
    assert lane["gross_rupees"] == plain["gross_rupees"] == round((15.0 - 12.5) * 125, 2)
