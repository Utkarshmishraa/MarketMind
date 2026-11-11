"""T-3108 (12 Nov 2026): the direct feeds are ones that answer a plain RSS reader. The Economic Times section URLs are
the ones ET lists on its RSS page (the old .../rss.cms answered an HTML page); Moneycontrol and Zee Business refuse a
reader (403, robots.txt too) and Financial Express retired RSS (410), so none of them is read. No network here."""
from __future__ import annotations

from urllib.parse import urlparse

from aiad.news import sources

REFUSED_OR_RETIRED = ("moneycontrol.com", "zeebiz.com", "financialexpress.com")


def test_economic_times_feeds_are_the_published_rssfeeds_urls():
    et = {s["id"]: s["url"] for s in sources.INDIAN_DIRECT_RSS if "economictimes" in s["url"]}
    assert set(et) == {"et-markets", "et-stocks", "et-biz"}
    for url in et.values():
        assert "/rssfeeds/" in url and url.endswith(".cms") and url.startswith("https://"), url


def test_no_feed_of_a_source_that_refused_or_retired_its_rss():
    hosts = {urlparse(s["url"]).hostname or "" for s in sources.INDIAN_DIRECT_RSS}
    assert not [h for h in hosts if h.endswith(REFUSED_OR_RETIRED)], hosts


def test_feed_ids_stay_unique():
    ids = [s["id"] for s in sources.INDIAN_DIRECT_RSS]
    assert len(ids) == len(set(ids))
