"""T-2158 (live 29 Oct 02:56 IST): a Tracker read after midnight IST dropped the last session's fills.

Kite serves the account as one day's book (GET /trades: "all executed trades for the day"; positions `day`: that day's
activity; `overnight_quantity`: carried forward overnight; https://kite.trade/docs/connect/v3/orders/ and
https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-10-29) and documents no reset time. Between the close and
the reset it still serves that session's fills. The old `_legs` kept only fills of the IST calendar date of the read,
so a read at 00:20 / 06:30 IST (or a 09:20 read before Kite reset its book) found none of the 28th's fills, every
open leg failed the net-quantity check and its P&L became unknown (KITE_NET_AVERAGE_NO_FILLS) until the next session.
Fixed: the session of a fill is its trading session (market_schedule.session_of), never the calendar date.
Shapes: the anonymised 28 Oct legs of test_t2113_day_net (fixed clock)."""
from datetime import datetime, timedelta

import market_schedule
from trade_tracker import fills_basis
from trade_tracker.personal_trades import IST
from trade_tracker.tests.test_personal_trades import run, setup, sync  # noqa: F401
from trade_tracker.tests.test_t2113_day_net import A, B, C, at, row, session_28_oct

NEXT = datetime(2026, 10, 29, tzinfo=IST)


def read_at(tracker, upstream, hour, minute):
    """The 28th's book (positions + fills) still served by Kite, read on 29 Oct at hour:minute IST."""
    session_28_oct(tracker, upstream, last=at(15, 45))
    closing = {i["tradingsymbol"]: i for i in tracker.positions(at(15, 45, 1), "open")["items"]}
    now = NEXT.replace(hour=hour, minute=minute)
    run(sync(upstream, tracker, now, price_alerts=False))
    body = tracker.positions(now + timedelta(seconds=30), "open")
    return closing, {i["tradingsymbol"]: i for i in body["items"]}, body


def assert_legs_keep_their_pnl(closing, by):
    assert set(by) == {A, B, C}
    for symbol in (A, B, C):
        assert by[symbol]["pnl_basis"] == fills_basis.BASIS, symbol      # old: KITE_NET_AVERAGE_NO_FILLS
        assert by[symbol]["unrealised"] is not None, symbol              # old: None (Trades / Desk dashes)
        assert by[symbol]["unrealised"] == closing[symbol]["unrealised"], symbol
        assert by[symbol]["leg_no"] == closing[symbol]["leg_no"]         # the same legs, never closed and reopened


def test_a_read_at_00_20_ist_keeps_the_28th_fills_and_every_open_legs_pnl_labelled_closed(setup):
    tracker, upstream, _ = setup
    closing, by, body = read_at(tracker, upstream, 0, 20)
    assert_legs_keep_their_pnl(closing, by)
    assert by[A]["carried"] is True and by[C]["carried"] is False         # still the 28th's legs
    price = tracker.position_price(by[C], NEXT.replace(hour=0, minute=20, second=30))
    assert price["label"].startswith("Closed · 28 Oct · last price") and price["stale"] is False
    net = body["day"]["day_net"]   # the T-2113 store is unchanged: the 28th's kept closing figure
    assert (net["date"], net["value"], net["state"], net["label"]) == ("2026-10-28", -13393.64, "MARKET_CLOSED",
                                                                       "Closed · 28 Oct")


def test_a_read_at_06_30_ist_keeps_the_28th_fills_and_every_open_legs_pnl(setup):
    tracker, upstream, _ = setup
    closing, by, body = read_at(tracker, upstream, 6, 30)
    assert_legs_keep_their_pnl(closing, by)
    assert body["day"]["day_net"]["value"] == -13393.64 and body["day"]["day_net"]["kept"] is True


def test_a_read_at_09_20_ist_before_kite_resets_its_book_keeps_the_28th_legs(setup):
    """In the session but Kite still serves the 28th's book (its reset time is not documented): the fills are the
    28th's session, the legs are the 28th's and keep their P&L, nothing is closed or re-numbered."""
    tracker, upstream, _ = setup
    closing, by, _ = read_at(tracker, upstream, 9, 20)
    assert_legs_keep_their_pnl(closing, by)
    assert all(r["status"] == "OPEN" for r in tracker.positions(NEXT.replace(hour=9, minute=21), "all")["items"]
               if r["tradingsymbol"] in (A, B, C))


def test_after_kite_resets_overnight_the_open_legs_are_carried_into_the_next_session_never_closed(setup):
    """06:30 IST, Kite already reset: no fills, every held contract shows its overnight quantity. The read's broker
    day is the 29th (an open leg of the 28th is carried overnight), so the legs are carried into the 29th as leg 1
    (T-405), never closed as a renumbered leg of the 28th."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    reset = [row(A, 11, 65, 130, 504.95, 541.9, overnight=130, close=541.9),
             row(B, 12, 65, 65, 472.8, 418.75, overnight=65, close=418.75),
             row(C, 13, 500, 1000, 32.15, 22.4, overnight=1000, close=22.4)]
    upstream.positions_body = {"open": reset, "net": reset, "day": []}
    upstream.fills = []
    now = NEXT.replace(hour=6, minute=30)
    run(sync(upstream, tracker, now, price_alerts=False))
    items = tracker.positions(now + timedelta(seconds=30), "all")["items"]
    held = [i for i in items if i["tradingsymbol"] in (A, B, C)]
    assert len(held) == 3 and all(i["status"] == "OPEN" for i in held)
    assert all(i["carried"] is True for i in held)


def test_session_of_is_the_last_session_on_or_before_the_instant():
    sched = market_schedule.load()
    assert market_schedule.session_of(at(10, 54), sched).isoformat() == "2026-10-28"
    for h, m in ((0, 20), (6, 30), (8, 59)):
        assert market_schedule.session_of(NEXT.replace(hour=h, minute=m), sched).isoformat() == "2026-10-28"
    assert market_schedule.session_of(NEXT.replace(hour=9, minute=20), sched).isoformat() == "2026-10-29"
    saturday = datetime(2026, 10, 31, 11, 0, tzinfo=IST)
    assert market_schedule.session_of(saturday, sched).isoformat() == "2026-10-30"
