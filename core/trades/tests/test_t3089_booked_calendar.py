"""T-3089 (owner 6 Nov): the Trades calendar shows the P&L BOOKED each day after charges: every sell on its own day,
part-sales included; open legs apart on today only; a day with an unknown price shows the known part.

Fixtures only, fixed dates; option charges by the one formula (config/costs.yaml, hand check in
test_personal_net_and_analytics.py). The old calendar summed fully closed trades on their exit day, so every test of a
part-sale day, a carried leg over two days or an unknown price fails on it.

Owner 9 Nov 2026 ("refactor, not change"): the calendar was deleted with GET /api/trades/analytics in the Trades rebuild
and is back (trades/analytics_review.py, trades/booked_days.py, trades/analytics_router.py); these are its old tests,
moved back with it.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import httpx

from trades import analytics, analytics_review, analytics_router, booked_days, fills_basis as fb
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import run
from option_charges import load_costs

COSTS = load_costs()
KEY = ("NFO", "NIFTY26NOV24800CE", "NRML")
JOINED = "|".join(KEY)
KINDS = {JOINED: "OPTION"}
START, END = date(2026, 11, 1), date(2026, 11, 30)


def _fill(tid, oid, side, qty, price, day, hour=10, symbol=KEY[1]):
    at = datetime(2026, 11, day, hour, 0, tzinfo=IST).astimezone(timezone.utc).isoformat()
    return {"trade_id": tid, "order_id": oid, "exchange": KEY[0], "symbol": symbol, "product": KEY[2], "side": side,
            "quantity": qty, "price": price, "at": at}


def _session(at):
    return datetime.fromisoformat(at).astimezone(IST).date().isoformat()


def _booked(fills, **kw):
    return booked_days.booked_by_day(fills, _session, {**KINDS, **kw.pop("kinds", {})}, COSTS, **kw)


def _closed(symbol, day, gross, net, product=KEY[2]):
    return {"id": f"{symbol}-{day}", "tradingsymbol": symbol, "product": product, "gross_pnl": gross, "net_pnl": net,
            "exit_at": datetime(2026, 11, day, 15, 0, tzinfo=IST).isoformat(),
            "entry_at": datetime(2026, 11, day, 9, 30, tzinfo=IST).isoformat()}


def _calendar(rows, booked, open_day=None):
    return analytics_review.booked_calendar(analytics.normalise(rows), booked, START, END, open_day)


def _cell(calendar, day):
    return next(c for c in calendar["days"] if c["date"] == f"2026-11-{day:02d}")


def test_a_part_sale_is_booked_on_its_day_with_the_leg_still_open():
    """Old: no closed trade, no cell at all, though Rs 1,300 was booked."""
    fills = [_fill("t1", "A", "BUY", 130, 100.0, 6), _fill("t2", "B", "SELL", 65, 120.0, 6, 11)]
    booked = _booked(fills)
    leg = fb.build_legs(fills)[JOINED][0]
    calendar = _calendar([], booked)
    cell = _cell(calendar, 6)
    assert cell["gross"] == 1300.0 == leg["realised"] and cell["n_part_sales"] == 1 and cell["n_sells"] == 1
    # the charges are those of that day's two orders (the one formula), the net is gross minus them
    orders, buy, sell = fb._order_split(leg["fill_list"])
    assert cell["charges"] == fb.charges("OPTION", "NRML", buy, sell, list(orders.values()), COSTS, exchange=KEY[0],
                                         tradingsymbol=KEY[1])["total"]
    assert cell["net_pnl"] == round(1300.0 - cell["charges"], 2)


def test_a_carried_leg_sold_over_two_days_books_each_sell_on_its_own_day():
    """Bought on the 3rd, sold on the 5th and the 6th: the old calendar put it all on the last exit."""
    fills = [_fill("t1", "A", "BUY", 65, 100.0, 3), _fill("t2", "A", "BUY", 65, 110.0, 3, 11),
             _fill("t3", "B", "SELL", 65, 150.0, 5), _fill("t4", "C", "SELL", 65, 130.0, 6)]
    booked = _booked(fills)
    calendar = _calendar([_closed(KEY[1], 6, 4550.0, 4000.0)], booked)
    assert 3 not in [int(c["date"][-2:]) for c in calendar["days"] if c["gross"]]
    assert _cell(calendar, 5)["gross"] == 3250.0 and _cell(calendar, 5)["n_part_sales"] == 1   # (150-100) x 65
    assert _cell(calendar, 6)["gross"] == 1300.0 and _cell(calendar, 6)["n_part_sales"] == 0   # (130-110) x 65
    # the two days add up to the leg's whole result, and the closed-trade value is not added on top
    assert _cell(calendar, 5)["gross"] + _cell(calendar, 6)["gross"] == fb.build_legs(fills)[JOINED][0]["realised"]
    assert _cell(calendar, 6)["n_older"] == 0
    # the buy day carries its own orders' charges, its sells' charges are on the days they were sold
    assert _cell(calendar, 3)["charges"] > 0 and _cell(calendar, 3)["net_pnl"] == -_cell(calendar, 3)["charges"]


def test_a_fully_closed_intraday_trade_is_the_closed_trade_figure():
    fills = [_fill("t1", "A", "BUY", 65, 100.0, 4), _fill("t2", "B", "SELL", 65, 90.0, 4, 11)]
    leg = fb.build_legs(fills)[JOINED][0]
    contract = fb.leg_charges({**leg, "kind": "OPTION", "product": "NRML", "exchange": KEY[0],
                               "tradingsymbol": KEY[1]}, COSTS)
    cell = _cell(_calendar([_closed(KEY[1], 4, -650.0, round(-650.0 - contract["total"], 2))], _booked(fills)), 4)
    assert cell["gross"] == -650.0 and cell["charges"] == contract["total"]
    assert cell["n_part_sales"] == 0 and cell["n_older"] == 0 and cell["source"] == analytics_review.BOOKED_FROM_FILLS


def test_a_day_with_an_unknown_price_shows_the_known_part_and_counts_the_unpriced():
    """Old: the whole cell blank (live 4 Nov, n_unknown 1). A carried quantity with no known price is unpriced; the
    other contract's sell of that day still counts."""
    other = "IEX26NOV110PE"
    fills = [_fill("t1", "A", "SELL", 65, 150.0, 4),
             _fill("t2", "B", "BUY", 100, 2.0, 4, symbol=other), _fill("t3", "C", "SELL", 100, 3.0, 4, 11, symbol=other)]
    booked = _booked(fills, kinds={f"NFO|{other}|NRML": "OPTION"}, evidence={JOINED: [("2026-11-04", 65, None)]})
    cell = _cell(_calendar([], booked), 4)
    assert cell["gross"] == 100.0 and cell["n_unpriced"] == 1 and cell["n_sells"] == 2


def test_an_unusable_stored_fill_and_a_closed_trade_without_a_value_are_unpriced_never_zero():
    calendar = _calendar([_closed("OLD", 2, None, None)], _booked([], unusable={"2026-11-02": 1}))
    assert _cell(calendar, 2)["n_unpriced"] == 2 and _cell(calendar, 2)["net_pnl"] == 0.0


def test_days_before_fills_were_recorded_keep_the_old_closed_trade_value_labelled():
    calendar = _calendar([_closed("OLD", 2, 500.0, 450.0)], _booked([]))
    cell = _cell(calendar, 2)
    assert (cell["gross"], cell["charges"], cell["net_pnl"], cell["n_older"]) == (500.0, 50.0, 450.0, 1)
    assert cell["source"] == analytics_review.BOOKED_FROM_CLOSED_TRADES and calendar["state"] == "OK"


def test_fills_that_cannot_be_read_say_so_and_use_the_closed_trades():
    calendar = _calendar([_closed("OLD", 2, 500.0, 450.0)], None)
    assert calendar["state"] == "NO_FILLS" and "could not be read" in calendar["reason"]
    assert _cell(calendar, 2)["net_pnl"] == 450.0


def test_a_carry_the_fills_cannot_prove_starts_from_the_recorded_quantity_and_price():
    """The entry is before the store began: only the record says what was carried. Fills that do prove it win."""
    fills = [_fill("t1", "A", "SELL", 65, 150.0, 5)]
    booked = _booked(fills, evidence={JOINED: [("2026-11-05", 65, 100.0)]})
    assert _cell(_calendar([], booked), 5)["gross"] == 3250.0
    proven = [_fill("t0", "Z", "BUY", 65, 90.0, 4)] + fills
    booked = _booked(proven, evidence={JOINED: [("2026-11-05", 65, 100.0)]})
    assert _cell(_calendar([], booked), 5)["gross"] == 3900.0   # its own buy at 90, not the recorded 100


def test_todays_open_leg_figure_is_separate_and_on_today_only():
    fills = [_fill("t1", "A", "BUY", 130, 100.0, 6), _fill("t2", "B", "SELL", 65, 120.0, 6, 11)]
    day = {"date": "2026-11-06", "open_legs": 1, "unrealised_since_entry": 975.0}
    calendar = _calendar([], _booked(fills), day)
    assert calendar["open_today"] == {"date": "2026-11-06", "gross": 975.0, "open_legs": 1,
                                      "label": analytics_review.OPEN_TODAY_LABEL}
    assert _cell(calendar, 6)["gross"] == 1300.0    # never mixed into the booked figure
    assert _calendar([], _booked(fills), {"date": "2026-11-06", "open_legs": 0})["open_today"] is None


def test_the_month_total_is_the_sum_of_its_cells():
    fills = [_fill("t1", "A", "BUY", 65, 100.0, 3), _fill("t2", "B", "SELL", 65, 120.0, 3, 11),
             _fill("t3", "C", "BUY", 65, 100.0, 4), _fill("t4", "D", "SELL", 65, 90.0, 4, 11)]
    calendar = _calendar([_closed("OLD", 2, 500.0, 450.0)], _booked(fills))
    month = calendar["months"][0]
    assert month["month"] == "2026-11" and month["days"] == 3
    assert month["net_pnl"] == round(sum(c["net_pnl"] for c in calendar["days"]), 2)
    assert month["gross"] == round(sum(c["gross"] for c in calendar["days"]), 2)
    assert month["charges"] == round(sum(c["charges"] for c in calendar["days"]), 2)


def test_the_day_reads_realised_equals_the_calendars_gross_for_the_same_fills():
    """The one realised calculation: day_summary over the legs and the calendar's gross, for a day with a closed
    leg, a part-sold leg and a re-entry (a short leg too: the figure is directional)."""
    short = "RELIANCE26NOV1200CE"
    fills = [_fill("t1", "A", "BUY", 65, 100.0, 6), _fill("t2", "A", "BUY", 65, 104.0, 6, 11),
             _fill("t3", "B", "SELL", 65, 130.0, 6, 12), _fill("t4", "C", "SELL", 65, 90.0, 6, 13),
             _fill("t5", "D", "BUY", 65, 95.0, 6, 13), _fill("t6", "E", "SELL", 30, 99.0, 6, 14),
             _fill("t7", "F", "SELL", 50, 40.0, 6, 10, symbol=short), _fill("t8", "G", "BUY", 50, 35.0, 6, 14, symbol=short)]
    items = [{**leg, "unrealised": 0.0} for legs in fb.build_legs(fills).values() for leg in legs]
    realised = fb.day_summary(items, "2026-11-06")["realised"]
    booked = _booked(fills, kinds={f"NFO|{short}|NRML": "OPTION"})
    # long: (130-100) x 65 + (90-104) x 65 + (99-95) x 30 = 1950 - 910 + 120 ; short: (40-35) x 50 = 250
    assert booked["2026-11-06"]["gross"] == realised == 1410.0


def _tracker(tmp_path, journal):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(journal))


def test_the_tracker_reads_every_stored_session_from_the_store_once_and_todays_at_each_read(tmp_path):
    store = {"2026-11-05": [_fill("t1", "A", "BUY", 65, 100.0, 5), {"trade_id": "broken"}],
             "2026-11-06": [_fill("t2", "B", "SELL", 65, 150.0, 6)]}
    asked = []

    def journal(request):
        session = request.url.params.get("session_date")
        asked.append(session)
        return httpx.Response(200, json={"status": "AVAILABLE", "items": store.get(session, []),
                                         "available_sessions": ["2026-11-06", "2026-11-05"]})
    tracker = _tracker(tmp_path, journal)
    now = datetime(2026, 11, 6, 13, 0, tzinfo=IST)
    stored = run(booked_days.booked_fills(tracker, now))
    assert [f["trade_id"] for f in stored["fills"]] == ["t1", "t2"]
    assert asked == ["2026-11-06", "2026-11-05"] and stored["unusable"] == {"2026-11-05": 1, "2026-11-06": 0}
    run(booked_days.booked_fills(tracker, now))
    assert asked[2:] == ["2026-11-06"]    # an earlier session does not change: read once a read day
    days = booked_days.booked_days(tracker, stored)
    assert days["2026-11-06"]["gross"] == 3250.0 and days["2026-11-05"]["n_unpriced"] == 1
    # no record names the contract's kind here: the charges say unknown, never 0 as if paid
    assert days["2026-11-06"]["n_charges_unknown"] == 1


def test_a_store_not_captured_yet_is_not_read_as_no_fills(tmp_path):
    tracker = _tracker(tmp_path, lambda request: httpx.Response(200, json={"status": "NOT_CAPTURED_YET", "items": []}))
    assert run(booked_days.booked_fills(tracker, datetime(2026, 11, 6, 13, 0, tzinfo=IST))) is None


def test_the_old_per_exit_figures_are_left_as_they_were():
    """The equity curve and the overview stay per closed trade (listed for the lead), and the old `calendar` still feeds
    the Daily figures table next to them."""
    rows = [_closed("A", 2, 100.0, 90.0), _closed("B", 3, 200.0, 180.0)]
    report = analytics_review.report(rows, START, END, "month", now=datetime(2026, 11, 6, tzinfo=timezone.utc),
                              booked={"2026-11-03": {"gross": 999.0, "charges": 9.0, "n_sells": 1, "n_part_sales": 0,
                                                     "n_unpriced": 0, "n_charges_unknown": 0, "sold": {"B|NRML"}}})
    assert [c["net_pnl"] for c in report["calendar"]] == [90.0, 180.0]
    assert report["overview"]["net_pnl"]["value"] == 270.0 and report["equity"][-1]["equity"] == 270.0
    assert [c["net_pnl"] for c in report["booked_calendar"]["days"]] == [90.0, 990.0]


def test_a_carried_lots_earlier_order_is_not_a_charge_of_today():
    today = [{"order_id": "b", "side": "SELL", "qty": 65, "price": 150.0, "time": "2026-11-06T10:00:00+05:30"}]
    earlier = {"order_id": "a", "side": "BUY", "qty": 65, "price": 100.0, "time": "2026-11-05T10:00:00+05:30",
               "carried": True}
    pos = {"kind": "OPTION", "product": "NRML", "exchange": "NFO", "tradingsymbol": "NIFTY26N1724500CE", "realised": 3250.0}
    with_carry = fb.today_leg_charges({**pos, "fill_list": [earlier, *today]}, load_costs(), True)
    only_today = fb.today_leg_charges({**pos, "fill_list": today}, load_costs(), True)
    assert only_today["total"] and with_carry["total"] == only_today["total"] and with_carry["scope"] == fb.CHARGES_TODAY_ONLY
    only_carried = fb.today_leg_charges({**pos, "fill_list": [earlier]}, load_costs(), True)
    assert only_carried["scope"] == fb.CHARGES_INCL_CARRY


def test_a_failed_positions_read_loses_only_the_open_figure():
    class Broken:
        def positions(self, now, status):
            raise RuntimeError("positions down")
    assert analytics_router.open_figure(Broken(), datetime(2026, 11, 6, tzinfo=timezone.utc)) is None


def test_period_buttons_r_buckets_and_rule_adherence_are_served_with_the_report():
    """Owner 9 Nov 2026: Performance's today / week / month / all, the trade R buckets and the rule adherence (worked
    out in the browser before the rebuild, gone with it) are in the report. Old code: no such keys."""
    def leg(day, r, checks):
        return {**_closed(KEY[1], day, 100.0, 80.0), "id": f"L{day}", "r_net": r, "review": {"checks": checks}}
    kept = {"id": "stop", "label": "Stop recorded at entry", "status": "KEPT"}
    broken = {"id": "window", "label": "Entry inside 09:15–15:00", "status": "BROKEN"}
    rows = [leg(3, -1.4, [kept, broken]), leg(5, 0.5, [kept]), leg(6, None, [{**kept, "status": "UNAVAILABLE"}])]
    now = datetime(2026, 11, 6, 12, 0, tzinfo=IST)
    assert analytics_review.period_bounds("week", date(2026, 11, 6)) == (date(2026, 11, 2), date(2026, 11, 6))
    report = analytics_review.report(rows, START, END, "month", now=now)
    assert [r["n"] for r in report["r_buckets"]["rows"]] == [1, 0, 1, 0, 0] and report["r_buckets"]["unknown"] == 1
    by = {r["id"]: r for r in report["adherence"]}
    assert (by["stop"]["kept"], by["stop"]["n"], by["stop"]["unavailable"]) == (2, 2, 1)
    assert by["window"]["label"] == "Entry inside the entry window" and (by["window"]["kept"], by["window"]["n"]) == (0, 1)
    today = analytics_review.report(rows, date(2026, 11, 6), date(2026, 11, 6), "today", now=now)
    assert today["coverage"]["trades"] == 1 and today["r_buckets"]["unknown"] == 1


def test_what_to_fix_names_each_check_with_its_rule_and_flags_late_entries():
    """Owner 9 Nov 2026: "What to fix" (the behaviour checks with their rupee impact) is back. Twelve late entries that
    lose and twelve morning ones that win: the late-day check is measured, flagged and a priority; a check without its
    minimum sample says how much it has. Old code (the rebuild): no behaviour block at all."""
    rows = []
    for d in range(1, 13):
        late = {**_closed(KEY[1], d, -150.0, -200.0), "id": f"late-{d}", "lots": 1,
                "entry_at": datetime(2026, 11, d, 14, 55, tzinfo=IST).isoformat()}
        early = {**_closed(KEY[1], d, 350.0, 300.0), "id": f"early-{d}", "lots": 1,
                 "entry_at": datetime(2026, 11, d, 11, 0, tzinfo=IST).isoformat()}
        rows += [late, early]
    report = analytics_review.report(rows, START, END, "month", now=datetime(2026, 11, 13, tzinfo=timezone.utc))
    by = {f["id"]: f for f in report["behaviour"]}
    assert {"REVENGE", "DISPOSITION", "OVERTRADING", "LATE_DAY", "OVERSIZING", "STOP_DISCIPLINE"} <= set(by)
    late = by["LATE_DAY"]
    assert late["status"] == "OK" and late["n_flagged"] == 12 and late["impact_inr"] < 0 and late["rule"]
    assert "LATE_DAY" in [f["id"] for f in report["fixes"]]
    assert by["STOP_DISCIPLINE"]["status"] == "LOW_SAMPLE" and by["STOP_DISCIPLINE"]["need"]
