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
            "underlying_ltp": 25000.0, "strike": 25000.0, "option_type": "CE", "expiry": "2026-11-10", **kw}


def test_option_leg_uses_delta_and_gamma_at_the_last_close():
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    years = option_facts.years_between(NOW, datetime(2026, 11, 10).date())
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
                                   "label": "RESEARCH", "gap_pct": 0.6}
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
    clock = iter([0.0, 30.0, 61.0, 61.0])
    reader = at_open.EstimateReader("http://market-data:8004", httpx.MockTransport(handler), clock=lambda: next(clock))
    assert reader.get()["status"] == "OK" and reader.get()["status"] == "OK" and calls == ["/api/market/gift-nifty"]
    reader.get()
    assert len(calls) == 2
    down = at_open.EstimateReader("http://market-data:8004",
                                  httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x"))))
    assert down.get()["status"] == "UNAVAILABLE"


def test_the_at_open_line_appears_with_the_approximate_basis():
    """Owner 5 Nov 2026: no basis recorded at the previous close: market-data's approximate estimate (labelled) still
    gives the Trades expected-open line, with its widened band and the label on the block and every leg."""
    approx = "KITE_PREVIOUS_CLOSE (approximate: not taken at the NSE close)"
    est = {**EST, "label": "RESEARCH · APPROXIMATE", "basis_source": approx, "range_pct": [0.6, 2.6],
           "implied_gap_pct": 1.6, "line": "GIFT NIFTY implies open ~+1.6% (approximate basis) · RESEARCH · APPROXIMATE"}
    eq = {"id": "e", "status": "OPEN", "kind": "EQUITY", "side": "BUY", "quantity": 10, "ltp": 2500.0}
    block = at_open.attach([eq], est, NOW)
    assert block["status"] == "OK" and block["rupees"] == 400.0 and block["range_rupees"] == [150.0, 650.0]
    assert (block["label"], block["basis_source"], eq["at_open"]["label"]) == ("RESEARCH · APPROXIMATE", approx,
                                                                              "RESEARCH · APPROXIMATE")
