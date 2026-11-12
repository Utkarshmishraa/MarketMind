"""T-3178: a row's pnl_today / realised_today are valued in the broker session of the book, not the calendar day.

Live 7 Nov 2026 (after Kite's book reset for the next session): the Trades rows still showed Friday's money as
"today" because the row figures were the leg's last fills read, whatever session that was. Now a leg whose figures are
of an earlier session than the book's (``book_day``, kept by ``_read_day``) books nothing today; its open move is
unknown with a reason until a read of the new session values it. Before the reset the book is still the last
session's, so its figures stay. The old code returned Monday's 5,250 in both cases."""
from datetime import datetime, timedelta

from shared.contracts.session_date import IST
from trades import fills_basis
from trades.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401

TUESDAY_PRE_OPEN = datetime(2026, 10, 6, 7, 30, tzinfo=IST)


def _monday_leg(tracker, upstream):
    """Mon 5 Oct: buy 700 @ 50, sell 350 @ 60, LTP 55: realised 3,500, open 1,750, today 5,250."""
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    fills = [fill("BUY", 700, 50.0, t[0], "b1"), fill("SELL", 350, 60.0, t[1], "s1")]
    scenario(upstream, [kite_row(350, 50.0, 55.0, close=48.0)], fills)
    run(sync(upstream, tracker, t[2], price_alerts=False))
    [leg] = tracker.positions(t[2], "all")["items"]
    assert leg["realised_today"] == 3500.0 and leg["pnl_today"] == 5250.0
    assert tracker.state["book_day"] == "2026-10-05"


def test_after_the_book_reset_the_row_books_nothing_of_the_earlier_session(setup):
    tracker, upstream, _ = setup
    _monday_leg(tracker, upstream)
    tracker.state["book_day"] = "2026-10-06"          # the read after Kite's reset: the book is Tuesday's
    [leg] = tracker.positions(TUESDAY_PRE_OPEN, "all")["items"]
    assert leg["status"] == "OPEN"
    assert leg["realised_today"] == 0.0                                    # old: 3,500 (Monday's sale)
    assert leg["pnl_today"] is None and leg["unrealised_today"] is None   # old: 5,250 (Monday's money)
    assert leg["pnl_today_basis"] == fills_basis.PNL_TODAY_EARLIER_SESSION_BASIS
    assert "2026-10-06" in leg["pnl_today_reason"] and "2026-10-05" in leg["pnl_today_reason"]
    assert leg["pnl_since_entry"] == 5250.0                               # since entry never changes


def test_before_the_reset_the_book_is_still_the_last_session(setup):
    tracker, upstream, _ = setup
    _monday_leg(tracker, upstream)
    [leg] = tracker.positions(TUESDAY_PRE_OPEN, "all")["items"]   # calendar Tuesday, book still Monday's
    assert leg["realised_today"] == 3500.0 and leg["pnl_today"] == 5250.0


def test_earlier_session_today_closed_leg_is_zero():
    out = fills_basis.earlier_session_today("CLOSED", "2026-11-06", "2026-11-09")
    assert out["pnl_today"] == out["realised_today"] == out["unrealised_today"] == 0.0
    assert out["pnl_today_reason"] is None
