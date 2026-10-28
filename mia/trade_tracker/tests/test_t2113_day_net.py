"""T-2113 (owner 28 Oct 2026: "My day net is showing wrong values"): ONE day net in the Tracker day block.

Live 28 Oct (anonymised leg shapes, real prices): two legs carried from 27 Oct (one added to today), one leg opened
today and still open, one leg opened and closed today. Every screen summed the CLOSED legs only (Dashboard: the
monitor rows' net_today; Trades / Desk: day.closed_net) and showed -2,472.37, while the account's day was
-13,222.50 before charges: the open legs' P&L and the charges already paid on their entry orders were missing.

    day net = realised today + open P&L today at the latest price - charges paid today

The old Tracker had no `day_net` block, so these tests fail on it."""
from datetime import datetime, timedelta, timezone

from trade_tracker import fills_basis
from trade_tracker.personal_trades import IST
from trade_tracker.tests.test_personal_trades import fill, kite_row, run, setup, sync  # noqa: F401

DAY = datetime(2026, 10, 28, tzinfo=IST)


def at(h, m, s=0):
    return DAY.replace(hour=h, minute=m, second=s)


def row(symbol, token, lot, qty, avg, ltp, overnight=0, close=None):
    return {**kite_row(qty, avg, ltp, overnight=overnight, close=close), "tradingsymbol": symbol,
            "instrument_token": token, "lot_size": lot, "lots": qty // lot if qty and qty % lot == 0 else None}


A, B, C, D = "IDXA26NOV22500CE", "IDXA26NOV22700CE", "STKB26NOV1200CE", "STKC26NOV520PE"


def fills_28_oct():
    return [fill("BUY", 500, 39.35, at(9, 27, 12), "c1", C), fill("BUY", 800, 15.7, at(10, 40, 57), "d1", D),
            fill("BUY", 65, 461.0, at(10, 54, 45), "a1", A), fill("SELL", 800, 12.7, at(12, 43, 36), "d2", D),
            fill("BUY", 500, 24.95, at(13, 31, 8), "c2", C)]


def session_28_oct(tracker, upstream, last=at(15, 0)):
    """09:16 first read (two carried legs), then the day's fills; the last read at `last`."""
    carried = [row(A, 11, 65, 65, 548.9, 590.0, overnight=65, close=593.85),
               row(B, 12, 65, 65, 472.8, 470.0, overnight=65, close=464.2)]
    upstream.positions_body = {"open": carried, "net": carried, "day": []}
    upstream.fills = []
    run(sync(upstream, tracker, at(9, 16), price_alerts=False))
    final = [row(A, 11, 65, 130, 504.95, 541.9, overnight=65, close=593.85),
             row(B, 12, 65, 65, 472.8, 418.75, overnight=65, close=464.2),
             row(C, 13, 500, 1000, 32.15, 22.4), row(D, 14, 800, 0, 0.0, 12.7)]
    upstream.positions_body = {"open": [r for r in final if r["quantity"]], "net": final, "day": []}
    upstream.fills = fills_28_oct()
    run(sync(upstream, tracker, last - timedelta(seconds=5), price_alerts=False))
    run(sync(upstream, tracker, last, price_alerts=False))


def test_day_net_counts_open_legs_and_todays_entry_charges_on_the_28_oct_shape(setup):
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream)
    body = tracker.positions(at(15, 0, 2), "all")
    day, net = body["day"], body["day"]["day_net"]
    by = {i["tradingsymbol"]: i for i in body["items"]}
    assert by[D]["status"] == "CLOSED" and by[A]["carried"] is True and by[B]["carried"] is True
    # the legs' own today figures (carried lots from the 27 Oct close 593.85 / 464.2)
    assert by[A]["pnl_today"] == 1881.75 and by[B]["pnl_today"] == -2954.25 and by[C]["pnl_today"] == -9750.0
    assert by[D]["pnl_today"] == -2400.0
    assert net["realised"] == -2400.0 and net["unrealised"] == -10822.5 and net["gross"] == -13222.5
    budget = {leg["name"]: leg for leg in day["budget"]["legs"]}
    open_paid = round(budget[A]["entry_charges"] + budget[B]["entry_charges"] + budget[C]["entry_charges"], 2)
    assert budget[B]["entry_charges"] == 0.0     # carried, nothing added today: its order was an earlier session's
    assert net["charges_closed"] == by[D]["charges_today"] and net["charges_open"] == open_paid > 0
    assert net["charges"] == round(by[D]["charges_today"] + open_paid, 2)
    assert net["value"] == round(-13222.5 - net["charges"], 2)
    # the live 28 Oct figures (config/costs.yaml): closed 72.37 + open entries 37.10 + 61.67 -> -13,393.64
    assert (net["charges_closed"], net["charges_open"], net["value"]) == (72.37, 98.77, -13393.64)
    # the old screens' figure (closed legs only) is not the day
    assert day["closed_net"] == by[D]["net_today"] != net["value"]
    assert net["date"] == "2026-10-28" and net["reason"] is None
    assert net["basis"] == fills_basis.DAY_NET_BASIS and net["source"] == fills_basis.DAY_NET_SOURCE
    assert net["state"] == "LIVE" and net["stale"] is False and net["as_of"] is not None
    # the day block's open figure is the rows' open figure (one price)
    assert day["unrealised"] == net["unrealised"]


def test_day_net_in_the_session_says_stale_when_the_last_read_is_old(setup):
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream)
    net = tracker.positions(at(15, 5), "all")["day"]["day_net"]
    assert net["stale"] is True and net["state"] == "STALE" and "stale" in net["label"]
    assert net["as_of"] == at(15, 0).astimezone(timezone.utc).isoformat()   # as current as its oldest price


def test_day_net_after_the_close_is_the_same_figure_labelled_market_closed(setup):
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    live = tracker.positions(at(15, 45, 1), "all")["day"]["day_net"]
    evening = tracker.positions(at(23, 10), "all")["day"]["day_net"]   # 17:40 UTC, still 28 Oct in IST
    assert evening["value"] == live["value"] and evening["value"] is not None
    assert evening["state"] == "MARKET_CLOSED" and evening["stale"] is False and "market closed" in evening["label"]


def test_after_midnight_ist_but_before_midnight_utc_the_old_day_is_never_shown_as_today(setup):
    """29 Oct 00:20 IST = 28 Oct 18:50 UTC: the UTC date is still the 28th. No positions read on the 29th yet, so the
    29th has no net yet; the 28th's legs are not re-labelled as today."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    now = at(15, 45) + timedelta(hours=8, minutes=35)
    assert now.astimezone(timezone.utc).date().isoformat() == "2026-10-28"
    body = tracker.positions(now, "all")
    net = body["day"]["day_net"]
    assert net["date"] == "2026-10-29" and net["value"] is None and net["stale"] is True
    assert net["state"] == "NO_READ_TODAY" and "no positions read yet" in net["reason"]
    assert all(i["status"] == "OPEN" for i in body["items"])   # the 28th's closed leg is not a leg of the 29th


def test_day_net_unknown_part_is_unknown_never_a_partial_sum():
    legs = [{"name": "x", "status": "CLOSED", "realised_today": 100.0, "unrealised_today": 0.0, "charges_today": 5.0},
            {"name": "y", "status": "OPEN", "realised_today": 0.0, "unrealised_today": None, "charges_today": 1.0,
             "reason": "no last price"}]
    out = fills_basis.day_net(legs)
    assert out["value"] is None and out["reason"] == "y: no last price" and out["charges"] == 6.0
