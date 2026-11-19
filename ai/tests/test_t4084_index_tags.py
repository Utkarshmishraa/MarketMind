"""T-4084: the news tagger knew four indices (NIFTY 50, Bank Nifty, Sensex, Nifty Midcap); a story about Fin Nifty, Midcap
Nifty (Midcap Select), Nifty Next 50 or Bankex carried no index tag, so the web matched it by headline name. Each index
MarketMind follows is now tagged by its F&O root, and a longer index name never also tags a shorter one. SIMULATED text."""
import pytest

from aiad.news import collector, sources

STATIC = sources.STATIC_KEYWORD_MAP


@pytest.mark.parametrize("text, tag", [
    ("Fin Nifty weekly expiry sees heavy call writing", ["FINNIFTY"]),
    ("Nifty Financial Services index ends higher", ["FINNIFTY"]),
    ("Midcpnifty options see record volumes", ["MIDCPNIFTY"]),
    ("Nifty Midcap Select closes at a record", ["MIDCPNIFTY"]),
    ("Nifty Next 50 lags the benchmark", ["NIFTYNXT50"]),
    ("Bankex expiry day: lenders drag the index", ["BANKEX"]),
])
def test_each_followed_index_is_tagged_by_its_root_and_nothing_shorter(text, tag):
    assert collector._infer_tickers(text, STATIC) == tag


def test_the_older_index_tags_are_unchanged():
    assert collector._infer_tickers("Nifty ends flat while Sensex slips", STATIC) == ["NIFTY50", "SENSEX"]
    assert collector._infer_tickers("Nifty Midcap index gains", STATIC) == ["NIFTYMID"]
    assert collector._infer_tickers("Bank Nifty slips as lenders fall", STATIC) == ["NIFTYBANK"]
