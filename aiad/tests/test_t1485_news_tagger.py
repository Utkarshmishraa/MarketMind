"""T-1485 (design review 23 Oct 2026, ticket 14): News tagged the wrong stock. A Bata India campaign story was tagged
INDIANB (Indian Bank) and a "Bank of Maharashtra" story BANKBARODA. Root cause: the server's Nifty-500 keyword map
(`mia/server/src/services/market_config._name_to_keywords`) adds each company's FIRST WORD as a shorthand ("indian" from
"Indian Bank", "bank" from "Bank of Baroda"), so one common word tagged a stock. Also a short name inside a longer one
tagged both ("tech mahindra" also M&M, "bank nifty" also NIFTY50). SIMULATED fixture: the pairs below are what that
builder writes for these companies (full name, cleaned name, first word)."""
import json

from aiad.news import collector, sources

# what market_config._build_from_nifty500 writes for these rows (full, cleaned, first-word shorthand)
UNIVERSE = [
    ("indian bank", "INDIANB"), ("indian", "INDIANB"),
    ("bank of baroda", "BANKBARODA"), ("bank baroda", "BANKBARODA"), ("bank", "BANKBARODA"),
    ("bank of maharashtra", "MAHABANK"), ("bank maharashtra", "MAHABANK"),
    ("bata india limited", "BATAINDIA"), ("bata", "BATAINDIA"),
    ("maruti suzuki india limited", "MARUTI"), ("maruti suzuki", "MARUTI"), ("maruti", "MARUTI"),
    ("tata steel limited", "TATASTEEL"), ("tata steel", "TATASTEEL"), ("tata", "TATASTEEL"),
    ("infosys limited", "INFY"), ("infosys", "INFY"),
]


def _tags(text, keyword_map):
    return collector._infer_tickers(text, keyword_map)


def test_a_first_word_shorthand_never_tags_a_stock():
    safe = sources.safe_keywords(UNIVERSE)
    assert ("indian", "INDIANB") not in safe and ("bank", "BANKBARODA") not in safe and ("tata", "TATASTEEL") not in safe
    assert ("maruti", "MARUTI") in safe                       # a curated alias (STATIC_KEYWORD_MAP) stays
    assert ("bata", "BATAINDIA") in safe and ("infosys", "INFY") in safe   # a one-word company name is the whole name
    assert _tags("Bata India launches a festive campaign for Indian shoppers", safe) == ["BATAINDIA"]
    assert _tags("Bank of Maharashtra posts record quarterly profit", safe) == ["MAHABANK"]
    assert _tags("Tata Motors rallies; bank stocks mixed", safe) == []
    assert _tags("Indian Bank cuts lending rates", safe) == ["INDIANB"]
    assert _tags("Maruti sales rise in October", safe) == ["MARUTI"]


def test_the_longest_name_wins_its_words():
    static = sources.STATIC_KEYWORD_MAP
    assert _tags("Tech Mahindra wins a large deal", static) == ["TECHM"]
    assert _tags("Bank Nifty slips as lenders fall", static) == ["NIFTYBANK"]
    assert _tags("Reliance Industries and Infosys lead; Mahindra flat", static) == ["RELIANCE", "INFY", "M&M"]


def test_the_universe_file_is_filtered(tmp_path, monkeypatch):
    path = tmp_path / "universe.json"
    path.write_text(json.dumps({"keyword_ticker_map": [list(p) for p in UNIVERSE], "india_feed_queries": ["nse india"]}),
                    encoding="utf-8")
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(path))
    keywords = sources.keyword_ticker_map()
    assert ("indian", "INDIANB") not in keywords and ("bank", "BANKBARODA") not in keywords
    raw = collector.parse_feed({"id": "bl-markets", "name": "Business Line Markets", "url": "https://example.test/rss",
                                "region": "IN"},
                               b"<rss><channel><item><title>Bata India festive campaign targets Indian buyers</title>"
                               b"<description>Bank stocks were mixed.</description><link>https://example.test/a</link>"
                               b"</item></channel></rss>", keywords)
    assert raw[0]["tickers"] == ["BATAINDIA"]
