"""T-2959 (T-2767 remainder): the Holdings page's expected-open line. Each demat holding is valued like an open equity
leg of the ONE estimate (at_open.attach): shares held x last price x NIFTY's implied gap moved by the stock's gap beta
(config/gap_beta.yaml, RESEARCH; a stock not in the file at an assumed beta of 1, said and counted). Old code: no
holdings estimate and no route (only open option/future legs). Fixed clock, fake server, no network."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts.session_date import IST
from trades import at_open

NOW = datetime(2026, 11, 5, 20, 0, tzinfo=IST)
EST = {"status": "OK", "label": "RESEARCH", "implied_gap_pct": 0.6, "range_pct": [0.3, 0.9],
       "line": "GIFT NIFTY implies open ~+0.6% · RESEARCH", "target_session": "2026-11-06"}
ROWS = [{"symbol": "M&M", "exchange": "NSE", "quantity": 10, "ltp": 3000.0},
        {"symbol": "ZZNOTINFILE", "exchange": "NSE", "quantity": 4, "ltp": 500.0},
        {"symbol": "SOLDALL", "exchange": "NSE", "quantity": 0, "ltp": 100.0, "soldQuantity": 5},
        {"symbol": "NOPRICE", "exchange": "NSE", "quantity": 2, "ltp": None}]


def test_each_holding_moves_by_its_own_beta_and_the_total_adds_the_valued_ones():
    beta = at_open.gap_betas()["underlyings"]["M&M"]["beta"]
    block = at_open.holdings_at_open(ROWS, EST, NOW)
    by = {h["symbol"]: h for h in block["holdings"]}
    assert set(by) == {"M&M", "ZZNOTINFILE", "NOPRICE"}          # a fully sold holding is not held: no line
    assert by["M&M"]["rupees"] == round(10 * 3000.0 * beta * 0.6 / 100, 2) and by["M&M"]["beta"] == beta
    assert by["ZZNOTINFILE"]["rupees"] == 12.0 and by["ZZNOTINFILE"]["assumption"] == at_open.BETA_ASSUMPTION
    assert by["NOPRICE"]["unavailable"] == "no last price"
    assert block["rupees"] == round(by["M&M"]["rupees"] + 12.0, 2)
    assert block["legs_valued"] == 2 and block["legs_not_valued"] == 1 and block["legs_assumed_beta"] == 1
    assert block["label"] == "RESEARCH" and block["line"] == EST["line"] and block["advisory"].startswith("advisory")
    assert block["range_rupees"][0] < block["rupees"] < block["range_rupees"][1]


def test_no_estimate_or_no_holdings_read_gives_no_figure_with_the_reason():
    gone = at_open.holdings_at_open(ROWS, {"status": "UNAVAILABLE", "reason": "GIFT NIFTY not quoted"}, NOW)
    assert gone["rupees"] is None and gone["reason"] == "GIFT NIFTY not quoted" and gone["holdings"] == []
    failed = at_open.holdings_at_open(None, EST, NOW, "HTTP 503")
    assert failed["status"] == "UNAVAILABLE" and failed["rupees"] is None
    assert failed["reason"] == "your holdings were not read (HTTP 503)"


def test_the_route_reads_the_holdings_and_the_trackers_one_estimate_reader():
    class Reader:
        def get(self):
            return EST

    class Tracker:
        _at_open_reader = Reader()
        _at_open_spots = None

        async def _read_holdings(self, client):
            return ROWS[:1], None

    app = FastAPI()
    app.include_router(at_open.holdings_router(Tracker()))
    with TestClient(app) as client:
        body = client.get(at_open.HOLDINGS_AT_OPEN_PATH).json()
    assert [h["symbol"] for h in body["holdings"]] == ["M&M"] and body["legs_valued"] == 1
    assert at_open.HOLDINGS_AT_OPEN_PATH.startswith("/api/trades/personal/")   # private: the owner's holdings
