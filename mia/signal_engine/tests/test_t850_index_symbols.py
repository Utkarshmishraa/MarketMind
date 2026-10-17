"""T-850: GET /indicators/{symbol} serves the index runtimes, which are keyed by their Kite spot name ("NIFTY 50").

Until T-850 the symbol rule [A-Z0-9&-]{1,40} refused every index name with 422, so the Tracker's underlying spot for
NIFTY / BANKNIFTY option legs was always UNAVAILABLE. No market data: a stub engine that knows two runtimes.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from market_contracts.kite_names import INDEX_SPOT_NAMES
from signal_engine import config as C
from signal_engine.service import _SYMBOL_RE, create_app


def _client(known):
    from fastapi.testclient import TestClient
    engine = SimpleNamespace(indicators_view=lambda s: {"symbol": s, "price": {"ltp": known[s]}} if s in known else None)
    return TestClient(create_app(engine))


@pytest.mark.parametrize("path,symbol", [("/indicators/NIFTY%2050", "NIFTY 50"), ("/indicators/nifty%20bank", "NIFTY BANK"),
                                         ("/indicators/RELIANCE", "RELIANCE")])
def test_index_and_stock_runtimes_are_served(path, symbol):
    reply = _client({"NIFTY 50": 22987.4, "NIFTY BANK": 51234.5, "RELIANCE": 1400.0}).get(path)
    assert reply.status_code == 200 and reply.json()["symbol"] == symbol


@pytest.mark.parametrize("path", ["/indicators/NIFTY%20%2050", "/indicators/" + "A" * 41,
                                  "/indicators/" + "AB%20" * 13 + "AB", "/indicators/A_B"])
def test_malformed_names_are_still_refused(path):
    reply = _client({}).get(path)
    assert reply.status_code == 422 and reply.json()["error"] == "INVALID_SYMBOL"


def test_unknown_index_name_is_404_unknown_symbol():
    reply = _client({"NIFTY 50": 1.0}).get("/indicators/NIFTY%20FIN%20SERVICE")
    assert reply.status_code == 404 and reply.json() == {"error": "UNKNOWN_SYMBOL", "symbol": "NIFTY FIN SERVICE"}


def test_every_index_spot_name_is_a_valid_indicators_symbol():
    """The Tracker asks /indicators/{index_spot_name(underlying)}: no index name may be refused by validation."""
    for name in [*INDEX_SPOT_NAMES.values(), *C.load_config().universe.indices]:
        assert _SYMBOL_RE.fullmatch(name), name
