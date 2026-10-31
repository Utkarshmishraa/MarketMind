"""T-1485 (design review 23 Oct 2026, ticket 14): News tagged the wrong stock. A Bata India campaign story was tagged
INDIANB (Indian Bank) and a "Bank of Maharashtra" story BANKBARODA. Root cause: the server's Nifty-500 keyword map
(`core/broker/src/services/market_config._name_to_keywords`) added each company's FIRST WORD as a shorthand ("indian"
from "Indian Bank", "bank" from "Bank of Baroda"). T-1631 fixed the builder at the source and AIAD trusts its list.
Also a short name inside a longer one tagged both ("tech mahindra" also M&M, "bank nifty" also NIFTY50). SIMULATED
fixture: `fixtures/news/server_universe_v1.json` is the builder's output for these companies (the server test
`test_t1631_name_keywords.py` checks it still matches)."""
from pathlib import Path

import pytest

from aiad.news import collector, sources

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "news" / "server_universe_v1.json"


@pytest.fixture
def universe(monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(FIXTURE))
    return sources.keyword_ticker_map()


def _tags(text, keyword_map):
    return collector._infer_tickers(text, keyword_map)


def test_a_first_word_shorthand_never_tags_a_stock(universe):
    assert ("indian", "INDIANB") not in universe and ("bank", "BANKBARODA") not in universe
    assert ("tata", "TATASTEEL") not in universe
    assert ("maruti", "MARUTI") in universe                       # a curated alias stays
    assert ("bata", "BATAINDIA") in universe and ("infosys", "INFY") in universe   # a one-word company name
    assert _tags("Bata India launches a festive campaign for Indian shoppers", universe) == ["BATAINDIA"]
    assert _tags("Bank of Maharashtra posts record quarterly profit", universe) == ["MAHABANK"]
    assert _tags("Tata Motors rallies; bank stocks mixed", universe) == ["TATAMOTORS"]
    assert _tags("Indian Bank cuts lending rates", universe) == ["INDIANB"]
    assert _tags("Maruti sales rise in October", universe) == ["MARUTI"]


def test_the_longest_name_wins_its_words():
    static = sources.STATIC_KEYWORD_MAP
    assert _tags("Tech Mahindra wins a large deal", static) == ["TECHM"]
    assert _tags("Bank Nifty slips as lenders fall", static) == ["NIFTYBANK"]
    assert _tags("Reliance Industries and Infosys lead; Mahindra flat", static) == ["RELIANCE", "INFY", "M&M"]


def test_t1882_same_wording_about_different_companies_stays_two_stories():
    """T-1882 (live 25 Oct: an ICICI Bank target story carried INFY): only reports of the same stock join one story."""
    static = sources.STATIC_KEYWORD_MAP
    icici = {"title": "JPMorgan raises ICICI Bank target to INR 1,800 for ICICI Bank stock"}
    infy = {"title": "JPMorgan raises Infosys target to INR 1,800 for Infosys stock"}
    icici2 = {"title": "JPMorgan raises ICICI Bank target to INR 1,800 on ICICI Bank stock"}
    for r in (icici, infy, icici2):
        r["tickers"] = _tags(r["title"], static)
    assert icici["tickers"] == ["ICICIBANK"] and infy["tickers"] == ["INFY"]
    clusters = collector.build_clusters([icici, infy, icici2])
    assert [[r["title"] for r in c] for c in clusters] == [[icici["title"], icici2["title"]], [infy["title"]]]
    assert collector.build_story([{**r, "sourceId": "s", "sourceEvidence": ["a"]} for r in clusters[0]])["symbols"] \
        == ["ICICIBANK"]
    untagged = {"title": icici["title"], "tickers": []}   # a report without stocks may still join by its wording
    assert collector.title_match(icici, untagged)


def test_t1889_shared_cases_hold_for_the_aiad_tagger():
    """T-1889: the server's rollback writer tags with the same rule; both packages run this one case file."""
    import json
    cases = json.loads((FIXTURE.parent / "tagger_cases_v1.json").read_text(encoding="utf-8"))["cases"]
    for case in cases:
        assert _tags(case["text"], sources.STATIC_KEYWORD_MAP) == case["tags"], case["text"]


def test_the_universe_file_tags_a_feed_story(universe):
    raw = collector.parse_feed({"id": "bl-markets", "name": "Business Line Markets", "url": "https://example.test/rss",
                                "region": "IN"},
                               b"<rss><channel><item><title>Bata India festive campaign targets Indian buyers</title>"
                               b"<description>Bank stocks were mixed.</description><link>https://example.test/a</link>"
                               b"</item></channel></rss>", universe)
    assert raw[0]["tickers"] == ["BATAINDIA"]
