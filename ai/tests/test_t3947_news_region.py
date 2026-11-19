"""T-3947 (click audit 17 Nov 2026; the live World read of 19 Nov still held two): News > World showed Indian company
stories under "United States": "SBI trades firm in down market, stock up 16% in Nov; brokerages stay upbeat" (Business
Standard Markets) and "TCS share price down 26% in 2026: Is this a buying opportunity? ..." (Mint Markets).
Root cause: collector._infer_region searched its region words as letters anywhere, so "dow" inside "down" made the
story American before the feed's own region (India) was looked at. Headlines are the live ones; no network."""
from aiad.news import collector, grouping, sources

NAMES = sources.STATIC_KEYWORD_MAP
SBI = "SBI trades firm in down market, stock up 16% in Nov; brokerages stay upbeat"
SBI_LEDE = "SBI's share price hit intraday high of ₹1,118.55, trading at its highest level since August 7, 2026"
TCS = "TCS share price down 26% in 2026: Is this a buying opportunity? What do technical charts suggest?"
TCS_LEDE = "TCS shares fell more than 1% on Wednesday amid broader market weakness, despite strong September-quarter results."


def _feed(title, lede):
    return (b'<rss><channel><item><title>' + title.encode() + b'</title><link>https://example.test/a</link>'
            b'<description>' + lede.encode() + b'</description><pubDate>Wed, 18 Nov 2026 07:10:00 +0000</pubDate>'
            b'</item></channel></rss>')


def test_an_indian_outlets_company_story_is_never_american():
    source = {"id": "bs-markets", "name": "Business Standard Markets", "url": "https://example.test/rss", "region": "IN"}
    for title, lede in ((SBI, SBI_LEDE), (TCS, TCS_LEDE)):
        (story,) = collector.parse_feed(source, _feed(title, lede), NAMES)
        assert story["region"] == "IN", title                             # old: 'US' ("dow" in "down")
        assert story["marketCapBucket"] == "LARGE"
    # an NSE company is India's even when the story also names Wall Street's index and comes from a world feed
    world = {"id": "google-global-003", "name": "Google Global Feed 003", "url": "https://news.google.com/rss/x",
             "region": "GLOBAL"}
    (adr,) = collector.parse_feed(world, _feed("Infosys ADR slips as Nasdaq falls - Reuters", ""), NAMES)
    assert adr["region"] == "IN"                                           # old: 'US'


def test_region_words_are_whole_words():
    assert collector._infer_region("GLOBAL", "Shares slide in a down market as expenses rise") == "GLOBAL"   # old: 'IN' ("nse")
    assert collector._infer_region("GLOBAL", "Brokers offered discounts on turbine orders") == "GLOBAL"      # old: 'IN' ("rbi")
    assert collector._infer_region("GLOBAL", "Dow slips as Fed officials signal patience") == "US"
    assert collector._infer_region("GLOBAL", "Wall Street ends higher; Indian ADRs gain") == "IN"
    assert collector._infer_region("GLOBAL", "Rupee opens weaker against the dollar") == "IN"
    assert collector._infer_region("IN", "Lender raises funds through bonds") == "IN"


def _stored(key, title, summary, source_id, region, bucket, symbols):
    return {"dedup_key": key * 32, "source_id": source_id, "title": title, "summary": summary, "publisher": "Outlet",
            "published_at": "2026-11-18T07:10:00+00:00", "ingested_at": "2026-11-18T07:15:00+00:00", "region": region,
            "market_cap_bucket": bucket, "symbols": symbols, "provenance": {"feed_ids": [source_id], "sources": ["Outlet"]}}


def test_a_story_stored_as_american_by_the_old_search_is_served_as_indias():
    sbi = grouping.merged_story([_stored("a", SBI, SBI_LEDE, "bs-markets", "US", "LARGE", ["SBIN"])])
    assert sbi["region"] == "IN"                                           # old: 'US' until the story aged out
    macro = grouping.merged_story([_stored("b", "Markets settle lower in a down session", "Banks led the fall.",
                                           "mint-markets", "US", "MACRO", [])])
    assert (macro["region"], macro["market_cap_bucket"]) == ("IN", "LARGE")
    # a real United States story, a world feed's story and an official source's region stay as stored
    fed = grouping.merged_story([_stored("c", "Fed holds rates as Dow hits record", "", "google-global-001", "US", "MACRO", [])])
    assert (fed["region"], fed["market_cap_bucket"]) == ("US", "MACRO")
    down = grouping.merged_story([_stored("d", "Copper miners slide in a down week", "", "google-global-011", "US", "MACRO", [])])
    assert down["region"] == "GLOBAL"                                      # old: 'US' ("dow" in "down")
    official = grouping.merged_story([_stored("e", "Federal Reserve issues FOMC statement", "", "fed-press-all", "US", "MACRO", [])])
    assert official["region"] == "US"
