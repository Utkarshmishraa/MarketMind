"""T-2791 + T-2794 (5 Nov 2026, NIFTY NOV 23450 CE). Fixed clock, mocked Kite reads; both fail on the old code.

T-2791: off-market the day net said "Closed · 4 Nov · last price 02:56": 02:56 was when the positions were READ, not a
price time. Now the label is the closed session only ("Closed · 4 Nov"); the prices' basis ("Wed 4 Nov close") and their
time said for what it is ("read 02:56" / "traded 15:29") ride beside it for the tooltip.

T-2794: the opened event said "BUY 65 at avg 484.025" and the Events list "Personal opened · 514.80" while the entry was
519.60. Root cause: on 3 Nov a first lot (bought 448.45, sold 464.15) was closed before the 13:53 buy at 519.60; the
read that first saw the new position had no fills leg for it, so the Tracker quoted Kite's net ``average_price``, which
is the DAY's buy average ((448.45 + 519.60) / 2 = 484.025), as the entry; 514.80 was the last traded price at that read,
shown as the event's figure. Now the sentence names a blended average as one, and the served event states the entry
the page uses (the average now) with the first-seen price labelled."""
from datetime import timedelta

from trades import live_ticks
from trades.personal_rules import opened_event_view
from trades.tests.test_personal_trades import NOW, fill, kite_row, run, setup, sync  # noqa: F401

LOT = 350


def row(qty, avg, ltp, sold=0):
    return {**kite_row(qty, avg, ltp), "buy_quantity": qty + sold, "sell_quantity": sold}


def opened(tracker, at):
    item = tracker.positions(at, "open")["items"][0]
    return item, next(e for e in item["events"] if e["type"] == "PERSONAL_OPENED")


def test_t2794_a_blended_kite_average_is_never_stated_as_the_entry_and_the_event_says_the_entry_used(setup):
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 10, 20)]
    first = [fill("BUY", LOT, 50.0, t[0], "a"), fill("SELL", LOT, 55.0, t[1], "b")]
    upstream.positions_body = {"open": [], "net": [row(0, 0.0, 55.0, sold=LOT)], "day": []}
    upstream.fills = first
    run(sync(upstream, tracker, t[1] + timedelta(minutes=1), price_alerts=False))
    # 10:20 a new buy at 52.00; the journal does not have it yet; Kite's net average is the day's buy average (51)
    upstream.positions_body = {"open": [row(LOT, 51.0, 54.0, sold=LOT)], "net": [row(LOT, 51.0, 54.0, sold=LOT)],
                               "day": []}
    run(sync(upstream, tracker, t[2] + timedelta(seconds=30), price_alerts=False))
    stored = tracker.events_for(opened(tracker, t[2] + timedelta(seconds=31))[0]["id"])[0]
    assert "at avg 51.0" not in stored["message"]                    # old: "... BUY 350 at avg 51.0 is now tracked."
    assert "Kite's day average 51.0 blends the 350 closed earlier today" in stored["message"]
    assert stored["exits_today"] == LOT and stored["avg_basis"] == "KITE_NET_AVERAGE"
    # the journal catches up: the fills give the leg's entry (52.00); the event says it, the first-seen price labelled
    upstream.fills = [*first, fill("BUY", LOT, 52.0, t[2], "c")]
    run(sync(upstream, tracker, t[2] + timedelta(minutes=1), price_alerts=False))
    item, event = opened(tracker, t[2] + timedelta(minutes=1, seconds=1))
    assert item["avg_price"] == 52.0 and event["entry"] == 52.0     # old: no entry; the list showed 54.00 (traded)
    assert event["price"] == 54.0 and (event["side"], event["quantity"]) == ("BUY", LOT)
    assert event["message"] == ("Opened 5 Oct 10:20 · BUY 350 · traded ₹54.00 when first seen; average now ₹52.00 "
                                "(the 51 recorded when first seen was Kite's day average at that read, which blends "
                                "any lot of this contract closed earlier that day).")


def test_t2794_the_live_3_nov_event_reads_with_the_entry_the_fills_card_uses():
    payload = {"event_type": "PERSONAL_OPENED", "event_timestamp": "2026-11-03T08:23:09.394890+00:00",
               "side": "BUY", "quantity": 65, "price": 514.8, "avg_price": 484.025}
    got = opened_event_view(payload, {"avg_price": 519.6, "side": "BUY", "quantity": 65})
    assert got["entry"] == 519.6
    assert got["message"].startswith("Opened 3 Nov 13:53 · BUY 65 · traded ₹514.80 when first seen; average now ₹519.60")
    assert "484.025 recorded when first seen was Kite's day average" in got["message"]
    same = opened_event_view({**payload, "avg_price": 519.6}, {"avg_price": 519.6})
    assert same["message"] == "Opened 3 Nov 13:53 · BUY 65 · traded ₹514.80 when first seen; average now ₹519.60."


def test_t2791_the_closed_day_net_label_is_the_session_and_the_read_time_is_called_a_read(setup):
    tracker, upstream, _ = setup
    evening = NOW.replace(hour=15, minute=45)
    upstream.positions_body = {"open": [row(LOT, 50.0, 54.0)], "net": [row(LOT, 50.0, 54.0)], "day": []}
    upstream.fills = [fill("BUY", LOT, 50.0, NOW, "a")]
    run(sync(upstream, tracker, evening, price_alerts=False))
    net = tracker.positions(evening + timedelta(hours=1), "open")["day"]["day_net"]
    assert net["state"] == "MARKET_CLOSED" and net["value"] is not None
    assert net["label"] == "Closed · 5 Oct"                          # old: "Closed · 5 Oct · last price 15:45"
    assert (net["price_basis"], net["price_time"]) == ("Mon 5 Oct close", "read 15:45")


def test_t2854_before_the_open_the_closed_label_names_the_previous_session(setup):
    """T-2854 (live 5 Nov before the open: 'Closed · 5 Nov', tooltip 'prices: Thu 5 Nov close' before 5 Nov had
    traded): in the pre-open of Tue 6 Oct the prices are Mon 5 Oct's close."""
    tracker, upstream, _ = setup
    pre_open = NOW.replace(day=6, hour=9, minute=5)
    upstream.positions_body = {"open": [row(LOT, 50.0, 54.0)], "net": [row(LOT, 50.0, 54.0)], "day": []}
    upstream.fills = []
    run(sync(upstream, tracker, pre_open, price_alerts=False))
    net = tracker.positions(pre_open + timedelta(minutes=1), "open")["day"]["day_net"]
    assert net["state"] == "MARKET_CLOSED", net
    assert net["label"].startswith("Closed · 5 Oct") and net["price_basis"] == "Mon 5 Oct close"


def test_t2854_price_session_is_today_from_the_open_and_the_previous_session_before_it():
    from trades.personal_trades import PersonalConfig
    from trades.personal_config import price_session
    cfg = PersonalConfig()
    assert price_session(NOW.replace(day=6, hour=8, minute=0), "2026-10-06", cfg) == "2026-10-05"
    assert price_session(NOW.replace(day=6, hour=9, minute=14), "2026-10-06", cfg) == "2026-10-05"
    assert price_session(NOW.replace(day=6, hour=9, minute=15), "2026-10-06", cfg) == "2026-10-06"
    assert price_session(NOW.replace(day=5, hour=16, minute=0), "2026-10-05", cfg) == "2026-10-05"


def test_t2791_a_stream_tick_says_traded_with_its_own_time():
    from datetime import datetime
    at = datetime.fromisoformat("2026-11-04T15:29:58+05:30")
    assert live_ticks.price_time_words("2026-11-04", at, live_ticks.WS_LAST_SOURCE) == "traded 15:29"
    assert live_ticks.price_time_words("2026-11-04", at, live_ticks.REST_SOURCE) == "read 15:29"
    assert live_ticks.session_close_words("2026-11-04") == "Wed 4 Nov close"
