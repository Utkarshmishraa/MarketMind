"""T-2764: each held leg's expected change at the GIFT NIFTY implied open (one estimate read from market-data, never
recomputed): option legs from delta + gamma, futures and equity from the gap at beta 1, the band from the estimate's
range, RESEARCH labels, and no line when the estimate is not OK. Fixed clock, fake transport, no network."""
from __future__ import annotations

from datetime import datetime

import httpx

from shared.contracts import option_facts
from shared.contracts.session_date import IST
from trades import at_open

NOW = datetime(2026, 11, 4, 20, 0, tzinfo=IST)
EST = {"status": "OK", "label": "RESEARCH", "implied_gap_pct": 0.6, "range_pct": [0.3, 0.9],
       "line": "GIFT NIFTY implies open ~+0.6% · RESEARCH", "target_session": "2026-11-05",
       "summary": {"sessions": 12, "mean_abs_error_pct": 0.3, "label": "RESEARCH"}}


def option(**kw):
    return {"id": "o1", "status": "OPEN", "kind": "OPTION", "side": "BUY", "quantity": 75, "ltp": 120.0,
            "underlying_ltp": 25000.0, "strike": 25000.0, "option_type": "CE", "expiry": "2026-11-10", "underlying": "NIFTY", **kw}


def test_option_leg_uses_delta_and_gamma_at_the_last_close():
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    years = option_facts.years_between(NOW, datetime(2026, 11, 10).date(), index=True)
    delta = option_facts.bs_delta(25000, 25000, years, 0.12, rate, "CE")
    gamma = option_facts.bs_gamma(25000, 25000, years, 0.12, rate)
    move = 25000 * 0.006
    rupees, why = at_open.leg_change(option(), 0.6, NOW, rate, 0.12)
    assert why is None and rupees == round(75 * (delta * move + 0.5 * gamma * move * move), 2) and rupees > 0
    sold, _ = at_open.leg_change(option(side="SELL"), 0.6, NOW, rate, 0.12)
    assert sold == -rupees                                   # a sold leg loses what a bought one gains
    put, _ = at_open.leg_change(option(option_type="PE"), 0.6, NOW, rate, 0.12)
    assert put < 0                                           # a bought put loses on a gap up


def test_a_leg_without_inputs_says_why():
    rate = 0.06
    assert at_open.leg_change(option(), 0.6, NOW, rate, None)[1].startswith("no implied volatility")
    assert "underlying" in at_open.leg_change(option(underlying_ltp=None), 0.6, NOW, rate, 0.12)[1]
    assert at_open.leg_change(option(quantity=0), 0.6, NOW, rate, 0.12) == (None, "no open quantity")


def test_future_and_equity_move_with_the_gap_at_beta_one():
    fut = {"id": "f", "status": "OPEN", "kind": "FUTURE", "side": "SELL", "quantity": -75, "ltp": 25100.0}
    eq = {"id": "e", "status": "OPEN", "kind": "EQUITY", "side": "BUY", "quantity": 10, "ltp": 2500.0}
    assert at_open.leg_change(fut, 0.6, NOW, 0.06) == (round(-75 * 25100 * 0.006, 2), None)
    assert at_open.leg_change(eq, 0.6, NOW, 0.06) == (150.0, None)


def test_attach_totals_with_the_band_and_labels():
    items = [option(), {"id": "e", "status": "OPEN", "kind": "EQUITY", "side": "BUY", "quantity": 10, "ltp": 2500.0},
             {"id": "c", "status": "CLOSED", "kind": "EQUITY", "quantity": 10, "ltp": 2500.0},
             option(id="o2", strike=None)]
    block = at_open.attach(items, EST, NOW, {"o1": 0.12})
    assert block["label"] == "RESEARCH" and block["legs_valued"] == 2 and block["legs_not_valued"] == 1
    assert items[1]["at_open"] == {"rupees": 150.0, "range_rupees": [75.0, 225.0], "basis": at_open.BASIS["EQUITY"],
                                   "label": "RESEARCH", "gap_pct": 0.6,
                                   "assumption": at_open.BETA_ASSUMPTION}
    assert "at_open" not in items[2] and "unavailable" in items[3]["at_open"]
    lo, hi = block["range_rupees"]
    assert lo < block["rupees"] < hi
    assert block["rupees"] == round(items[0]["at_open"]["rupees"] + 150.0, 2)


def test_no_line_when_the_estimate_is_not_ok():
    items = [option()]
    block = at_open.attach(items, {"status": "NO_BASIS", "reason": "no GIFT price at the close", "label": "RESEARCH"},
                           NOW, {"o1": 0.12})
    assert block["rupees"] is None and block["reason"] == "no GIFT price at the close" and "at_open" not in items[0]


def test_reader_reads_market_data_once_per_minute():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=EST)
    clock = [0.0]
    reader = at_open.EstimateReader("http://market-data:8004", httpx.MockTransport(handler), clock=lambda: clock[0],
                                    spawn=lambda fn: fn())
    assert reader.get()["status"] == "OK"
    clock[0] = 30.0
    assert reader.get()["status"] == "OK" and calls == ["/api/market/gift-nifty"]
    clock[0] = 61.0
    reader.get()
    assert len(calls) == 2
    down = at_open.EstimateReader("http://market-data:8004",
                                  httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))))
    assert down.get()["status"] == "UNAVAILABLE"


# ── owner 5 Nov 2026 (live 01:55: legs_valued 0 / legs_not_valued 4 off-market) ─────────────────────────────────────
OFF = datetime(2026, 11, 5, 1, 55, tzinfo=IST)
APPROX = {**EST, "label": "RESEARCH", "implied_gap_pct": 1.7, "range_pct": [0.7, 2.7],
          "basis_source": "GIFT_QUOTE_NEAR_NSE_CLOSE (a recorded GIFT quote within basis.max_minutes_from_close of the close)",
          "line": "GIFT NIFTY implies open ~+1.7% (range +0.7..+2.7%, not scored yet) · RESEARCH"}


def held(**kw):
    """An owner's leg as the positions read shows it off-market: no collector LTP, no entry IV."""
    return {"id": "n1", "status": "OPEN", "kind": "OPTION", "side": "BUY", "quantity": 65, "ltp": 519.6,
            "underlying": "NIFTY", "underlying_ltp": None,
            "underlying_reason": "data collector underlying LTP is missing or not positive",
            "strike": 23450.0, "option_type": "CE", "expiry": "2026-11-24", **kw}


def market_data(indices=None, quotes=None, pending=()):
    calls = []

    def handler(request):
        calls.append((request.url.path, request.url.params.get_list("symbols")))
        if request.url.path == at_open.INDICES_PATH:
            return httpx.Response(200, json={"indices": indices or []})
        return httpx.Response(200, json={"quotes": quotes or {}, "pending": list(pending), "missing": []})
    return httpx.MockTransport(handler), calls


def test_iv_solver_lives_in_option_facts_and_round_trips():
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    years = option_facts.years_between(OFF, datetime(2026, 11, 24).date(), index=True)
    price = option_facts.bs_price(23700, 23450, years, 0.14, rate, "CE")
    assert abs(option_facts.implied_vol(price, 23700, 23450, years, rate, "CE") - 0.14) < 1e-6
    assert option_facts.implied_vol(1.0, 23700, 23450, years, rate, "CE") is None   # below intrinsic: no IV


def test_off_market_leg_is_valued_from_the_last_close_and_the_iv_of_its_own_price():
    """Old code: 'underlying price, strike or expiry unknown' (then 'no implied volatility') for every held leg."""
    item = held()
    spots = {"NIFTY": {"price": 23700.0, "source": "NIFTY last-session close 2026-11-04 (market-data)"}}
    block = at_open.attach([item], APPROX, OFF, {"n1": None}, spots)
    out = item["at_open"]
    assert block["legs_valued"] == 1 and block["legs_not_valued"] == 0 and out["rupees"] > 0
    assert out["inputs"]["spot"] == 23700.0 and "last-session close" in out["inputs"]["spot_source"]
    assert out["inputs"]["iv_source"] == at_open.IV_FROM_PRICE and 0.01 < out["inputs"]["iv"] < 3.0
    assert "assumption" not in out and block["legs_assumed_beta"] == 0       # NIFTY moves by its own gap
    lo, hi = out["range_rupees"]
    assert lo < out["rupees"] < hi and out["label"] == "RESEARCH"
    assert block["line"] == APPROX["line"]


def test_entry_iv_wins_over_the_solved_one_and_a_live_spot_over_the_close():
    item = held(underlying_ltp=23800.0)
    at_open.attach([item], APPROX, OFF, {"n1": 0.12}, {"NIFTY": {"price": 23700.0, "source": "close"}})
    assert item["at_open"]["inputs"] == {"spot": 23800.0, "spot_source": "live underlying quote (data collector)",
                                         "spot_kind": "live", "iv": 0.12, "iv_source": at_open.IV_ENTRY,
                                         "price_basis": at_open.PRICE_BASIS}   # T-3785: the basis is said


def test_stock_and_bank_index_legs_use_their_measured_beta():
    """T-2813: a stock or index the gap-beta file holds moves by its own beta (no beta-1 assumption)."""
    mm = held(id="m1", underlying="M&M", strike=3000.0, quantity=400, ltp=95.0)
    bank = held(id="b1", underlying="BANKNIFTY", strike=55700.0, quantity=30, ltp=900.0)
    spots = {"M&M": {"price": 3050.0, "source": "M&M last traded price (market-data quote)"},
             "BANKNIFTY": {"price": 55500.0, "source": "BANKNIFTY last-session close 2026-11-04 (market-data)"}}
    block = at_open.attach([mm, bank], APPROX, OFF, {}, spots)
    assert block["legs_valued"] == 2 and block["legs_assumed_beta"] == 0
    assert "assumption" not in mm["at_open"] and "assumption" not in bank["at_open"]


def test_no_spot_keeps_the_reason_from_market_data():
    item = held()
    block = at_open.attach([item], APPROX, OFF, {}, {"NIFTY": {"reason": "previous session is being loaded"}})
    assert block["legs_not_valued"] == 1
    assert item["at_open"]["unavailable"] == ("underlying price, strike or expiry unknown: previous session is being "
                                              "loaded")


def test_spot_reader_reads_index_closes_and_stock_prices_from_market_data_once_a_minute():
    transport, calls = market_data(nifty_rows(), {"NSE:M&M": {"last_price": 3050.0}})
    clock = [0.0]
    reader = at_open.SpotReader("http://market-data:8004", transport, clock=lambda: clock[0])
    got = reader.get({"NIFTY", "BANKNIFTY", "M&M"})
    clock[0] = 30.0
    assert got["NIFTY"]["price"] == 23700.0 and "2026-11-04" in got["NIFTY"]["source"]
    assert got["BANKNIFTY"]["price"] == 55500.0 and got["M&M"]["price"] == 3050.0
    assert sorted(path for path, _ in calls) == [at_open.INDICES_PATH, at_open.QUOTES_PATH]
    assert [symbols for path, symbols in calls if path == at_open.QUOTES_PATH] == [["NSE:M&M"]]
    reader.get({"NIFTY", "M&M"})
    assert len(calls) == 2                                   # kept for CACHE_SECONDS


def test_owner_5_nov_the_spot_says_what_kind_of_price_it_is_and_the_close_its_date():
    """Owner 5 Nov 03:08: the leg tooltip says "from its 4 Nov close (23,700.00)". Old: only the source sentence, so the
    page would have had to parse "last-session close 2026-11-04 (market-data)" for the date."""
    transport, _ = market_data(nifty_rows(), {"NSE:M&M": {"last_price": 3050.0}})
    got = at_open.SpotReader("http://market-data:8004", transport, clock=lambda: 0.0).get({"NIFTY", "M&M"})
    assert (got["NIFTY"]["kind"], got["NIFTY"]["date"]) == ("close", "2026-11-04")
    assert got["M&M"]["kind"] == "last_trade" and "date" not in got["M&M"]
    item = held()
    at_open.attach([item], APPROX, OFF, {"n1": 0.14}, {"NIFTY": got["NIFTY"]})
    assert item["at_open"]["inputs"]["spot_kind"] == "close" and item["at_open"]["inputs"]["spot_date"] == "2026-11-04"


def nifty_rows():
    return [{"symbol": "NIFTY", "last": 23700.0, "last_session": {"date": "2026-11-04", "close": 23700.0}},
            {"symbol": "BANKNIFTY", "last": 55500.0, "last_session": {"date": "2026-11-04", "close": 55500.0}}]


def test_spot_reader_does_not_keep_a_quote_market_data_is_still_fetching():
    transport, calls = market_data([], {}, pending=["NSE:M&M"])
    clock = [0.0]
    reader = at_open.SpotReader("http://market-data:8004", transport, clock=lambda: clock[0])
    assert "still fetching" in reader.get({"M&M"})["M&M"]["reason"]
    reader.get({"M&M"})
    assert len(calls) == 2


def test_needed_spots_names_only_open_options_without_a_live_underlying():
    items = [held(), held(id="x", underlying="M&M", underlying_ltp=3000.0), held(id="c", status="CLOSED"),
             {"id": "e", "status": "OPEN", "kind": "EQUITY", "quantity": 1, "ltp": 10.0}]
    assert at_open.needed_spots(items) == {"NIFTY"}


def test_entry_charges_are_estimated_when_fills_were_never_stored():
    """Owner 5 Nov 2026 (live: every card 'Risk not known', reason 'entry charges unknown ... (fills or costs.yaml
    unavailable)' on a carried NIFTY 23450 CE with average 519.60 x 65). Old code: entry None, so risk_at_stop None."""
    from option_charges import load_costs
    from shared.contracts import daily_budget
    from trades import fills_basis
    costs = __import__('option_charges').costs_on_base(load_costs(), None)
    old = fills_basis.open_leg_charges("OPTION", "NRML", "BUY", None, None, None, None, costs, exchange="NFO",
                                       tradingsymbol="NIFTY26NOV23450CE")
    assert old["entry"] is None                              # no estimate asked: unknown stays unknown
    paid = fills_basis.open_leg_charges("OPTION", "NRML", "BUY", None, None, None, None, costs, exchange="NFO",
                                        tradingsymbol="NIFTY26NOV23450CE", estimate_value=519.6 * 65)
    one = fills_basis.charges("OPTION", "NRML", 519.6 * 65, 0.0, [519.6 * 65], costs, exchange="NFO",
                              tradingsymbol="NIFTY26NOV23450CE")["total"]
    assert paid["entry"] == one and paid["entry"] > 0 and paid["entry_basis"] == "ESTIMATE"
    assert paid["reason"].startswith("estimate:")
    at = daily_budget.leg_at_stop({"name": "NIFTY NOV 23450 CE", "kind": "OPTION", "side": "BUY", "exchange": "NFO",
                                   "tradingsymbol": "NIFTY26NOV23450CE", "current_stop": 594.3, "avg_entry": 519.6,
                                   "open_quantity": 65, "entry_charges": paid["entry"]}, costs)
    assert at["pnl_at_stop"] is not None and at["reason"] is None


# ── T-2774 (live 5 Nov: positions read p95 301-379 ms against 300 ms, p50 ~30 ms) ──────────────────────────────────────
def test_t2774_an_expired_estimate_is_served_at_once_while_one_background_read_replaces_it():
    """Old: the read after CACHE_SECONDS called market-data while the positions build waited (once a minute)."""
    calls, started = [], []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={**EST, "implied_gap_pct": 1.0 + len(calls)})
    clock = [0.0]
    reader = at_open.EstimateReader("http://market-data:8004", httpx.MockTransport(handler), clock=lambda: clock[0],
                                    spawn=started.append)
    first = reader.get()
    assert len(calls) == 1 and first["read_at"]
    clock[0] = 61.0
    assert reader.get() is first and reader.get() is first   # no wait on market-data: the kept answer, labelled
    assert len(calls) == 1 and len(started) == 1             # ONE background read, not one per reader
    started[0]()
    assert len(calls) == 2 and reader.get()["implied_gap_pct"] == 3.0
    block = at_open.attach([], reader.get(), NOW)
    assert block["read_at"] == reader.get()["read_at"]


def test_t2774_held_spots_are_served_at_once_and_only_a_new_name_waits():
    transport, calls = market_data(nifty_rows(), {"NSE:M&M": {"last_price": 3050.0}})
    started, clock = [], [0.0]
    reader = at_open.SpotReader("http://market-data:8004", transport, clock=lambda: clock[0], spawn=started.append)
    reader.get({"NIFTY"})
    assert len(calls) == 1
    clock[0] = 90.0
    got = reader.get({"NIFTY", "M&M"})
    assert got["NIFTY"]["price"] == 23700.0 and got["M&M"]["price"] == 3050.0
    assert [path for path, _ in calls] == [at_open.INDICES_PATH, at_open.QUOTES_PATH]   # only M&M was read now
    assert len(started) == 1
    reader.get({"NIFTY"})
    assert len(started) == 1                                 # the refresh already running is not started twice
    started[0]()
    assert [path for path, _ in calls][-1] == at_open.INDICES_PATH
    reader.get({"NIFTY"})
    assert len(started) == 1                                 # fresh again: nothing to refresh
