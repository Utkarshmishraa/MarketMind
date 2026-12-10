"""T-4068 point 1: NSE corporate announcements answered "invalid RSS XML (possibly HTML)" three times on 17 Nov 2026
(and once more on 18 Nov), and nothing kept what the site had sent, so a block page could not be told from an error
page. Root cause: the collector kept only the parser's message of an answer that is no feed. Now its size and first
200 bytes go to the debug log; the run's plain line and the feed's failure are unchanged. Mocked HTTP; no network."""
from __future__ import annotations

import logging

import pytest

from aiad.news import collector
from aiad.news.source_list import OFFICIAL_SOURCES

NSE = next(s for s in OFFICIAL_SOURCES if s["id"] == "nse-announcements")
WIRE = {"id": "direct-wire", "name": "Test Wire", "url": "https://wire.example.test/rss", "region": "IN"}
BLOCK_PAGE = (b"<!DOCTYPE html><html><head><meta charset=utf-8><title>Access Denied</title></head><body><br>"
              + b"x" * 400 + b"</body></html>")   # a web page, not XML: an unquoted attribute, an unclosed tag


@pytest.fixture(autouse=True)
def _static_names(monkeypatch):
    monkeypatch.setattr(collector.cfg, "keyword_ticker_map", lambda: [("infosys", "INFY")])


def _collect(source, answer):
    def fetch(_source, _timeout):
        if isinstance(answer, Exception):
            raise answer
        return answer
    return collector.collect([source], fetch=fetch, manners=collector.Politeness(sleep=lambda _s: None))


@pytest.mark.parametrize("source", [NSE, WIRE])
def test_an_answer_that_is_no_feed_keeps_its_size_and_first_bytes_at_debug(source, caplog):
    with caplog.at_level(logging.DEBUG, logger="aiad.news.collector"):
        got = _collect(source, BLOCK_PAGE)
    row = next(s for s in got["stats"] if s["source_id"] == source["id"])
    assert not row["ok"] and row["kind"] == "BAD_FEED" and "invalid RSS" in row["error"]   # the failure is unchanged
    kept = [r for r in caplog.records if r.getMessage().startswith("news_feed_answer_not_a_feed")]
    assert len(kept) == 1 and kept[0].levelno == logging.DEBUG                       # old: nothing kept
    text = kept[0].getMessage()
    assert f"source={source['id']}" in text and f"bytes={len(BLOCK_PAGE)}" in text
    assert "<title>Access Denied</title>" in text
    assert text.count("x") < collector.BAD_ANSWER_HEAD_BYTES + 60                    # the first 200 bytes, not the page


def test_a_site_that_did_not_answer_keeps_nothing(caplog):
    with caplog.at_level(logging.DEBUG, logger="aiad.news.collector"):
        got = _collect(NSE, collector.FeedError("REFUSED", "the site refused the read (HTTP 403)"))
    assert got["stats"][0]["kind"] == "REFUSED"
    assert not [r for r in caplog.records if r.getMessage().startswith("news_feed_answer_not_a_feed")]


def test_sebi_dates_an_article_with_no_time_and_doubles_its_link():
    # the shapes of https://www.sebi.gov.in/sebirss.xml as read on 10 Dec 2026 (synthetic title and file name)
    body = (b"<rss version='2.0'><channel><title>SEBI</title><item><title>Extension of a compliance timeline</title>"
            b"<link>https://www.sebi.gov.in/https://www.sebi.gov.in/sebi_data/commondocs/a_p.pdf</link>"
            b"<pubDate>09 Dec, 2026 +0530</pubDate></item></channel></rss>")
    story = collector.parse_feed(WIRE, body, [])[0]
    assert story["publishedAt"] == "2026-12-08T18:30:00+00:00"          # old: "" (undated)
    assert story["link"] == "https://www.sebi.gov.in/sebi_data/commondocs/a_p.pdf"
    assert collector.published_iso("Wed, 09 Dec 2026 10:00:00 +0530") == "2026-12-09T04:30:00+00:00"
    assert collector.published_iso("2026-12-09T04:30:00Z") == "2026-12-09T04:30:00+00:00"
    assert collector.published_iso("yesterday, late") == "" and collector.published_iso("") == ""
