"""T-2775: the news tagger knew ~52 fixed stocks (27% of ideas could ever get news) with stale ZOMATO / TATAMOTORS.
Its names now come from the traded universe: every stock of Kite's NFO list, named by the NSE list's company names.
SIMULATED fixture rows in Kite's instrument-list shape; no network (the fetch is a fake)."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from aiad.news import collector, job, sources, universe

NOW = datetime(2026, 11, 5, 2, 0, tzinfo=UTC)


def _fut(name):
    return {"tradingsymbol": f"{name}26NOVFUT", "name": name, "segment": "NFO-FUT", "instrument_type": "FUT"}


NFO = [_fut(n) for n in ("RELIANCE", "COFORGE", "ETERNAL", "TMPV", "BANKINDIA", "MARUTI", "NIFTY", "BANKNIFTY",
                         "LT", "DIXON")]
NFO.append({"tradingsymbol": "COFORGE26NOV1800CE", "name": "COFORGE", "segment": "NFO-OPT", "instrument_type": "CE"})
NSE = [{"tradingsymbol": s, "name": n, "segment": "NSE", "instrument_type": "EQ"} for s, n in (
    ("RELIANCE", "RELIANCE INDUSTRIES"), ("COFORGE", "COFORGE"), ("ETERNAL", "ETERNAL"),
    ("TMPV", "TATA MOTORS PASSENGER VEHICLES"), ("BANKINDIA", "BANK OF INDIA"), ("MARUTI", "MARUTI SUZUKI INDIA"),
    ("LT", "LARSEN & TOUBRO"), ("DIXON", "DIXON TECHNOLOGIES (INDIA)"), ("HDFCBANK", "HDFC BANK"),
    ("TATAMOTORS", "TATA MOTORS"))]


@pytest.fixture
def keyword_map():
    return universe.build_keyword_map(NFO, NSE)


def _tags(text, keyword_map):
    return collector._infer_tickers(text, keyword_map)


def test_every_traded_stock_is_taggable_by_its_company_name(keyword_map):
    assert _tags("Coforge wins a $200 million deal", keyword_map) == ["COFORGE"]
    assert _tags("Dixon Technologies shares jump on PLI approval", keyword_map) == ["DIXON"]
    assert _tags("Tata Motors Passenger Vehicles posts Q2 loss", keyword_map) == ["TMPV"]
    assert _tags("Larsen & Toubro bags a large order", keyword_map) == ["LT"]
    assert _tags("Reliance Industries and Maruti lead gains", keyword_map) == ["RELIANCE", "MARUTI"]


def test_stale_symbols_drop_out_and_brand_aliases_follow_the_rename(keyword_map):
    symbols = {s for _, s in keyword_map}
    assert "ZOMATO" not in symbols and "TATAMOTORS" not in symbols     # not on the F&O list
    assert "HDFCBANK" not in symbols                                   # not traded in this fixture: no stock tag
    assert _tags("Zomato parent Eternal rallies 5%", keyword_map) == ["ETERNAL"]
    assert ("maruti", "MARUTI") in keyword_map and ("l&t", "LT") in keyword_map   # curated aliases of traded stocks


def test_t4149_max_healthcare_is_named_while_it_is_traded_and_never_when_it_is_not(keyword_map):
    """Kite abbreviates the company's name, so its list gave no name that a story uses (19 Nov news batch)."""
    traded = universe.build_keyword_map([*NFO, _fut("MAXHEALTH")], NSE)
    assert _tags("Max Healthcare Institute Q2 profit rises 20%", traded) == ["MAXHEALTH"]   # old: []
    assert "MAXHEALTH" not in {s for _, s in keyword_map}          # a stock not on the list is no tag


def test_t4149_sbi_holdings_crypto_stories_are_not_state_bank_of_india():
    """"SBI to Test Stablecoin" is Japan's SBI Holdings (19 Nov news batch); the bank's own stories keep their tag."""
    names = universe.build_keyword_map([_fut("SBIN")], [{"tradingsymbol": "SBIN", "name": "STATE BANK OF INDIA",
                                                         "segment": "NSE", "instrument_type": "EQ"}])
    tags = lambda h: collector.story_tags(False, h, "", names)["symbols"]    # noqa: E731
    assert tags("SBI to Test Stablecoin on Ripple's ledger in Japan") == []           # old: ['SBIN']
    assert tags("SBI shares rise 2% on strong Q2 profit") == ["SBIN"]
    assert tags("State Bank of India to test a stablecoin pilot") == ["SBIN"]        # its full name still tags


def test_a_generic_word_never_tags_and_market_names_stay(keyword_map):
    assert ("bank", "BANKINDIA") not in keyword_map
    assert _tags("Bank of India cuts lending rates", keyword_map) == ["BANKINDIA"]
    assert _tags("Bank stocks mixed as Nifty slips", keyword_map) == ["NIFTY50"]
    assert "NIFTY" not in {s for _, s in keyword_map} and _tags("Gold climbs", keyword_map) == ["XAUUSD"]


def test_the_static_fallback_has_no_stale_entries():
    assert ("tata motors", "TATAMOTORS") not in sources.STATIC_KEYWORD_MAP
    assert ("zomato", "ZOMATO") not in sources.STATIC_KEYWORD_MAP


def test_refresh_writes_the_file_the_tagger_reads_once_a_day(tmp_path, monkeypatch):
    target = tmp_path / "news_universe.json"
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(target))
    calls = []

    def fetch(exchange):
        calls.append(exchange)
        return NFO if exchange == "NFO" else NSE

    assert [p for p in sources.keyword_ticker_map() if p[1]] == list(sources.STATIC_KEYWORD_MAP)   # no file: static list
    out = universe.refresh(NOW, fetch=fetch)
    assert out["status"] == "OK" and out["traded_stocks"] == 8 and calls == ["NFO", "NSE"]
    assert json.loads(target.read_text(encoding="utf-8"))["schema"] == universe.SCHEMA
    assert _tags("Coforge wins a deal", sources.keyword_ticker_map()) == ["COFORGE"]
    assert universe.refresh(NOW + timedelta(hours=3), fetch=fetch)["status"] == "FRESH" and len(calls) == 2
    assert universe.refresh(NOW + timedelta(hours=21), fetch=fetch)["status"] == "OK" and len(calls) == 4


def test_a_failed_refresh_keeps_the_last_good_list(tmp_path, monkeypatch):
    target = tmp_path / "news_universe.json"
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(target))
    universe.refresh(NOW, fetch=lambda ex: NFO if ex == "NFO" else NSE)
    before = target.read_text(encoding="utf-8")

    def down(exchange):
        raise OSError("market-data down")

    assert universe.refresh(NOW + timedelta(days=2), fetch=down)["status"] == "ERROR"
    assert universe.refresh(NOW + timedelta(days=2), fetch=lambda ex: [])["status"] == "ERROR"   # empty list refused
    assert target.read_text(encoding="utf-8") == before


def test_without_the_market_data_address_the_refresh_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(tmp_path / "u.json"))
    assert universe.refresh(NOW)["status"] == "SKIPPED" and not (tmp_path / "u.json").exists()
    monkeypatch.setenv("AIAD_MARKET_DATA_URL", "https://example.com")           # an internet host is refused
    assert universe.refresh(NOW)["status"] == "ERROR"


def test_the_news_run_refreshes_the_names_first(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    seen = []
    monkeypatch.setattr(universe, "refresh", lambda now: seen.append(now) or {"status": "SKIPPED"})
    out = job.run_once(fetch=lambda source, timeout: b"<rss><channel></channel></rss>", now=NOW)
    assert seen == [NOW] and out["universe"] == {"status": "SKIPPED"}


def test_t3837_a_failed_rebuild_is_said_in_words_and_marks_the_list_stale(tmp_path, monkeypatch, caplog):
    """T-3837 (17 Nov 11:02: the first news run after a deploy asked market-data 0.3 s before it answered): the log line
    names the cause and what is kept; the News page's note says the list is old until a rebuild works."""
    import urllib.error

    target = tmp_path / "news_universe.json"
    monkeypatch.setenv("AIAD_NEWS_UNIVERSE_FILE", str(target))
    assert universe.freshness(NOW)["status"] == "BUILT_IN" and "about 50" in universe.freshness(NOW)["note"]
    universe.refresh(NOW, fetch=lambda ex: NFO if ex == "NFO" else NSE)
    assert universe.freshness(NOW + timedelta(hours=3)) | {"built_at": None} == {
        "built_at": None, "age_hours": 3.0, "last_failure_at": None, "status": "FRESH", "note": None}
    assert universe.freshness(NOW + timedelta(hours=21))["status"] == "DUE"   # the next run rebuilds it; nothing to say

    def refused(exchange):
        raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))

    later = NOW + timedelta(hours=23)
    with caplog.at_level("INFO", logger="aiad.news.universe"):
        assert universe.refresh(later, fetch=refused)["status"] == "ERROR"
    assert "news_names_not_rebuilt error=ConnectionRefusedError held=the list built 23 h ago" in caplog.text
    stale = universe.freshness(later)
    assert stale["status"] == "STALE" and stale["note"].startswith("Company names for matching stories are 23 h old")
    with caplog.at_level("INFO", logger="aiad.news.universe"):
        assert universe.refresh(later, fetch=lambda ex: NFO if ex == "NFO" else NSE)["status"] == "OK"   # the next run
    assert "news_names_rebuilt stocks=8 names=" in caplog.text
    assert universe.freshness(later)["status"] == "FRESH" and universe.freshness(later)["note"] is None
