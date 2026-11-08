"""T-2810 (found 5 Nov): a NIFTY 24500 CE record was stored carried=True on 4 Nov although the quantity held was
opened that day after the carried quantity went flat, and a partly closed carried leg's today P&L priced its closed and
open carried units at the carried lots' single average.

Root causes: (1) a record first seen before its fills took ``carried`` from Kite's ``overnight_quantity``, which stays
on the row all day, and nothing corrected it when the fills arrived (so the T-2168 carry-in repair refused the record:
"already carried into its first session"); (2) ``fills_basis.today_figures`` adjusted the carried units by
(carry price - previous close) with one carry price, although FIFO closes the oldest carried lot first.

Anonymised shapes of the test_personal_trades fixtures; fixed clock, no network."""
from datetime import datetime

import pytest

from trades import fills_basis
from trades.personal_trades import IST, PersonalTracker
from trades.personal_config import carry_still_open
from trades.tests.test_personal_trades import fill, kite_row
from trades.tests.test_t2168_carry_in_realised import env, read, stored  # noqa: F401  (fixture)

SYMBOL = "APLAPOLLO26OCT2140PE"
D4 = datetime(2026, 11, 4, tzinfo=IST)


def at(h, m):
    return D4.replace(hour=h, minute=m)


def reopened_row(day_fields=True, avg=118.0, ltp=121.0):
    """Carried 350 in, sold 350 at the open, bought 350 again: Kite still shows overnight 350 all day."""
    row = {**kite_row(350, avg, ltp, overnight=350, close=110.0), "tradingsymbol": SYMBOL}
    if day_fields:
        row.update(day_buy_quantity=350, day_sell_quantity=350)
    return row


def test_kite_overnight_quantity_alone_does_not_make_a_reopened_leg_carried():
    assert carry_still_open(reopened_row()) is False                             # old rule: overnight != 0 -> True
    assert carry_still_open({**reopened_row(), "day_sell_quantity": 175}) is True    # half the carry still held
    assert carry_still_open(reopened_row(day_fields=False)) is True               # no day fields: as before
    assert carry_still_open({"overnight_quantity": -350, "day_buy_quantity": 350}) is False   # a short, mirrored
    assert carry_still_open({"overnight_quantity": 0}) is False


def test_a_record_first_seen_before_its_fills_is_not_stored_carried(env):  # noqa: F811
    tracker, upstream, repo = env
    read(upstream, tracker, at(9, 20), [reopened_row()], None)                 # journal not captured yet
    assert stored(repo)["carried"] is False                                     # old: True


def test_the_first_fills_read_corrects_a_record_stored_carried(env):  # noqa: F811
    tracker, upstream, repo = env
    read(upstream, tracker, at(9, 20), [reopened_row(day_fields=False)], None)
    assert stored(repo)["carried"] is True                                      # nothing proves otherwise yet
    fills = [fill("SELL", 350, 112.0, at(9, 16), "s1", SYMBOL), fill("BUY", 350, 118.0, at(9, 18), "b1", SYMBOL)]
    read(upstream, tracker, at(9, 25), [reopened_row(day_fields=False)], fills)
    pos = stored(repo)
    assert pos["carried"] is False and pos["leg_no"] == 2                       # old: carried stayed True
    assert pos["opened_at"] == fills[1]["at"] and pos["opened_at_basis"] == "FIRST_FILL"
    assert pos["carry_corrected"]["ticket"] == "T-2810" and pos["carry_corrected"]["session"] == "2026-11-04"


def test_the_carry_in_corrects_a_stored_leg_two_before_its_number_is_reset():
    pos = {"carried": True, "session_date": "2026-11-04", "leg_no": 2, "pnl_basis": fills_basis.BASIS,
           "session_realised": {"session": "2026-11-04"}, "first_seen": "2026-11-04T09:20:00+05:30",
           "fill_list": [{"side": "BUY", "qty": 350, "price": 118.0, "time": "2026-11-04T09:18:00+05:30"}]}
    assert PersonalTracker._correct_false_carry(pos, at(23, 0)) is True
    assert pos["carried"] is False and pos["opened_at"] == "2026-11-04T09:18:00+05:30"
    # a real carried record (leg 1, or no fills read of its session) is left alone
    assert PersonalTracker._correct_false_carry({**pos, "carried": True, "leg_no": 1}, at(23, 0)) is False
    assert PersonalTracker._correct_false_carry({**pos, "carried": True, "session_realised": None}, at(23, 0)) is False


def test_a_partly_closed_carried_leg_prices_the_closed_and_open_lots_by_their_own_entries():
    """Two carried lots (75 @ 100, then 75 @ 140; average 120), previous close 110; today 75 sold @ 130, LTP 115."""
    cd = {"day": "2026-11-05", "quantity": 150, "carry_price": 120.0, "prev_close": 110.0, "closed_quantity": 75,
          "lots": [{"qty": 75, "price": 100.0}, {"qty": 75, "price": 140.0}], "reason": None}
    realised = 75 * (130 - 100)          # since entry, FIFO against the 100 lot: 2,250
    unrealised = 75 * (115 - 140)        # the 140 lot still open: -1,875
    tf = fills_basis.today_figures("BUY", "OPEN", realised, unrealised, True, cd)
    assert tf["realised_today"] == 75 * (130 - 110)      # 1,500 (old: 3,000 from the 120 average)
    assert tf["unrealised_today"] == 75 * (115 - 110)    # 375 (old: -1,125)
    assert tf["pnl_today"] == 1875.0
    no_lots = fills_basis.today_figures("BUY", "OPEN", realised, unrealised, True, {**cd, "lots": None})
    assert no_lots["pnl_today"] == 1875.0 and no_lots["realised_today"] == 3000.0   # the average, as before


def test_the_carry_day_keeps_the_carried_lots_and_the_open_average_today_uses_them():
    leg = {"carried": True, "session": "2026-11-05", "carry_quantity": 150, "carry_price": 120.0,
           "carry_prev_close": 110.0, "closed_qty": 75,
           "fill_list": [{"qty": 75, "price": 100.0, "carried": True}, {"qty": 75, "price": 140.0, "carried": True},
                         {"qty": 75, "price": 130.0, "side": "SELL"}]}
    pos: dict = {}
    PersonalTracker._set_carry_day(pos, leg, datetime(2026, 11, 5, 10, 0, tzinfo=IST))
    assert pos["carry_day"]["lots"] == [{"qty": 75, "price": 100.0}, {"qty": 75, "price": 140.0}]
    # open: the 140 lot (avg 140); marked at the previous close 110 for today
    assert PersonalTracker._open_avg_today(pos, 140.0, 75) == pytest.approx(110.0)   # old: 130 (120 average)
