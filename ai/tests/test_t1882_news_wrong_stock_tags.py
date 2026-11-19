"""T-1882 (live 29 Oct 2026, GET /news at 10:40 IST): news stories carried stocks they are not about, and the Dashboard's
"News on your stocks" and the Desk news trust those tags. The headlines below are the live ones; the descriptions and
joined reports are SIMULATED in the shape the feeds deliver them.

Causes: (1) a Google News item's description is Google's list of OTHER outlets' headlines, and it was tagged like the
article ("3 Defense Stocks..." -> INFY/SUNPHARMA/TITAN/ADANIPOWER/TATAMOTORS/COPPER, "Opening Bell..." -> TATASTEEL,
"Sensex Today... Jio Platforms Up 4%" -> TCS); (2) a short name before another company's word ("SBI Securities", the
broker named in "Broker's Call: Lumax Auto Tech (Buy)") tagged SBIN; (3) build_story gave a story the union of every
joined report's stocks ("Meesho's net loss narrows" got ADANIENT/ADANIPOWER/COPPER from other "Q2 Results 2026
Highlights: ..." reports) and the store unioned the tags again on every later sighting, so a wrong tag stuck."""
from datetime import UTC, datetime

import pytest

from aiad.news import collector, sources, store

STATIC = sources.STATIC_KEYWORD_MAP
GOOGLE = {"id": "google-in-020", "name": "Google India Feed 020", "region": "IN",
          "url": "https://news.google.com/rss/search?q=defence+stocks+india"}
BL = {"id": "bl-markets", "name": "Business Line Markets", "region": "IN", "url": "https://example.test/bl.rss"}


def _rss(title: str, description: str, link: str = "https://example.test/a") -> bytes:
    return (f"<rss><channel><item><title>{title}</title><description><![CDATA[{description}]]></description>"
            f"<link>{link}</link><pubDate>Thu, 29 Oct 2026 04:30:00 GMT</pubDate></item></channel></rss>").encode("utf-8")


def _google_related(*headlines: str) -> str:
    """Google News' description: an <ol> of related coverage, each another outlet's headline."""
    return "<ol>" + "".join(f'<li><a href="https://news.google.com/x">{h}</a>&nbsp;&nbsp;<font>Outlet</font></li>'
                            for h in headlines) + "</ol>"


def _parse(source: dict, title: str, description: str) -> dict:
    return collector.parse_feed(source, _rss(title, description), STATIC)[0]


def test_a_google_item_is_tagged_from_its_headline_never_from_googles_related_list():
    defense = _parse(GOOGLE, "3 Defense Stocks to Watch After India's 2.12 Trillion Rupee Military Upgrade - Yahoo Finance",
                     _google_related("3 Defense Stocks to Watch After India's 2.12 Trillion Rupee Military Upgrade",
                                     "Infosys, Sun Pharma, Titan among top Nifty losers",
                                     "Adani Power and Tata Motors in focus as copper rallies"))
    assert defense["title"].startswith("3 Defense Stocks") and defense["tickers"] == []
    bell = _parse(GOOGLE, "Opening Bell: Sensex Rises 92 Points; IT and Media Stocks Gain - Equitypandit",
                  _google_related("Opening Bell: Sensex Rises 92 Points", "Tata Steel slips after Q2 miss"))
    assert bell["tickers"] == ["SENSEX"]
    jio = _parse(GOOGLE, "Sensex Today Trades Higher | Nifty Above 22,700 | Jio Platforms Up 4% - Equitymaster",
                 _google_related("Sensex Today Trades Higher", "TCS shares fall 2% after deal delay"))
    assert jio["tickers"] == ["SENSEX", "NIFTY50"]
    assert {e["where"] for e in jio["symbolEvidence"]} == {"headline"}
    assert all(e["confidence"] == "high" for e in jio["symbolEvidence"])


def test_a_broker_named_in_the_lede_is_not_the_stock_the_call_is_about():
    lumax = _parse(BL, "Broker’s Call: Lumax Auto Tech (Buy)", "SBI Securities")
    assert lumax["tickers"] == []
    assert collector._infer_tickers("SBI Securities and SBI Life stay positive on SBI", STATIC) == ["SBIN"]


def test_a_direct_feed_lede_still_tags_with_medium_confidence():
    item = _parse(BL, "Lenders rally in late trade", "State Bank of India led the gains.")
    assert item["tickers"] == ["SBIN"]
    assert item["symbolEvidence"] == [{"symbol": "SBIN", "name": "state bank of india", "where": "summary",
                                       "confidence": "medium"}]


def test_a_story_carries_only_its_own_stocks_not_those_of_reports_joined_to_it():
    meesho = _parse(GOOGLE, "Q2 Results 2026 Highlights: Meesho's net loss narrows to Rs 132 cr, revenue rises 11.3% QoQ"
                            " - Moneycontrol.com", "")
    adani = _parse({**GOOGLE, "id": "google-in-021"},
                   "Q2 Results 2026 Highlights: Adani Power net profit narrows, revenue rises 11.3% QoQ - Adani", "")
    copper = _parse({**GOOGLE, "id": "google-in-022"},
                    "Q2 Results 2026 Highlights: copper maker net loss narrows, revenue rises 11.3% QoQ - TradingView", "")
    assert meesho["tickers"] == [] and adani["tickers"] == ["ADANIPOWER"] and copper["tickers"] == ["COPPER"]
    clusters = collector.build_clusters([meesho, adani, copper])
    assert len(clusters[0]) == 3                     # the same wording still joins them (source count unchanged here)
    story = collector.build_story(clusters[0])
    assert story["title"].startswith("Q2 Results 2026 Highlights: Meesho") and story["symbols"] == []


def _stored(key: str, title: str, summary: str, symbols: list[str], source_id: str = "google-in-020") -> dict:
    now = "2026-10-29T05:00:00+00:00"
    return {"dedup_key": key, "source_id": source_id, "title": title, "summary": summary, "symbols": symbols,
            "published_at": now, "ingested_at": now, "last_seen_at": now, "region": "IN",
            "provenance": {"sources": ["a"], "display_sources": ["a"], "source_count": 1}}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    monkeypatch.delenv("AIAD_NEWS_UNIVERSE_FILE", raising=False)
    c = store.connect()
    yield c
    c.close()


def test_a_wrong_tag_stored_by_the_old_collector_is_dropped_on_read(conn):
    now = datetime(2026, 10, 29, 5, 10, tzinfo=UTC)
    rows = [
        _stored("a" * 32, "Q2 Results 2026 Highlights: Meesho's net loss narrows to Rs 132 cr, revenue rises 11.3% QoQ",
                "Q2 Results 2026 Highlights: Meesho's net loss narrows Moneycontrol.com", ["ADANIENT", "ADANIPOWER", "COPPER"]),
        _stored("b" * 32, "Broker’s Call: Lumax Auto Tech (Buy)", "SBI Securities", ["SBIN"], source_id="bl-markets"),
        _stored("c" * 32, "Q2 Results Today Live: Coal India, Asian Paints, IndiGo, Trent to announce Q2 results, Adani Ports",
                "businessline brings to you latest Q2 announcements", ["COALINDIA", "ASIANPAINT", "ADANIPORTS"],
                source_id="bl-markets"),
    ]
    store.upsert(conn, [(r, [r["dedup_key"]]) for r in rows], now)
    got = {s["title"][:12]: s["symbols"] for s in store.page(conn, now=now)["items"]}
    # owner 16 Nov 2026: a results roundup naming several companies is the main story of none; they are its mentions
    assert got == {"Q2 Results 2": [], "Broker’s Cal": [], "Q2 Results T": []}
    roundup = next(s for s in store.page(conn, now=now)["items"] if s["title"].startswith("Q2 Results T"))
    assert roundup["mentions"][:2] == ["COALINDIA", "ASIANPAINT"] and roundup["tags_corrected"] is True
    assert store.get(conn, "a" * 32)["symbols"] == []


def test_a_story_seen_again_takes_its_new_tags_instead_of_adding_them(conn):
    first = _stored("d" * 32, "Infosys wins a large deal", "", ["INFY", "TITAN"])
    store.upsert(conn, [(first, ["d" * 32])], datetime(2026, 10, 29, 5, 0, tzinfo=UTC))
    store.upsert(conn, [({**first, "symbols": ["INFY"]}, ["d" * 32])], datetime(2026, 10, 29, 5, 15, tzinfo=UTC))
    raw = conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", ("d" * 32,)).fetchone()[0]
    assert '"symbols": ["INFY"]' in raw


def test_t2242_template_headlines_about_different_companies_never_join():
    from aiad.news.collector import title_match

    a = {"title": "Q2 Results 2026 Highlights: Acme Steel profit rises 12% on strong demand", "tickers": []}
    b = {"title": "Q2 Results 2026 Highlights: Zenith Pharma profit rises 12% on strong demand", "tickers": ["SUNPHARMA"]}
    c = {"title": "Q2 Results 2026 Highlights: Bharat Cement profit rises 12% on strong demand", "tickers": []}
    assert not title_match(a, b)
    assert not title_match(a, c)


def test_t2242_same_company_untagged_reports_still_join():
    from aiad.news.collector import title_match

    a = {"title": "Acme Steel Q2 profit rises 12% on strong demand", "tickers": []}
    b = {"title": "Acme Steel Q2 profit rises 12% on strong demand, says report", "tickers": []}
    assert title_match(a, b)


def test_t3180_a_stock_named_only_in_a_direct_feeds_text_is_found_and_a_google_list_is_not():
    """A feed's text is the lede (feeds carry about 500 characters; nothing longer is stored). A direct publisher's lede tags the
    stock, so the holdings read finds a story with no name in its headline. A Google item's text is other outlets' headlines
    (T-1882): untagged stays better than wrong."""
    title, lede = "Software results round-up", "Infosys raised its guidance for the year."
    direct = collector.story_tags(False, title, lede, STATIC)["symbols"]
    google = collector.story_tags(True, title, lede, STATIC)["symbols"]
    assert store._about({"title": title, "summary": lede, "symbols": direct}, ["INFY"])   # T-4174: the story's lede re-checks the tag
    assert not store._about({"title": title, "symbols": google}, ["INFY"])
