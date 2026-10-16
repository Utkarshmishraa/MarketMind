"""T-539: today's P&L of a leg carried overnight (Kite's day / M2M view) next to the since-entry figure.

Live 9 Oct 2026 (NIFTY26O1322200CE): one lot (65) bought 8 Oct at 167.55 was carried; today's fills were buy 585 /
sell 650. The Tracker counted the since-entry result (carry at 167.55) in TODAY's realised. Kite values the carried
quantity from the previous session's close for the day (m2m "computed based on the last close and the last traded
price", close_price "Closing price of the instrument from the last trading day", https://kite.trade/docs/connect/v3/
portfolio/ read 9 Oct 2026; docs/reviews/2026-10/t539-day-pnl-basis.md).

    pnl_today = today's sells - (carried qty x prev close + today's buys) + open qty x LTP

The old code had no pnl_today and its day `realised` was the since-entry figure, so these tests fail on it."""
from datetime import timedelta

from trade_tracker import fills_basis
from trade_tracker.tests.test_personal_trades import (NOW, _stored, fill, kite_row, run, scenario, setup,  # noqa: F401
                                                      sync)


def test_carried_leg_closed_today_pnl_today_marks_the_carry_from_the_previous_close(setup):
    """Carried long 350 (bought earlier at 100), previous close 98; today buy 350 @ 96, sell 700 @ 105.
    Since entry (FIFO, unchanged): 73,500 - (350 x 100 + 33,600) = 4,900.
    Today: 73,500 - (350 x 98 + 33,600) = 5,600, and the day total uses it."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 10, 11)]
    scenario(upstream, [kite_row(350, 100.0, 97.0, overnight=350, close=98.0)], [])
    run(sync(upstream, tracker, t[0], price_alerts=False))
    buys = [fill("BUY", 350, 96.0, t[1], "b1")]
    scenario(upstream, [kite_row(700, 98.0, 97.0, overnight=350, close=98.0)], buys)
    run(sync(upstream, tracker, t[1], price_alerts=False))
    flat = kite_row(0, 0.0, 105.0, overnight=350, realised=0.0, pnl=4900.0, close=98.0)
    scenario(upstream, [flat], buys + [fill("SELL", 700, 105.0, t[2], "s1")])
    run(sync(upstream, tracker, t[2], price_alerts=False))
    run(sync(upstream, tracker, t[3], price_alerts=False))

    sells, today_buys, carried, prev_close = 700 * 105.0, 350 * 96.0, 350, 98.0
    expected_today = round(sells - (carried * prev_close + today_buys), 2)
    assert expected_today == 5600.0

    body = tracker.positions(t[3], "all")
    # the day total uses today's figure (old code: 4,900, the since-entry result)
    assert body["day"]["realised"] == expected_today and body["day"]["total"] == expected_today
    [leg] = body["items"]
    assert leg["status"] == "CLOSED" and leg["carried"] is True
    # the leg's own entry average over carry + today's buy: (350 x 100 + 350 x 96) / 700 = 98
    # since entry: unchanged FIFO basis, existing field names keep their meaning
    assert leg["realised"] == leg["pnl"] == leg["leg_pnl"] == leg["pnl_since_entry"] == 4900.0
    assert leg["entry_price"] == 98.0 and leg["pnl_since_entry_basis"] == fills_basis.PNL_SINCE_ENTRY_BASIS
    # today: the carried quantity from the previous close
    assert leg["pnl_today"] == expected_today and leg["pnl_today_basis"] == fills_basis.PNL_TODAY_CARRY_BASIS
    assert leg["pnl_today_reason"] is None
    assert leg["carry"]["prev_close"] == 98.0 and leg["carry"]["carry_price"] == 100.0
    assert leg["carry"]["quantity"] == 350 and leg["carry"]["prev_close_source"] == "KITE_POSITIONS_CLOSE_PRICE"
    # the carried lot's buy is not a fill of today (Kite /trades is today only): not in the fill list, named in carry
    assert [(f["side"], f["qty"]) for f in leg["fills"]] == [("BUY", 350), ("SELL", 700)]

    day = body["day"]
    assert day["realised"] == expected_today and day["total"] == expected_today
    assert day["closed_gross"] == expected_today
    assert day["realised_since_entry"] == 4900.0 and day["total_since_entry"] == 4900.0
    assert day["pnl_day_reason"] is None

    closed = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert closed[0]["gross_pnl"] == 4900.0 and closed[0]["pnl_today"] == expected_today


def test_open_carried_leg_splits_today_into_realised_and_open_parts(setup):
    """Carried long 350 at 100, previous close 98; today buy 350 @ 96, sell 350 @ 105 (FIFO closes the carried lot),
    LTP 95. Since entry: realised (105 - 100) x 350 = 1,750, open (95 - 96) x 350 = -350.
    Today: realised (105 - 98) x 350 = 2,450, open -350; total 2,100 = 36,750 - (34,300 + 33,600) + 350 x 95."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 10)]
    fills = [fill("BUY", 350, 96.0, t[1], "b1"), fill("SELL", 350, 105.0, t[1] + timedelta(minutes=1), "s1")]
    scenario(upstream, [kite_row(350, 96.0, 95.0, overnight=350, close=98.0)], [])
    run(sync(upstream, tracker, t[0], price_alerts=False))
    # Kite's net average over carry + today's buy: (350 x 100 + 350 x 96) / 700 = 98
    scenario(upstream, [kite_row(350, 98.0, 95.0, overnight=350, close=98.0)], fills)
    run(sync(upstream, tracker, t[2], price_alerts=False))
    [leg] = tracker.positions(t[2], "all")["items"]
    assert leg["status"] == "OPEN" and leg["realised"] == 1750.0 and leg["unrealised"] == -350.0
    assert leg["pnl_since_entry"] == 1400.0
    assert leg["realised_today"] == 2450.0 and leg["unrealised_today"] == -350.0 and leg["pnl_today"] == 2100.0
    assert leg["pnl_today"] == round(350 * 105.0 - (350 * 98.0 + 350 * 96.0) + 350 * 95.0, 2)
    day = tracker.positions(t[2], "all")["day"]
    assert day["realised"] == 2450.0 and day["unrealised"] == -350.0 and day["total"] == 2100.0
    assert day["realised_since_entry"] == 1750.0 and day["total_since_entry"] == 1400.0


def test_unknown_previous_close_makes_today_null_with_a_reason_never_a_guess(setup):
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350)], [])          # no close_price from Kite
    run(sync(upstream, tracker, t[0], price_alerts=False))
    flat = kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0)
    scenario(upstream, [flat], [fill("SELL", 350, 90.0, t[1], "s")])
    run(sync(upstream, tracker, t[1], price_alerts=False))
    body = tracker.positions(t[2], "all")
    [leg] = body["items"]
    assert leg["pnl_since_entry"] == -3500.0                                      # since entry still known
    assert leg["pnl_today"] is None and "close_price missing" in leg["pnl_today_reason"]
    assert body["day"]["realised"] is None and body["day"]["total"] is None
    assert body["day"]["realised_since_entry"] == -3500.0 and "close_price" in body["day"]["pnl_day_reason"]


def test_leg_opened_today_has_today_equal_to_since_entry(setup):
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(0, 0.0, 55.0, pnl=1750.0, close=48.0)],
             [fill("BUY", 350, 50.0, t[0], "a"), fill("SELL", 350, 55.0, t[1], "b")])
    run(sync(upstream, tracker, t[1], price_alerts=False))
    [leg] = tracker.positions(t[2], "all")["items"]
    assert leg["pnl_today"] == leg["pnl_since_entry"] == 1750.0                   # the close never applies
    assert leg["pnl_today_basis"] == fills_basis.PNL_TODAY_OPENED_BASIS and leg["carry"] is None
    assert tracker.positions(t[2], "all")["day"]["realised"] == 1750.0


def test_today_figures_on_the_9_oct_shape():
    """NIFTY26O1322200CE, 9 Oct: 65 carried at 167.55 (8 Oct fill), today buys 585 for 146,045.25 and sells 650 for
    183,371.50; since entry 26,435.50. With an ILLUSTRATIVE previous close of 180 (the real 8 Oct close comes from Kite
    at run time): today = 183,371.50 - (65 x 180 + 146,045.25) = 25,626.25."""
    since = round(183371.5 - (65 * 167.55 + 146045.25), 2)
    assert since == 26435.5
    out = fills_basis.today_figures("BUY", "CLOSED", since, 0.0, True,
                                    {"quantity": 65, "carry_price": 167.55, "prev_close": 180.0, "closed_quantity": 65})
    assert out["pnl_today"] == round(183371.5 - (65 * 180.0 + 146045.25), 2) == 25626.25
    short = fills_basis.today_figures("SELL", "CLOSED", 1000.0, 0.0, True,
                                      {"quantity": 50, "carry_price": 20.0, "prev_close": 18.0, "closed_quantity": 50})
    assert short["pnl_today"] == 900.0          # short carried at 20, marked 18 today: today's gain is 100 smaller


# ── user decision 9 Oct ~15:05: the day figures are on TODAY's basis too (T-887: no daily budget or its alerts) ──
def _carried_then_sold(tracker, upstream, prev_close, sell_price, carry=100.0):
    """Carried long 350 bought earlier at `carry`; sold today at `sell_price`. An older Orchestrator still serving a
    1R of 1,000 x 2 must change nothing (T-887)."""
    upstream.budget = {"one_r": 1000.0, "daily_limit_r": 2, "equity": 100000.0}
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(350, carry, carry, overnight=350, close=prev_close)], [])
    run(sync(upstream, tracker, t[0]))
    since = round((sell_price - carry) * 350, 2)
    flat = kite_row(0, 0.0, sell_price, overnight=350, realised=0.0, pnl=since, close=prev_close)
    scenario(upstream, [flat], [fill("SELL", 350, sell_price, t[1], "s")])
    run(sync(upstream, tracker, t[1]))
    run(sync(upstream, tracker, t[2]))
    return t[2], since


def _used(upstream):
    return [e for e in upstream.inbox if e["event_type"] in ("DAILY_BUDGET_USED", "DAILY_BUDGET_LOW")]


def test_budget_realised_marks_the_carried_lot_from_the_previous_close_and_counts_only_todays_charges(setup):
    tracker, upstream, _ = setup
    at, since = _carried_then_sold(tracker, upstream, prev_close=105.0, sell_price=99.0)
    today_gross = round((99.0 - 105.0) * 350, 2)                       # -2,100 today; -350 since entry
    sell_only = fills_basis.charges("OPTION", "NRML", 0.0, 350 * 99.0, [350 * 99.0], tracker._costs())["total"]
    body = tracker.positions(at, "all")
    inputs = body["items"][0]["risk_inputs"]
    assert inputs["realised_gross"] == today_gross and inputs["realised_gross_since_entry"] == since == -350.0
    # the carried lot's buy order was charged in the earlier session: only today's sell order counts
    assert inputs["charges"] == sell_only and inputs["charges_scope"] == fills_basis.CHARGES_TODAY_ONLY
    budget = body["day"]["budget"]
    assert budget["realised_net"] == round(today_gross - sell_only, 2)
    assert budget["used"] == round(sell_only - today_gross, 2) and "remaining" not in budget   # T-887: facts only
    assert "previous session close" in budget["realised_basis"] and "today's orders only" in budget["charges_scope"]
    assert body["day"]["peak_realised_net"] is not None and body["day"]["realised_net_closed"] == budget["realised_net"]


def test_no_daily_budget_alert_on_todays_basis(setup):
    """Since entry the loss is only 350; today (from the previous close 105) it is 2,100 + charges, past the old
    budget of 2,000: the old code raised DAILY_BUDGET_USED. T-887: no personal daily budget, so no alert."""
    tracker, upstream, _ = setup
    _carried_then_sold(tracker, upstream, prev_close=105.0, sell_price=99.0)
    assert _used(upstream) == []


def test_daily_budget_used_does_not_fire_when_today_is_a_gain(setup):
    """Since entry a 2,450 loss (old code alerted); from the previous close 90 today is a 1,050 gain: no alert."""
    tracker, upstream, _ = setup
    at, since = _carried_then_sold(tracker, upstream, prev_close=90.0, sell_price=93.0)
    assert since == -2450.0 and _used(upstream) == []
    assert tracker.positions(at, "all")["day"]["budget"]["realised_net"] > 0


def test_unknown_previous_close_gives_no_budget_figure_and_no_alert(setup):
    tracker, upstream, _ = setup
    at, since = _carried_then_sold(tracker, upstream, prev_close=None, sell_price=90.0)
    assert since == -3500.0 and _used(upstream) == []                  # old code: since entry -3,500 alerted
    budget = tracker.positions(at, "all")["day"]["budget"]
    assert budget["realised_net"] is None and "remaining" not in budget
    assert "close_price missing" in budget["unavailable"]["used"]
    assert not [e for e in upstream.inbox if e["event_type"] == "DAILY_BUDGET_LOW"]
