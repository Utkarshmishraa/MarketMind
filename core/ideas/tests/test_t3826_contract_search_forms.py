"""T-3826 (owner 17 Nov 2026: "bse nov 4000 ce no able to find on kite app"): the contract search (GET
/api/ideas/watch/search, ideas/contract_search.py) finds a contract by its trading code, its display name and loose forms.
Live 17 Nov: "BSE26NOV4000CE" (the code the Ideas card's Copy button copied) found nothing while "BSE 4000 CE" did. Fixed
SIMULATED catalogue rows (one stock monthly whose expiry a holiday moved to Mon 23 Nov, an index weekly, a stock
monthly, a BSE-exchange index weekly), a fixed day. Fails on the old code: the code and the glued forms found nothing."""
from __future__ import annotations

from datetime import date

import pytest

from ideas.contract_search import search

DAY = date(2026, 11, 17)


def _row(symbol, underlying, strike, side, expiry, exchange="NFO"):
    return {"instrument_token": abs(hash(symbol)) % 10_000_000 + 1, "symbol": symbol, "underlying": underlying,
            "strike": strike, "option_type": side, "expiry": expiry, "lot_size": 200, "exchange": exchange}


ROWS = [_row("BSE26NOV4000CE", "BSE", 4000, "CE", "2026-11-23"), _row("BSE26DEC4000CE", "BSE", 4000, "CE", "2026-12-28"),
        _row("NIFTY26N2425000CE", "NIFTY", 25000, "CE", "2026-11-24"), _row("INFY26NOV1500PE", "INFY", 1500, "PE", "2026-11-23"),
        _row("SENSEX26N1982400CE", "SENSEX", 82400, "CE", "2026-11-19", exchange="BFO")]


@pytest.mark.parametrize("query, symbol", [
    ("BSE26NOV4000CE", "BSE26NOV4000CE"), ("bse26nov4000ce", "BSE26NOV4000CE"), ("NFO:BSE26NOV4000CE", "BSE26NOV4000CE"),
    (" BSE26NOV4000CE ", "BSE26NOV4000CE"), ("BSE NOV 4000 CE", "BSE26NOV4000CE"), ("BSE 23 Nov 4000 CE", "BSE26NOV4000CE"),
    ("bse nov 4000 call", "BSE26NOV4000CE"), ("BSE NOV 4000CE", "BSE26NOV4000CE"), ("bse 4000 ce", "BSE26NOV4000CE"),
    ("NIFTY26N2425000CE", "NIFTY26N2425000CE"), ("nifty 24 nov 25000 ce", "NIFTY26N2425000CE"),
    ("INFY26NOV1500PE", "INFY26NOV1500PE"), ("infy nov 1500 put", "INFY26NOV1500PE"),
    ("BFO:SENSEX26N1982400CE", "SENSEX26N1982400CE"), ("sensex 82400 ce", "SENSEX26N1982400CE"),
])
def test_the_code_the_display_name_and_loose_forms_find_the_contract(query, symbol):
    found = search(ROWS, query, DAY)
    assert found and found[0]["tradingsymbol"] == symbol, (query, [f["tradingsymbol"] for f in found])


def test_the_exact_code_answers_that_contract_only_with_its_segment_and_expiry():
    [hit] = search(ROWS, "BSE26NOV4000CE", DAY)
    assert (hit["exchange"], hit["expiry"], hit["label"]) == ("NFO", "2026-11-23", "BSE 23 Nov 2026 4000 CE")


def test_an_expired_code_is_not_offered():
    assert search(ROWS, "BSE26NOV4000CE", date(2026, 11, 24)) == []
