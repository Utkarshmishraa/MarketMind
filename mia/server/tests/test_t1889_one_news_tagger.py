"""T-1889: the server's news writer (MARKETMIND_NEWS_WRITER=server: the dev stack and on-demand AI hosts) had a second
tagger. news_history.ticker_tags fell back to a raw substring match (LT in "results", M&M in "Tech Mahindra") and
_infer_tickers lacked AIAD's longest-name-wins rule. Both now use one rule, pinned by the case file AIAD's tests also
run (aiad/tests/fixtures/news/tagger_cases_v1.json, SIMULATED headlines)."""
import json
from pathlib import Path

import pytest

from src.services import market_config, market_feed

CASES = Path(__file__).resolve().parents[3] / "aiad" / "tests" / "fixtures" / "news" / "tagger_cases_v1.json"


@pytest.fixture(autouse=True)
def _static_map(monkeypatch):
    monkeypatch.setattr(market_feed, "KEYWORD_TICKER_MAP", market_config._STATIC_KEYWORD_MAP)


def test_the_server_tagger_follows_the_shared_cases():
    for case in json.loads(CASES.read_text(encoding="utf-8"))["cases"]:
        assert market_feed._infer_tickers(case["text"]) == case["tags"], case["text"]


def test_the_stored_tags_of_an_untagged_item_use_the_one_tagger():
    assert market_feed._stored_ticker_tags({"title": "Coforge Q2 results lift Tech Mahindra", "tickers": []}) == "TECHM"
    assert market_feed._stored_ticker_tags({"title": "Newly built warehouses lift capacity"}) == ""
    assert market_feed._stored_ticker_tags({"title": "ignored", "tickers": ["INFY", "TCS", "INFY"]}) == "INFY,TCS"
