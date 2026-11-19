"""T-3785 (live 19 Nov 2026: Trades still priced every leg 'off the spot at the interest rate, not this expiry's forward'):
an open option leg is priced off its expiry's parity forward, read from market-data (an index's chain parity value, else
the call and put prices at the held strike), and says which forward on the leg. Fixed clock, fake transport."""
from __future__ import annotations

from datetime import datetime

import httpx

from shared.contracts import option_facts
from shared.contracts.session_date import IST
from trades import at_open

OFF = datetime(2026, 11, 19, 20, 0, tzinfo=IST)
EST = {"status": "OK", "label": "RESEARCH", "implied_gap_pct": 1.0, "range_pct": [0.5, 1.5], "line": "gap"}
RATE = option_facts.load_config()["model"]["risk_free_rate"]
PARITY_WORDS = option_facts.FORWARD_WORDS[option_facts.FORWARD_PARITY]


def stock_leg(**kw):
    return {"id": "b1", "status": "OPEN", "kind": "OPTION", "side": "BUY", "quantity": 500, "ltp": 24.0,
            "underlying": "BAJAJFINSV", "underlying_ltp": 1000.0, "tradingsymbol": "BAJAJFINSV26NOV1000CE",
            "strike": 1000.0, "option_type": "CE", "expiry": "2026-11-24", **kw}


def transport(chain=None, quotes=None):
    calls = []

    def handler(request):
        calls.append((request.url.path, dict(request.url.params)))
        if request.url.path.startswith("/api/market/option-chain/"):
            return httpx.Response(200, json=chain) if chain else httpx.Response(400, json={"detail": "Unknown symbol"})
        return httpx.Response(200, json={"quotes": quotes or {}, "invalid": [], "missing": [], "pending": []})
    return httpx.MockTransport(handler), calls


def read(mock, wanted):
    """What the page sees on its second read: the first sight starts ONE background read (run at once here), never a wait."""
    reader = at_open.ForwardReader("http://market-data:8004", mock, clock=lambda: 0.0, spawn=lambda fn: fn())
    assert reader.get(wanted) == {}                                        # the first read answers nothing: no wait on market-data
    return reader.get(wanted)


def test_a_stock_leg_reads_the_call_and_put_at_its_strike_and_is_priced_off_the_parity_forward():
    """Old: every leg priced off the spot at the rate ('approximate'). The held strike's call 30 and put 22 put the
    expiry's forward near 1,008, not at the spot carried at the rate (~1,002)."""
    mock, calls = transport(quotes={"BAJAJFINSV26NOV1000CE": {"last_price": 30.0},
                                    "BAJAJFINSV26NOV1000PE": {"last_price": 22.0}})
    item = stock_leg()
    forwards = read(mock, at_open.needed_forwards([item]))
    assert calls == [("/api/market/option-quotes", {"ts": "BAJAJFINSV26NOV1000CE,BAJAJFINSV26NOV1000PE"})]
    old, new = stock_leg(), stock_leg()
    at_open.attach([old], EST, OFF, {"b1": 0.30}, {})
    at_open.attach([new], EST, OFF, {"b1": 0.30}, {}, forwards)
    inputs = new["at_open"]["inputs"]
    assert inputs["price_basis"] == PARITY_WORDS and inputs["forward_basis"] == "PARITY"
    assert 1005 < inputs["forward"] < 1012
    assert old["at_open"]["inputs"]["price_basis"] == at_open.PRICE_BASIS and "forward" not in old["at_open"]["inputs"]
    assert new["at_open"]["rupees"] != old["at_open"]["rupees"]          # the forward moves the delta and gamma


def test_an_index_leg_uses_the_chain_parity_value_of_its_own_expiry_and_a_chain_for_another_expiry_is_ignored():
    chain = {"symbol": "NIFTY", "expiry": "2026-11-24", "iv_spot": 25400.0, "timestamp": "2026-11-19T15:29:00+05:30"}
    mock, calls = transport(chain=chain)
    item = stock_leg(underlying="NIFTY", tradingsymbol="NIFTY26NOV25000CE", underlying_ltp=25500.0, strike=25000.0)
    got = read(mock, at_open.needed_forwards([item]))
    assert calls == [("/api/market/option-chain/NIFTY", {"expiry": "2026-11-24"})]
    assert got[("NIFTY", "2026-11-24")]["parity_spot"] == 25400.0
    other, _ = transport(chain={**chain, "expiry": "2026-12-01"})
    got = read(other, at_open.needed_forwards([item]))
    assert "parity_spot" not in got[("NIFTY", "2026-11-24")]             # a different expiry's value is never used


def test_the_forward_is_kept_for_a_minute_and_an_expired_one_is_served_while_one_background_read_replaces_it():
    mock, calls = transport(quotes={"BAJAJFINSV26NOV1000CE": {"last_price": 30.0}, "BAJAJFINSV26NOV1000PE": {"last_price": 22.0}})
    clock, jobs = [0.0], []
    reader = at_open.ForwardReader("http://market-data:8004", mock, clock=lambda: clock[0], spawn=jobs.append)
    wanted = at_open.needed_forwards([stock_leg()])
    assert reader.get(wanted) == {} and len(jobs) == 1 and not calls         # first sight: a background read, nothing waits
    assert reader.get(wanted) == {} and len(jobs) == 1                       # asked again while it runs: still ONE read
    jobs[0]()
    assert len(calls) == 1 and reader.get(wanted)
    clock[0] = 30.0
    reader.get(wanted)
    assert len(calls) == 1 and len(jobs) == 1
    clock[0] = 90.0
    assert reader.get(wanted)                                              # the held answer is served at once
    assert len(calls) == 1 and len(jobs) == 2
    jobs[1]()
    assert len(calls) == 2


def test_no_pair_or_an_implausible_forward_keeps_the_leg_on_the_labelled_approximate_basis():
    mock, _ = transport(quotes={})
    none = read(mock, at_open.needed_forwards([stock_leg()]))
    assert "reason" in none[("BAJAJFINSV", "2026-11-24")]
    item = stock_leg()
    at_open.attach([item], EST, OFF, {"b1": 0.30}, {}, none)
    assert item["at_open"]["inputs"]["price_basis"] == at_open.PRICE_BASIS   # said approximate, never silently better
    stale = {("BAJAJFINSV", "2026-11-24"): {"pairs": [(1000.0, 5.0, 90.0)]}}  # one stale last price: forward ~915
    item = stock_leg()
    at_open.attach([item], EST, OFF, {"b1": 0.30}, {}, stale)
    assert item["at_open"]["inputs"]["price_basis"] == at_open.PRICE_BASIS


def test_the_target_ladder_is_read_on_the_forward_and_its_now_row_is_the_underlying_now():
    item = stock_leg(levels={"targets": [30.0, 36.0], "stop": 18.0})
    forwards = {("BAJAJFINSV", "2026-11-24"): {"pairs": [(1000.0, 30.0, 22.0)], "source": "market-data option quotes"}}
    at_open.attach_underlying_at([item], OFF, {}, {}, forwards)
    levels = {row["premium"]: row["underlying"] for row in item["underlying_at"]["levels"]}
    assert levels[24.0] == 1000.0                                            # the Now row: the leg's own price at the spot
    assert levels[18.0] < 1000.0 < levels[30.0] < levels[36.0]
    assert PARITY_WORDS in item["underlying_at"]["basis"]


def test_needed_forwards_lists_each_open_option_expiry_once_with_its_contracts():
    items = [stock_leg(), stock_leg(id="b2", tradingsymbol="BAJAJFINSV26NOV1100PE", strike=1100.0, option_type="PE"),
             stock_leg(id="b3", expiry="2026-12-29", tradingsymbol="BAJAJFINSV26DEC1000CE"), stock_leg(id="c", status="CLOSED"),
             {"id": "e", "status": "OPEN", "kind": "EQUITY", "quantity": 1}]
    assert at_open.needed_forwards(items) == {
        ("BAJAJFINSV", "2026-11-24"): {"BAJAJFINSV26NOV1000CE", "BAJAJFINSV26NOV1100PE"},
        ("BAJAJFINSV", "2026-12-29"): {"BAJAJFINSV26DEC1000CE"}}
