"""T-2113 (owner 28 Oct 2026: "My day net is showing wrong values"): ONE day net in the Tracker day block.

Live 28 Oct (anonymised leg shapes, real prices): two legs carried from 27 Oct (one added to today), one leg opened
today and still open, one leg opened and closed today. Every screen summed the CLOSED legs only (Dashboard: the
monitor rows' net_today; Trades / Desk: day.closed_net) and showed -2,472.37, while the account's day was
-13,222.50 before charges: the open legs' P&L and the charges already paid on their entry orders were missing.

    day net = realised today + open P&L today at the latest price - charges paid today

V2 (owner 29 Oct, test_t2113_day_net_v2.py): the P&L part is each leg's since-entry figure (Kite positions P&L); the
move from the previous close is `m2m`, apart.

The old Tracker had no `day_net` block, so these tests fail on it."""
from datetime import datetime, timedelta, timezone

from trades import fills_basis
from trades.personal_trades import IST
from trades.tests.test_personal_trades import fill, kite_row, run, setup, sync  # noqa: F401

DAY = datetime(2026, 10, 28, tzinfo=IST)


def at(h, m, s=0):
    return DAY.replace(hour=h, minute=m, second=s)


def row(symbol, token, lot, qty, avg, ltp, overnight=0, close=None):
    # the contracts are November monthlies (26NOV, expiry 24 Nov 2026), not the shared row's 27 Oct: that expiry is
    # before this 28 Oct session and books every open leg as expired (contract_expired, committee review 13 Nov)
    return {**kite_row(qty, avg, ltp, overnight=overnight, close=close), "tradingsymbol": symbol,
            "expiry": "2026-11-24", "instrument_token": token, "lot_size": lot, "lots": qty // lot if qty and qty % lot == 0 else None}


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
    m2m = net["m2m"]   # V2 (owner 29 Oct): the move from the previous close is reported apart, not the headline
    assert m2m["realised"] == -2400.0 and m2m["unrealised"] == -10822.5 and m2m["gross"] == -13222.5
    assert net["gross"] == -10859.75   # each leg from its own entry (Kite positions P&L)
    budget = {leg["name"]: leg for leg in day["budget"]["legs"]}
    open_paid = round(budget[A]["entry_charges"] + budget[B]["entry_charges"] + budget[C]["entry_charges"], 2)
    assert budget[B]["entry_charges"] == 0.0     # carried, nothing added today: its order was an earlier session's
    assert net["charges_closed"] == by[D]["charges_today"] and net["charges_open"] == open_paid > 0
    assert net["charges"] == round(by[D]["charges_today"] + open_paid, 2)
    assert net["value"] == round(-10859.75 - net["charges"], 2)
    # the 28 Oct figures (config/costs.yaml): closed 72.37 + open entries 37.10 + 61.67 -> -11,030.89 (V1: -13,393.64)
    assert (net["charges_closed"], net["charges_open"], net["value"]) == (72.37, 98.77, -11030.89)
    # the old screens' figure (closed legs only) is not the day
    assert day["closed_net"] == by[D]["net_today"] != net["value"]
    assert net["date"] == "2026-10-28" and net["reason"] is None
    assert net["basis"] == fills_basis.DAY_NET_BASIS and net["source"] == fills_basis.DAY_NET_SOURCE
    assert net["state"] == "LIVE" and net["stale"] is False and net["as_of"] is not None
    # the day block's open figure is the rows' open figure (one price)
    assert day["unrealised"] == m2m["unrealised"]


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
    assert evening["state"] == "MARKET_CLOSED" and evening["stale"] is False
    # T-2791: the label is the session; the prices' basis and their (read) time are apart, for the tooltip
    assert evening["label"] == "Closed · 28 Oct" and evening["price_basis"] == "Wed 28 Oct close"
    assert evening["price_time"].startswith("read ")


def test_after_midnight_ist_but_before_midnight_utc_the_closed_session_is_served_never_relabelled_as_today(setup):
    """29 Oct 00:20 IST = 28 Oct 18:50 UTC: the UTC date is still the 28th. No session on the 29th yet, so the day net
    is the 28th's closing figure, dated the 28th and labelled closed; the 28th's legs are not re-labelled as today."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    closing = tracker.positions(at(15, 45, 1), "all")["day"]["day_net"]
    now = at(15, 45) + timedelta(hours=8, minutes=35)
    assert now.astimezone(timezone.utc).date().isoformat() == "2026-10-28"
    body = tracker.positions(now, "all")
    net = body["day"]["day_net"]
    assert net["date"] == "2026-10-28" and net["value"] == closing["value"] == -11030.89
    assert net["state"] == "MARKET_CLOSED" and net["stale"] is False and net["label"] == "Closed · 28 Oct"
    assert all(i["status"] == "OPEN" for i in body["items"])   # the 28th's closed leg is not a leg of the 29th


def test_live_29_oct_a_night_read_never_wipes_the_closed_sessions_day_net(setup):
    """Live 29 Oct 03:20 (776ac4f2): the Tracker restarted at 02:56 IST and read the account; Kite still served the
    28th's fills, which the calendar-day filter dropped as not today's, so every open leg's P&L became unknown and the
    recomputed day net was "Not available" on Dashboard, Trades and Desk. The 28th's closing figure is served."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    night = at(15, 45) + timedelta(hours=11, minutes=11)   # 29 Oct 02:56 IST, the process-start read
    run(sync(upstream, tracker, night, price_alerts=False))
    rows = tracker.positions(night + timedelta(minutes=24), "open")
    net = rows["day"]["day_net"]
    by = {i["tradingsymbol"]: i for i in rows["items"]}
    assert by[A]["unrealised"] is not None and by[C]["unrealised"] is not None   # T-2158: the 28th's fills kept
    assert (net["date"], net["value"], net["state"]) == ("2026-10-28", -11030.89, "MARKET_CLOSED")
    assert net["label"] == "Closed · 28 Oct" and net["as_of"] is not None and net["kept"] is True
    # a read on the 29th never overwrote the 28th's kept figure
    run(sync(upstream, tracker, night + timedelta(minutes=30), price_alerts=False))
    assert tracker.positions(night + timedelta(minutes=31), "open")["day"]["day_net"]["value"] == -11030.89


def test_off_market_without_a_kept_close_says_so_never_a_figure(setup):
    """No read succeeded after the 28th's close (here: the last read at 15:00, in the session): nothing was kept, so
    the night says the 28th's day net was not kept, with the reason, instead of a recomputed or a zero figure."""
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 0))
    net = tracker.positions(at(15, 0) + timedelta(hours=12), "open")["day"]["day_net"]
    assert net["date"] == "2026-10-28" and net["value"] is None and net["state"] == "NOT_KEPT"
    assert net["stale"] is True and "no day net kept for the 2026-10-28 session" in net["reason"]


def test_a_day_without_trades_is_zero_said_as_no_trades(setup):
    tracker, upstream, _ = setup
    upstream.positions_body, upstream.fills = {"open": [], "net": [], "day": []}, []
    run(sync(upstream, tracker, at(15, 45), price_alerts=False))
    live = tracker.positions(at(15, 46), "open")["day"]["day_net"]
    assert live["value"] == 0.0 and live["legs"] == 0 and live["label"].startswith("no trades today · Closed · 28 Oct")
    night = tracker.positions(at(15, 46) + timedelta(hours=10), "open")["day"]["day_net"]
    assert (night["value"], night["label"], night["date"]) == (0.0, "Closed · 28 Oct · no trades", "2026-10-28")


def test_an_unknown_evening_read_never_replaces_the_kept_known_close(setup):
    tracker, upstream, _ = setup
    session_28_oct(tracker, upstream, last=at(15, 45))
    upstream.fills = None   # a later evening read whose fills fail
    run(sync(upstream, tracker, at(21, 0), price_alerts=False))
    assert tracker.positions(at(15, 45) + timedelta(hours=10), "open")["day"]["day_net"]["value"] == -11030.89


def test_day_net_unknown_part_is_unknown_never_a_partial_sum():
    legs = [{"name": "x", "status": "CLOSED", "book_gross": 100.0, "realised_today": 100.0,
             "unrealised_today": 0.0, "charges_today": 5.0},
            {"name": "y", "status": "OPEN", "book_gross": None, "book_reason": "no last price",
             "realised_today": 0.0, "unrealised_today": None, "charges_today": 1.0, "reason": "no last price"}]
    out = fills_basis.day_net(legs)
    assert out["value"] is None and out["reason"] == "y: no last price" and out["charges"] == 6.0
    assert out["m2m"]["gross"] is None and out["m2m"]["reason"] == "y: no last price"
