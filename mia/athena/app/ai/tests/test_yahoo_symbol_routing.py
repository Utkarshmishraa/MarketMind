import logging
import sys
from types import SimpleNamespace

from src.services import data_fetcher, holding_analysis_service
from src.services.market_data.symbols import yahoo_symbol_candidates
from src.services.market_data.yf_client import suppress_yf_output


def test_numeric_security_codes_are_routed_only_to_bse():
    assert yahoo_symbol_candidates("509020") == ["509020.BO"]


def test_explicit_exchange_hints_do_not_probe_the_other_exchange():
    assert yahoo_symbol_candidates("ABC", "BSE") == ["ABC.BO"]
    assert yahoo_symbol_candidates("ABC", "NSE") == ["ABC.NS"]


def test_unknown_alpha_symbol_retains_controlled_fallback_order():
    assert yahoo_symbol_candidates("ABC") == ["ABC.NS", "ABC.BO", "ABC"]


def test_yfinance_logger_is_silent_inside_guarded_calls():
    logger = logging.getLogger("yfinance")
    previous = logger.level

    with suppress_yf_output():
        assert logger.level > logging.CRITICAL

    assert logger.level == previous


def test_numeric_candle_fetch_never_constructs_an_nse_ticker(monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=lambda symbol: symbol))
    monkeypatch.setattr(
        data_fetcher,
        "quiet_history",
        lambda ticker, **_kwargs: seen.append(ticker) or SimpleNamespace(empty=True),
    )

    assert data_fetcher._fetch_yahoo("509020") == []
    assert seen == ["509020.BO"]


def test_numeric_fundamentals_never_construct_an_nse_ticker(monkeypatch):
    seen = []
    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=lambda symbol: symbol))
    monkeypatch.setattr(
        holding_analysis_service,
        "quiet_info",
        lambda ticker: seen.append(ticker) or {},
    )
    holding_analysis_service._FUND_CACHE.clear()

    assert holding_analysis_service._load_fundamentals("509020") is None
    assert seen == ["509020.BO"]
