"""T-3132 (owner 6 Nov 2026: no assumed values in costs, spreads or fills). Each test fails on the old behaviour:
* a paper entry could fill from a quote before its trigger (nearest of the probes either side), below the buy-stop level;
* stops: only initial stops read the tape, at the nearest quote, and a quote from before the level broke could fill it;
* a target always counted at its level on a candle touch, with no label;
* 'net R after costs' on the close message was charges only;
* one trade had four slippage bases across screens (Rs 12,200 to 12,748 on one NIFTY trade);
* the cost filter read 0.5 % while the trade paid 0.9 %; every class paid one percent.
SIMULATED fixtures and a SIMULATED tape: no Kite, no order path."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

import option_charges as oc
from ideas import paper_ledger as pl
from ideas import session_outcomes as so
from ideas.ideas import loss_filters, paper_today
from ideas.ideas.lifecycle import Idea, IdeaEvent
from ideas.ideas.messages import net_result, result_line
from ideas.ideas.series import IST
from ideas.ideas.staged import StrikeLiquidity, spread_key
from ideas.ideas.service import stored_spreads
from quote_tape import DESK_TAPE_FILE, QuoteTape, TapeReplay

COSTS = oc.load_costs()
SYMBOL = "NIFTY26N1724500CE"
DAY = "2026-11-09"     # a session on the measured table
TRIGGER = datetime(2026, 11, 9, 10, 30, tzinfo=IST)


def tape_of(tmp_path, quotes, symbol=SYMBOL) -> TapeReplay:
    """quotes: [(seconds from the trigger, bid, ask)], recorded as live."""
    writer = QuoteTape(tmp_path, DESK_TAPE_FILE)
    for offset, bid, ask in quotes:
        at = TRIGGER + timedelta(seconds=offset)
        writer.record({"tradingsymbol": symbol, "source": "KITE_WS_LIVE", "timestamp": at.isoformat(), "lot_size": 65,
                       "leg": {"bidprice": bid, "askPrice": ask, "lastPrice": bid}}, at)
    return TapeReplay(writer.path_for(DAY))


def row(**over) -> dict:
    return {"side": "BUY", "entry": 369.05, "entry_at": TRIGGER.isoformat(), "tradingsymbol": SYMBOL, **over}


# -- finding 2: entry -----------------------------------------------------------------------------------------------
def test_a_quote_before_the_trigger_never_fills_and_the_first_after_does(tmp_path):
    tape = tape_of(tmp_path, [(-24, 366.0, 367.0), (6, 372.0, 373.8), (36, 393.0, 394.65)])
    assert pl.entry_fill(row(), tape) == (373.8, "TAPE", (TRIGGER + timedelta(seconds=6)).isoformat())


def test_a_fill_is_floored_at_the_trigger(tmp_path):
    tape = tape_of(tmp_path, [(5, 365.0, 366.0)])
    assert pl.entry_fill(row(), tape)[:2] == (369.05, "TAPE")   # a buy-stop cannot fill below its level
    short = pl.entry_fill(row(side="SELL", entry=360.0), tape)
    assert short[:2] == (360.0, "TAPE") or short[0] <= 360.0


def test_no_quote_after_the_trigger_is_the_labelled_fallback_not_an_old_quote(tmp_path):
    tape = tape_of(tmp_path, [(-30, 366.0, 367.0), (61, 372.0, 373.8)])
    assert pl.entry_fill(row(), tape) == (369.05, "FALLBACK", None)


def test_an_alert_quote_from_before_the_trigger_is_not_a_fill_and_the_earlier_quote_wins(tmp_path):
    before = {"at_alert": {"ask": 360.0, "quote_as_of": (TRIGGER - timedelta(seconds=11)).isoformat()}}
    assert pl.entry_fill(row(journal=before), None) == (369.05, "FALLBACK", None)
    late = {"at_alert": {"ask": 380.0, "quote_as_of": (TRIGGER + timedelta(seconds=700)).isoformat()}}
    tape = tape_of(tmp_path, [(4, 370.0, 371.0)])
    assert pl.entry_fill(row(journal=late), tape)[:2] == (371.0, "TAPE")   # the first quote, not a card shown 12 min later
    assert pl.entry_fill(row(journal=late), None)[:2] == (380.0, "ALERT_QUOTE")


# -- findings 3 and 9: the table ------------------------------------------------------------------------------------
def test_the_table_says_its_source_dates_and_samples():
    table = oc.load_friction()
    assert "Kite quotes" in table["label"] and "not independent" in table["label"] and "rising market" in table["label"]
    assert len(table["sessions"]) >= 15 and table["statistic"] == "mean"
    assert {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "STOCK"} <= set(table["classes"])
    for name, cls in table["classes"].items():
        assert cls["sessions"] and cls["first"] and cls["last"] and cls["readings"] and cls["population"]
        n, sessions, mean, median, p90 = table["cells"][f"{name}|*|*|*"]
        assert n == cls["readings"] and sessions == cls["sessions"] and 0 < median <= p90 and mean > 0
    assert table["classes"]["FINNIFTY"]["source"] == "CHAIN" and table["classes"]["NIFTY"]["source"] == "TAPE"


def test_classes_are_apart_and_no_one_percent_stands_for_all():
    at = TRIGGER
    nifty = oc.friction_for("NIFTY26N1724500CE", 200.0, at)["pct"]
    bank = oc.friction_for("BANKNIFTY26NOV58000CE", 200.0, at)["pct"]
    fin = oc.friction_for("FINNIFTY26NOV27000CE", 200.0, at)["pct"]
    mid = oc.friction_for("MIDCPNIFTY26NOV13000CE", 200.0, at)["pct"]
    stock = oc.friction_for("ICICIBANK26NOV1530CE", 200.0, at)["pct"]
    assert nifty < 0.3 and bank < 0.4                 # NIFTY and BANKNIFTY
    assert fin > nifty * 2 and mid > nifty * 2        # apart from FINNIFTY and MIDCPNIFTY
    assert stock > nifty * 2
    assert oc.option_class("NIFTY 50") == "NIFTY" and oc.option_class("NIFTYNXT5026NOV100CE") == "NIFTYNXT50"


def test_a_sparse_cell_says_so_and_falls_to_the_stated_wider_cell():
    table = {"version": "t", "min_n": 300, "min_sessions": 10, "premium_bands": [[None, "any"]],
             "time_bands": [[600, 690, "10:00-11:30"]], "classes": {"STOCK": {"source": "TAPE"}, "THIN": {"source": "TAPE"}},
             "unmeasured_falls_to": {},
             "cells": {"STOCK|ATM+-1%|10:00-11:30|any": [50, 12, 9.0, 9.0, 9.0], "STOCK|ATM+-1%|*|any": [500, 9, 8.0, 8.0, 8.0],
                       "STOCK|*|10:00-11:30|any": [900, 11, 2.0, 1.0, 3.0], "STOCK|*|*|any": [901, 11, 2.0, 1.0, 3.0],
                       "STOCK|*|*|*": [901, 11, 2.0, 1.0, 3.0]}}
    got = oc.friction_for("ABC26NOV1CE", 10.0, TRIGGER, "ATM+-1%", table)
    assert got["cell"] == "STOCK|*|10:00-11:30|any" and got["asked"] == "STOCK|ATM+-1%|10:00-11:30|any"
    assert got["wider"] is True and got["pct"] == 2.0 and got["n"] == 900 and got["sparse"] is False
    table["cells"]["STOCK|*|*|*"] = [40, 2, 7.0, 7.0, 7.0]
    table["cells"]["STOCK|*|10:00-11:30|any"] = table["cells"]["STOCK|*|*|any"] = [40, 2, 7.0, 7.0, 7.0]
    thin = oc.friction_for("ABC26NOV1CE", 10.0, TRIGGER, None, table)
    assert thin["cell"] == "STOCK|*|*|*" and thin["sparse"] is True and thin["pct"] == 7.0


def test_an_index_with_no_quotes_reads_its_stated_class_and_says_so():
    got = oc.friction_for("SENSEX26NOV82000CE", 200.0, TRIGGER)
    assert got["unmeasured_class"] == "SENSEX" and got["sparse"] is True and got["cell"].startswith("NIFTY|")
    assert oc.friction_for(None, 200.0, TRIGGER) is None


def test_no_double_count_a_quoted_side_pays_only_the_floor():
    both = oc.trade_net(100.0, 110.0, 100, COSTS, risk=10.0, symbol="ICICIBANK26NOV1530CE", at_entry=TRIGGER, at_exit=TRIGGER)
    quoted = oc.trade_net(100.0, 110.0, 100, COSTS, risk=10.0, entry_quoted=True, exit_quoted=True,
                          symbol="ICICIBANK26NOV1530CE", at_entry=TRIGGER, at_exit=TRIGGER)
    assert quoted["slippage"] == round(2 * 0.05 * 100, 2)       # one tick a side, no spread on top of the fill
    assert both["slippage"] > quoted["slippage"] and both["charges"] == quoted["charges"]
    assert both["slippage_sides"]["entry"]["basis"] == "FRICTION_TABLE" and quoted["slippage_sides"]["entry"]["basis"] == "QUOTED"


def test_finding_6_old_sessions_keep_their_own_basis():
    old = pl.net_of(100.0, 110.0, 100, COSTS, pl.cost_base("2026-10-23"), False, False, "ICICIBANK26NOV1530CE", 10.0)
    assert old["slippage"] == round((100.0 + 110.0) * 0.5 / 100 * 100, 2)
    mid = pl.net_of(100.0, 110.0, 100, COSTS, pl.cost_base("2026-11-06"), False, False, "ICICIBANK26NOV1530CE", 10.0)
    assert mid["slippage"] == round((100.0 + 110.0) * 0.9 / 100 * 100, 2)
    new = pl.net_of(100.0, 110.0, 100, COSTS, pl.cost_base(DAY), False, False, "NIFTY26N1724500CE", 10.0)
    assert new["slippage_sides"]["exit"]["basis"] == "FRICTION_TABLE" and new["slippage"] < mid["slippage"]


# -- finding 1: the cost filter -------------------------------------------------------------------------------------
def share(**over) -> dict:
    cfg = {"cost_share": {"max_pct": 7.5}}
    args = {"at": TRIGGER, "direction": "BULLISH", "entry": 20.0, "t1": 26.0, "lot_size": 700, "market_bars": None,
            "costs": COSTS, "symbol": "ICICIBANK26NOV1530CE", **over}
    return loss_filters.verdicts(cfg, **args)["cost_share"]


def test_the_cost_filter_reads_what_the_trade_pays_and_is_stricter_than_the_old_half_percent():
    now = share()
    read = now["cost_read"]
    assert read["basis"] == "FRICTION_TABLE" and read["n"] >= 300 and read["half_spread_pct"] > 0.5 and read["table"]
    old_half = oc.round_trip(20.0, 26.0, 700, COSTS, None, "ICICIBANK26NOV1530CE") + (20.0 + 26.0) * 0.5 / 100 * 700
    assert now["cost_rupees"] > old_half
    assert now["max_pct"] == 7.5


def test_a_live_quote_wins_over_the_table_and_is_labelled():
    tight, wide = share(spread_pct=1.0), share(spread_pct=4.0)
    assert tight["cost_read"] == {"basis": "LIVE_QUOTE", "spread_pct": 1.0} and tight["passed"] is True
    assert wide["cost_read"]["basis"] == "LIVE_QUOTE" and wide["passed"] is False
    charges = oc.round_trip(20.0, 26.0, 700, COSTS, None, "ICICIBANK26NOV1530CE")
    assert tight["cost_rupees"] == pytest.approx(charges + (20.0 + 26.0) * 0.5 / 100 * 700, abs=0.02)


def test_a_re_derived_activation_keeps_the_spread_it_was_judged_on():
    seen = []

    class C:
        tradingsymbol = "ABC26NOV100CE"

    def read(contract, at):
        seen.append(at)
        return 1.0 + len(seen)
    liq = StrikeLiquidity(lambda c: None, live_spread=read)
    assert liq.spread_at(C, TRIGGER) == 2.0 and liq.spread_at(C, TRIGGER) == 2.0 and len(seen) == 1
    stored = [{"contract": {"tradingsymbol": "ABC26NOV100CE"},
               "events": [{"at": TRIGGER.isoformat(), "detail": {loss_filters.DETAIL_KEY: {"checks": {"cost_share": {
                   "cost_read": {"basis": "LIVE_QUOTE", "spread_pct": 3.5}}}}}},
                          {"at": (TRIGGER + timedelta(minutes=5)).isoformat(), "detail": {loss_filters.DETAIL_KEY: {"checks": {
                              "cost_share": {"cost_read": {"basis": "FRICTION_TABLE"}}}}}}]}]
    kept = stored_spreads(stored)
    assert kept[spread_key("ABC26NOV100CE", TRIGGER)] == 3.5
    assert kept[spread_key("ABC26NOV100CE", TRIGGER + timedelta(minutes=5))] is None   # a table verdict stays a table verdict


# -- findings 7 and 8: stops and targets -----------------------------------------------------------------------------
STOP_AT = TRIGGER


def stop_event(kind="TRAILING_STOP_HIT", price=100.0):
    return {"type": kind, "at": STOP_AT.isoformat(), "price": price, "detail": {}}


def test_a_trailing_stop_is_priced_from_the_tape_and_a_quote_before_the_break_is_not_its_fill(tmp_path):
    tape = tape_of(tmp_path, [(-50, 103.0, 103.5), (-20, 97.0, 97.5), (10, 90.0, 90.5)])
    got = so.stop_slippage(stop_event(), 80.0, 110.0, 30.0, "BUY", 65, SYMBOL, tape)
    assert got["basis"] == "TAPE" and got["fill"] == 97.0 and got["stop"] == 100.0
    assert got["r_beyond_stop"] == 0.1 and got["stop_kind"] == "TRAILING_STOP_HIT"


def test_a_last_trade_through_the_level_triggers_the_stop_and_the_fill_is_never_better_than_the_level(tmp_path):
    writer = QuoteTape(tmp_path, DESK_TAPE_FILE)
    writer.record({"tradingsymbol": SYMBOL, "source": "KITE_WS_LIVE", "timestamp": TRIGGER.isoformat(), "lot_size": 65,
                   "leg": {"bidprice": 101.0, "askPrice": 102.0, "lastPrice": 99.5}}, TRIGGER)
    got = so.stop_slippage(stop_event(), 80.0, 110.0, 30.0, "BUY", 65, SYMBOL, TapeReplay(writer.path_for(DAY)))
    assert got["basis"] == "TAPE" and got["fill"] == 100.0 and got["r_beyond_stop"] == 0.0


def test_no_bid_at_the_level_is_the_candle_with_the_reason(tmp_path):
    tape = tape_of(tmp_path, [(-20, 103.0, 103.5)])
    got = so.stop_slippage(stop_event(), 80.0, 110.0, 30.0, "BUY", 65, SYMBOL, tape)
    assert got["basis"] == "CANDLE" and got["fill"] == 100.0 and "reached the stop" in got["basis_reason"]


@pytest.mark.parametrize("quotes,price,basis", [
    ([(-30, 120.0, 121.0)], 120.0, "TAPE_BID_TOUCH"),                          # the bid reached the level
    ([(-30, 118.0, 120.5), (15, 115.0, 116.0)], 115.0, "TAPE_BID_AFTER"),      # the ask did, the bid never: first bid after
    ([(-120, 118.0, 120.5)], 120.0, "TOUCH_NO_QUOTE"),                         # no quote in the bar: labelled
])
def test_a_target_counts_on_a_bid_touch(tmp_path, quotes, price, basis):
    tape = tape_of(tmp_path, quotes)
    event = {"type": "TARGET_3_HIT", "at": STOP_AT.isoformat(), "price": 120.0, "detail": {}}
    got = so.exit_fill(event, "BUY", SYMBOL, None, tape)
    assert got["price"] == price and got["basis"] == basis
    assert got["label"] == ("touch, no quote" if basis == "TOUCH_NO_QUOTE" else None)


def test_a_target_with_no_tape_says_touch_no_quote():
    event = {"type": "TARGET_1_HIT", "at": STOP_AT.isoformat(), "price": 120.0, "detail": {}}
    assert so.exit_fill(event, "BUY", SYMBOL, None, None)["label"] == "touch, no quote"


def test_a_fill_on_a_recorded_bid_is_a_quoted_exit_and_pays_no_table_spread():
    assert {"TAPE", "TAPE_BID_TOUCH", "TAPE_BID_AFTER"} == set(pl.QUOTED_EXIT)
    assert "TOUCH_NO_QUOTE" not in pl.QUOTED_EXIT and "CANDLE" not in pl.QUOTED_EXIT


# -- findings 4 and 5: one trade, one figure ------------------------------------------------------------------------
LOT, CARD, STOP_PX, EXIT_PX = 65, 369.05, 289.8, 567.15
EXIT_AT = TRIGGER + timedelta(hours=2)


def closed_idea() -> tuple[Idea, IdeaEvent]:
    idea = Idea(idea_id="T", kind="OPTION", symbol="NIFTY", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION", entry=CARD,
                entry_at=TRIGGER, stop=STOP_PX, targets=[487.95, EXIT_PX], reasons=[], opened_session=TRIGGER.date(),
                contract={"option_type": "CE", "tradingsymbol": SYMBOL, "lot_size": LOT}, status="CLOSED", leg_entry=CARD)
    idea.exit_state = {"initial_stop": STOP_PX}
    return idea, IdeaEvent(event_id="e", idea_id="T", type="TARGET_2_HIT", at=EXIT_AT, price=EXIT_PX,
                           detail={"return_pct": 53.7, "final": True})


def test_one_trade_shows_one_net_figure_on_every_screen(tmp_path):
    """The audit's NIFTY 24500 CE: Rs 12,546 / 12,443 / 12,200 / 12,748 on one trade. Now one function and one set of fills."""
    filled = 373.80
    risk = CARD - STOP_PX
    # the read model and the ledger, on the same recorded quotes
    writer = QuoteTape(tmp_path, DESK_TAPE_FILE)
    for offset, bid, ask in [(-24, 366.0, 367.0), (6, 372.0, filled)]:
        at = TRIGGER + timedelta(seconds=offset)
        writer.record({"tradingsymbol": SYMBOL, "source": "KITE_WS_LIVE", "timestamp": at.isoformat(), "lot_size": LOT,
                       "leg": {"bidprice": bid, "askPrice": ask, "lastPrice": bid}}, at)
    bid_at = EXIT_AT - timedelta(seconds=20)
    writer.record({"tradingsymbol": SYMBOL, "source": "KITE_WS_LIVE", "timestamp": bid_at.isoformat(), "lot_size": LOT,
                   "leg": {"bidprice": EXIT_PX, "askPrice": EXIT_PX + 1, "lastPrice": EXIT_PX}}, bid_at)
    tape = TapeReplay(writer.path_for(DAY))
    idea = {"idea_id": "T", "kind": "OPTION", "symbol": "NIFTY", "side": "BUY", "family": "STAGED_BREAKOUT", "status": "CLOSED",
            "entry": CARD, "stop": STOP_PX, "targets": [487.95, EXIT_PX], "contract": {"option_type": "CE", "tradingsymbol": SYMBOL, "lot_size": LOT},
            "opened_session": DAY, "entry_at": TRIGGER.isoformat(),
            "events": [{"event_id": "a", "type": "ACTIVATED", "at": TRIGGER.isoformat(), "price": CARD, "detail": {}},
                       {"event_id": "x", "type": "TARGET_2_HIT", "at": EXIT_AT.isoformat(), "price": EXIT_PX,
                        "detail": {"final": True, "return_pct": 53.7}}]}
    seen = so.build_row(idea, None, "LIVE", COSTS, None, None, EXIT_AT, tape)
    assert seen["entry_fill"]["price"] == filled and seen["exit_fill"]["basis"] == "TAPE_BID_TOUCH"
    ledger = pl.paper_row({**seen, "gates": {}, "provenance": "LIVE"}, DAY, COSTS, tape)
    today = paper_today.price_result({"side": "BUY", "kind": "OPTION", "entry": CARD, "leg_entry": CARD, "initial_stop": STOP_PX,
                                      "contract": {"lot_size": LOT, "tradingsymbol": SYMBOL}, "entry_at": TRIGGER.isoformat()},
                                     EXIT_PX, COSTS, pl.cost_base(DAY), False,
                                     {"entry_fill": seen["entry_fill"], "exit_fill": seen["exit_fill"]}, EXIT_AT.isoformat())
    expected = oc.trade_net(filled, EXIT_PX, LOT, oc.costs_on_base(COSTS, pl.cost_base(DAY)), risk=risk, entry_quoted=True,
                            exit_quoted=True, symbol=SYMBOL, at_entry=TRIGGER.isoformat(), at_exit=EXIT_AT.isoformat())
    assert seen["net_rupees_1_lot"] == ledger["net_rupees_1_lot"] == today["net_rupees"] == expected["net_rupees"]
    assert round(ledger["net_r"], 2) == today["net_r"] == round(expected["net_r"], 2)
    assert ledger["entry_fill"] == filled and ledger["exit_fill_basis"] == "TAPE_BID_TOUCH"


def test_the_close_message_is_the_one_helper_at_card_prices_and_says_so():
    idea, event = closed_idea()
    got = net_result(idea, event, COSTS)
    same = oc.trade_net(CARD, EXIT_PX, LOT, COSTS, risk=CARD - STOP_PX, symbol=SYMBOL, at_entry=TRIGGER, at_exit=EXIT_AT)
    assert got["net_r"] == round(same["net_r"], 2) and got["net_rupees"] == same["net_rupees"]
    assert got["spread_estimate"] == same["slippage"] > 0     # no longer charges only
    text = result_line(idea, event, COSTS)
    assert "after charges and estimated spread, at card prices" in text and "R after costs" not in text


def test_every_after_costs_caller_reaches_the_one_net():
    import inspect
    assert "net_of" in inspect.getsource(so._rupees) and "net_of" in inspect.getsource(paper_today.price_result)
    assert "net_of" in inspect.getsource(pl.paper_row) and "trade_net" in inspect.getsource(net_result)


def test_the_daily_budget_exit_slippage_reads_the_class_of_the_leg():
    from shared.contracts import daily_budget
    def leg(symbol):
        return daily_budget.leg_at_stop({"name": symbol, "kind": "OPTION", "side": "BUY", "exchange": "NFO", "tradingsymbol": symbol,
                                         "current_stop": 200.0, "avg_entry": 250.0, "open_quantity": 100, "entry_charges": 50.0}, COSTS)
    assert leg("NIFTY26N1724500CE")["exit_slippage"] < leg("ICICIBANK26NOV1530CE")["exit_slippage"]   # was 0.5 % on both
    assert leg("NIFTY26N1724500CE")["exit_slippage"] == round(200.0 * oc.friction_for("NIFTY26N1724500CE", 200.0)["pct"] / 100 * 100, 2)
