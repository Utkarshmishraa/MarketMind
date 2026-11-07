"""T-3180 (owner Sat 7 Nov 07:15): Kite after its morning reset +29,073; Trades "Open P&L +1.18 L, Check against Kite: match".

Kite's book holds the sales since its last reset + open quantity x (LTP - average); a reset drops the sales. The old row
figure (gross_since_entry) kept them, the old day net added money booked in EARLIER sessions, and the header said Today
over Friday's figures. Figures below are the owner's two legs: NIFTY 24800 CE 65 @ 370.20 at 447 (+4,992, booked
44,313.75) and BANKNIFTY 58000 CE 30 @ 1,129.35 at 1,375 (+7,369.50, booked 44,244). Mocked Kite, fixed clock."""
from datetime import datetime

import pytest

from trades import fills_basis
from trades.personal_trades import IST
from trades.tests.test_personal_trades import fill, kite_row, run, setup, sync  # noqa: F401

A, B = "NIFTY26NOV24800CE", "BANKNIFTY26NOV58000CE"
OPEN = round(4992.0 + 7369.5, 2)
BOOKED = round(44313.75 + 44244.0, 2)


def at(day, h, m=0):
    return datetime.fromisoformat(f"{day}T{h:02d}:{m:02d}:00").replace(tzinfo=IST)


def row(symbol, token, lot, qty, avg, ltp, overnight=0, pnl=999999.0):
    return {**kite_row(qty, avg, ltp, overnight=overnight, pnl=pnl), "tradingsymbol": symbol, "instrument_token": token,
            "lot_size": lot, "lots": qty // lot}


def friday(tracker, upstream, day):
    """The session of the two part-exited legs; the last read after the close, as Kite's book shows them that day."""
    upstream.fills = [fill("BUY", 325, 200.0, at(day, 9, 20), "a1", A), fill("BUY", 65, 370.2, at(day, 10), "a2", A),
                      fill("SELL", 325, 336.35, at(day, 14), "a3", A),
                      fill("BUY", 90, 600.0, at(day, 9, 30), "b1", B), fill("BUY", 30, 1129.35, at(day, 10), "b2", B),
                      fill("SELL", 90, 1091.6, at(day, 14), "b3", B)]
    rows = [row(A, 1, 65, 65, 226.58, 447.0, pnl=49305.75), row(B, 2, 30, 30, 744.11, 1375.0, pnl=51613.5)]
    upstream.positions_body = {"open": rows, "net": rows, "day": []}
    run(sync(upstream, tracker, at(day, 15, 0), price_alerts=False))
    run(sync(upstream, tracker, at(day, 16, 30), price_alerts=False))


def reset_book(upstream):
    """Kite's book after its morning reset: the open lots only, carried overnight, no sales."""
    rows = [row(A, 1, 65, 65, 370.2, 447.0, overnight=65, pnl=4992.0),
            row(B, 2, 30, 30, 1129.35, 1375.0, overnight=30, pnl=7369.5)]
    upstream.positions_body = {"open": rows, "net": rows, "day": []}
    upstream.fills = []


def legs(body):
    return {i["tradingsymbol"]: i for i in body["items"]}


def test_friday_evening_the_book_total_is_kite_s_with_the_sales_and_the_open_figure_is_the_open_lots(setup):
    """The T-3089 / T-3090 reconciliation stays: every sale of the session + open lots = Kite's total that day."""
    tracker, upstream, _ = setup
    friday(tracker, upstream, "2026-11-06")
    body = tracker.positions(at("2026-11-06", 20), "open")
    book, net = body["day"]["kite_book"], body["day"]["day_net"]
    assert book == {"session": "2026-11-06", "gross": 100919.25, "booked": BOOKED, "open": OPEN, "reason": None}
    assert net["gross"] == 100919.25 and net["closed_gross"] == BOOKED and net["open_gross"] == OPEN
    assert body["day"]["view"]["is_today"] is True
    assert legs(body)[A]["open_pnl"] == 4992.0 and legs(body)[A]["booked_today"] == 44313.75
    assert legs(body)[A]["gross_since_entry"] == 49305.75   # the since-entry figure stays, for what it is


def test_saturday_morning_the_rows_are_the_open_lots_and_the_page_names_friday(setup):
    tracker, upstream, _ = setup
    friday(tracker, upstream, "2026-11-06")
    body = tracker.positions(at("2026-11-07", 7, 15), "open")
    by, day = legs(body), body["day"]
    assert by[A]["open_pnl"] == 4992.0 and by[B]["open_pnl"] == 7369.5
    assert by[A]["booked_today"] == 44313.75 and by[B]["booked_today"] == 44244.0   # never lost
    view = day["view"]
    assert view["is_today"] is False and view["session"] == "2026-11-06" and view["words"] == "Fri 6 Nov"
    assert view["price_basis"] == "Fri 6 Nov close"
    assert day["day_net"]["label"] == "Closed · 6 Nov"
    assert day["kite_book"]["session"] == "2026-11-06"


def test_a_morning_read_of_the_reset_book_moves_the_book_figure_with_no_manual_step(setup):
    """After the reset the book has no sales: the figure compared with Kite is the open lots alone, +12,361.50 here and
    +29,073.25 on the owner's eight legs; the sales stay on the row as booked earlier."""
    tracker, upstream, _ = setup
    friday(tracker, upstream, "2026-10-30")
    reset_book(upstream)
    run(sync(upstream, tracker, at("2026-11-02", 8, 30), price_alerts=False))
    body = tracker.positions(at("2026-11-02", 8, 31), "open")
    by, day = legs(body), body["day"]
    assert day["kite_book"] == {"session": "2026-11-02", "gross": OPEN, "booked": 0.0, "open": OPEN, "reason": None}
    assert by[A]["open_pnl"] == 4992.0 and by[B]["open_pnl"] == 7369.5
    assert by[A]["booked_today"] == 0.0 and by[A]["booked_earlier"] == 44313.75
    assert day["view"]["is_today"] is False and day["view"]["words"] == "Fri 30 Oct"   # Monday pre-open: Friday's figures
    assert day["day_net"]["label"] == "Closed · 30 Oct"


def test_in_session_a_part_exit_reconciles_and_friday_s_sales_stay_out_of_the_day(setup):
    """Old: Monday's day net added the 44,313.75 booked on Friday (gross_since_entry), which Kite's book no longer has."""
    tracker, upstream, _ = setup
    friday(tracker, upstream, "2026-10-30")
    reset_book(upstream)
    run(sync(upstream, tracker, at("2026-11-02", 9, 16), price_alerts=False))
    upstream.fills = [fill("SELL", 30, 500.0, at("2026-11-02", 10), "m1", A)]
    kite_a = round((500.0 - 370.2) * 30 + (447.0 - 370.2) * 35, 2)   # Kite's row: the sale + the 35 lots still open
    rows = [row(A, 1, 65, 35, 370.2, 447.0, overnight=65, pnl=kite_a),
            row(B, 2, 30, 30, 1129.35, 1375.0, overnight=30, pnl=7369.5)]
    upstream.positions_body = {"open": rows, "net": rows, "day": []}
    run(sync(upstream, tracker, at("2026-11-02", 10, 5), price_alerts=False))
    body = tracker.positions(at("2026-11-02", 10, 5), "open")
    by, day = legs(body), body["day"]
    assert by[A]["open_pnl"] == 2688.0                     # 35 x (447 - 370.20)
    assert by[A]["booked_today"] == 3894.0 and by[A]["booked_earlier"] == 44313.75
    assert day["kite_book"]["gross"] == round(kite_a + 7369.5, 2) == day["day_net"]["gross"]
    assert day["kite_book"]["booked"] == 3894.0 and day["kite_book"]["open"] == round(2688.0 + 7369.5, 2)
    assert day["view"]["is_today"] is True and "price_basis" not in day["view"]


@pytest.mark.parametrize("name,side,realised,unreal", [
    ("bought option", "BUY", 1000.0, 250.0), ("sold option", "SELL", -400.0, 300.0),
    ("stock", "BUY", 0.0, -75.5), ("futures short", "SELL", 900.0, -120.0)])
def test_the_split_is_the_same_for_every_segment(name, side, realised, unreal):
    pos = {"status": "OPEN", "side": side, "realised": realised, "unrealised": unreal,
           "carry_in": {"realised_before": 500.0}}
    c = fills_basis.pnl_contract(pos, None, True)
    assert c["open_pnl"] == unreal and c["booked_today"] == realised and c["booked_earlier"] == 500.0
    assert c["book_gross"] == round(realised + unreal, 2)
    assert c["gross_since_entry"] == round(realised + 500.0 + unreal, 2)


def test_a_closed_leg_has_no_open_figure_and_its_book_figure_leaves_out_earlier_sessions():
    c = fills_basis.pnl_contract({"status": "CLOSED", "side": "BUY", "realised": 700.0,
                                  "carry_in": {"realised_before": 200.0}}, None, True)
    assert c["open_pnl"] is None and c["book_gross"] == 700.0 and c["gross_since_entry"] == 900.0


def test_an_unknown_figure_stays_unknown_never_zero():
    c = fills_basis.pnl_contract({"status": "OPEN", "side": "BUY", "realised": None, "unrealised": None}, None, False)
    assert c["open_pnl"] is None and c["book_gross"] is None
    out = fills_basis.day_net([{"name": "x", "status": "OPEN", "book_gross": None, "open_pnl": None,
                                "book_reason": "no last price", "realised_today": None, "unrealised_today": None,
                                "charges_today": 0.0}])
    assert out["gross"] is None and out["open_gross"] is None and out["closed_gross"] is None
    assert "no last price" in out["reason"]
