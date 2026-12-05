"""T-4067 (owner decision 19 Nov 2026: read BSE's corporate announcements feed as a personal feed reader, owner-only
display, title and link only, knowing BSE's Terms of Use forbid automated collection without written consent).

The BSE answers are a RECORDED sample: 21 real items of https://www.bseindia.com/data/xml/announcements.aspx as read once
on 19 Nov 2026 16:53 IST (fixtures/news/bse_announcements_2026-11-19.xml: the feed's own channel header and items,
8,799 of them that day, cut to 21). NSE's side of a filing is SIMULATED in the shape NSE's feed gives (title = company,
description = the filer's text + ' |SUBJECT: <category>'), because only BSE was read for this ticket. Mocked HTTP and a
fixed clock: no network."""
from __future__ import annotations

import email.message
import gzip
import io
import os
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.news import collector, filing_match, job, official, sources, store
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate
from aiad.news.source_list import OFFICIAL_SOURCES
from tests.test_news_contract_and_job import news_env  # noqa: F401 (fixture)

SAMPLE = Path(__file__).parent / "fixtures" / "news" / "bse_announcements_2026-11-19.xml"
BSE = next(s for s in OFFICIAL_SOURCES if s["id"] == "bse-announcements")
NSE = next(s for s in OFFICIAL_SOURCES if s["id"] == "nse-announcements")
T0 = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)   # 17:30 IST, after the close
NAMES = [("atul", "ATUL"), ("quess corp", "QUESS"), ("godrej consumer products", "GODREJCP"), ("coal india", "COALINDIA"),
         ("bosch", "BOSCHLTD"), ("jsw steel", "JSWSTEEL"), ("aditya birla capital", "ABCAPITAL"),
         ("sbi cards and payment services", "SBICARD"), ("infosys", "INFY"), ("reliance industries", "RELIANCE")]
PDF = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    official._WATERMARK.clear()
    collector._VALIDATORS.clear()
    monkeypatch.setattr(sources, "keyword_ticker_map", lambda: NAMES)
    monkeypatch.setattr(sources, "ambiguous_names", lambda: [])


def _bse(*items: tuple[str, str, str, str]) -> bytes:
    """BSE's feed in its own shape: (company with scripcode, link, description, pubDate)."""
    body = "".join(f"<item><title>{t}</title><link>{l}</link><scripcode>1</scripcode><description>{d}</description>"
                   f"<pubDate>{p}</pubDate></item>" for t, l, d, p in items)
    return ('<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>BSE - Latest Corporate Announcements'
            f"</title><link>https://www.bseindia.com/corporates/ann.html</link>{body}</channel></rss>").encode()


def _nse(*items: tuple[str, str, str, str]) -> bytes:
    """NSE's feed in its shape (SIMULATED): (company, link, the filer's text, SUBJECT category, pubDate)."""
    body = "".join(f"<item><title>{t}</title><link>{l}</link><description>{d} |SUBJECT: {s}</description>"
                   f"<pubDate>{p}</pubDate></item>" for t, l, d, s, p in items)
    return f'<rss version="2.0"><channel><title>NSE</title>{body}</channel></rss>'.encode()


# ---- the registry carries the owner's decision ----

def test_the_source_is_on_by_the_owners_decision_and_says_so_with_its_date():
    assert BSE["state"] == "ENABLED" and official.enabled().count(BSE) == 1
    decision = BSE["owner_decision"]
    assert decision["date"] == "2026-11-19" and decision["ticket"] == "T-4067"
    assert "Terms of Use forbid automated collection" in decision["decision"]
    assert BSE["licence"]["status"] == "OWNER_DECISION" and BSE["licence"]["content"] == "METADATA_AND_LINK"
    assert BSE["owner_only"] is True and BSE["redistribution"].startswith("NONE")
    assert "OWNER DECISION 19 Nov 2026" in Path(official.__file__).with_name("source_list.py").read_text(encoding="utf-8")


def test_the_reader_is_polite_one_read_per_15_minutes_with_an_honest_client_name():
    assert BSE["cadence_seconds"] == 900 and BSE["ask_once"] is True and BSE["timeout_seconds"] >= 30
    assert "MarketMind" in BSE["user_agent"] and "personal" in BSE["user_agent"]
    assert official.due({"bse-announcements": (T0 - timedelta(minutes=10)).isoformat()}, T0).count(BSE) == 0
    assert BSE in official.due({"bse-announcements": (T0 - timedelta(minutes=16)).isoformat()}, T0)
    assert BSE in official.due({}, T0)


# ---- the recorded answer ----

def test_the_recorded_answer_is_read_as_company_subject_time_and_link_only():
    dropped: dict = {}
    items = official.parse_bse(BSE, SAMPLE.read_bytes(), NAMES, dropped)
    by_company = {i["tickers"][0]: i for i in items}
    assert set(by_company) == {"ATUL", "QUESS", "GODREJCP", "COALINDIA", "BOSCHLTD", "JSWSTEEL", "ABCAPITAL", "SBICARD"}
    quess = by_company["QUESS"]
    assert quess["title"] == "Quess Corp Ltd: Improvement in the rating under the Carbon Disclosure Project (CDP) assessment"
    assert quess["link"].startswith(PDF) and quess["link"].endswith(".pdf")
    assert quess["description"] == "Filing: Improvement in the rating under the Carbon Disclosure Project (CDP) assessment"
    assert quess["publishedAt"] == "2026-11-19T11:21:12+00:00" and quess["timePrecision"] == "ASSUMED_IST"   # 16:51:12 IST
    assert quess["source"] == quess["publisher"] == "BSE" and quess["supportingSources"] == ["BSE"]
    assert quess["sourceId"] == "bse-announcements" and quess["official"] is True and quess["licence"] == "METADATA_AND_LINK"
    assert quess["entity"]["status"] == "RESOLVED"
    assert "scripcode" not in str(quess) and "543" not in quess["title"]   # BSE's own code is not carried
    assert by_company["BOSCHLTD"]["topic"]["topic"] == "INVESTOR_MEET"
    assert by_company["COALINDIA"]["topic"]["topic"] == "ORDER_WIN"
    # one filing PDF listed once per security of the issuer (Aditya Birla Capital: 76 lines) is ONE item
    assert len([i for i in items if i["tickers"] == ["ABCAPITAL"]]) == 1 and len([i for i in items if i["tickers"] == ["JSWSTEEL"]]) == 1
    # a micro-cap, a mutual fund line and a company the stock list lacks are counted as dropped, never stored
    assert dropped["bse_not_a_traded_company"] == 7   # Bloom Dekor, Avanti Feeds, Union fund, Insolation, ICICI Life, 2 x M&M Fin
    # the stored text is the filer's one line, never the long description
    assert all(len(i["description"]) <= 300 + len("Filing: ") for i in items)


def test_bse_company_names_lose_the_scrip_code_and_status_marks():
    assert official.bse_company("Bloom Dekor Ltd-$ (526225)") == "Bloom Dekor Ltd"
    assert official.bse_company("Aditya Birla Capital Ltd  (976502)") == "Aditya Birla Capital Ltd"
    assert official.bse_company("BASF India Ltd (500042)") == "BASF India Ltd"
    assert official.bse_company("Union Arbitrage Fund Regular Plan  IDCW Payout (9007995)") == "Union Arbitrage Fund Regular Plan  IDCW Payout".strip()


def test_after_the_first_read_only_what_is_new_is_read_again():
    first = official.parse_bse(BSE, SAMPLE.read_bytes(), NAMES)
    again = official.parse_bse(BSE, SAMPLE.read_bytes(), NAMES)
    assert first and again and len(again) < len(first)
    assert all(i["publishedAt"] >= "2026-11-19T10:21:12" for i in again)   # nothing older than an hour back is read again
    assert {i["articleKey"] for i in again} <= {i["articleKey"] for i in first}   # and each is an alias hit of the first read
    newer = _bse(("Infosys Ltd (500209)", PDF + "n1.pdf", "Outcome of Board Meeting", "19-Nov-2026 17:20:00"))
    [item] = official.parse_bse(BSE, newer, NAMES)
    assert item["tickers"] == ["INFY"] and item["publishedAt"] == "2026-11-19T11:50:00+00:00"


def test_a_page_that_is_not_a_feed_is_a_failure_and_an_empty_feed_is_not():
    with pytest.raises(ValueError, match="BSE returned"):
        official.parse_bse(BSE, b"<html><body>Access Denied</body></html>", NAMES)
    with pytest.raises(ValueError, match="invalid RSS XML"):
        official.parse_bse(BSE, b"<html><body>Access Denied", NAMES)
    with pytest.raises(collector.EmptyFeed):
        official.parse_bse(BSE, _bse(), NAMES)


# ---- the HTTP read ----

class _Answer(io.BytesIO):
    def __init__(self, body: bytes, **headers):
        super().__init__(body)
        self.headers = email.message.Message()
        for k, v in headers.items():
            self.headers[k.replace("_", "-")] = v

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _urlopen(answer, seen: list):
    def urlopen(request, timeout):
        seen.append((request, timeout))
        if isinstance(answer, Exception):
            raise answer
        return answer
    return urlopen


def test_the_reader_names_itself_asks_for_gzip_waits_long_enough_and_unpacks(monkeypatch):
    seen: list = []
    monkeypatch.setattr(collector.urllib.request, "urlopen",
                        _urlopen(_Answer(gzip.compress(SAMPLE.read_bytes()), Content_Encoding="gzip"), seen))
    body = collector._http_fetch(BSE, 4)
    assert body == SAMPLE.read_bytes()
    request, timeout = seen[0]
    assert request.get_header("User-agent") == BSE["user_agent"] and request.get_header("Accept-encoding") == "gzip"
    assert timeout == BSE["timeout_seconds"] and timeout > 4   # sized for the 2.9 MB list, not the 4 s of a small feed


def test_a_conditional_get_is_sent_once_the_site_has_given_a_validator_and_a_304_is_not_a_failure(monkeypatch):
    seen: list = []
    monkeypatch.setattr(collector.urllib.request, "urlopen",
                        _urlopen(_Answer(SAMPLE.read_bytes(), ETag='"v1"', Last_Modified="Thu, 19 Nov 2026 11:23:00 GMT"), seen))
    collector._http_fetch(BSE, 4)
    assert seen[0][0].get_header("If-none-match") is None   # BSE's answer of 19 Nov carried no validator: none to send
    monkeypatch.setattr(collector.urllib.request, "urlopen",
                        _urlopen(urllib.error.HTTPError(BSE["url"], 304, "Not Modified", email.message.Message(), None), seen))
    with pytest.raises(collector.NotModified):
        collector._http_fetch(BSE, 4)
    request = seen[1][0]
    assert request.get_header("If-none-match") == '"v1"' and request.get_header("If-modified-since").startswith("Thu, 19 Nov")


def test_an_answer_over_the_size_limit_is_refused_in_words(monkeypatch):
    monkeypatch.setattr(collector, "MAX_ANSWER_BYTES", 100)
    monkeypatch.setattr(collector.urllib.request, "urlopen", _urlopen(_Answer(b"x" * 500), []))
    with pytest.raises(collector.FeedError, match="larger than"):
        collector._http_fetch(BSE, 4)


# ---- back-off: what a refusal, a rate limit or a 5xx does ----

class Clock:
    def __init__(self):
        self.at, self.slept = T0, []

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)


def _failing(error):
    calls = []

    def fetch(source, _timeout):
        calls.append(source["id"])
        raise error
    return fetch, calls


def test_a_403_holds_the_site_for_hours_and_later_runs_do_not_ask():
    clock = Clock()
    manners = collector.Politeness(now=clock.now, sleep=clock.sleep)
    fetch, calls = _failing(collector.http_error(403))
    with pytest.raises(collector.FeedError) as err:
        collector.fetch_politely(fetch, BSE, 4, manners)
    assert err.value.kind == "REFUSED" and "the site refused the reader (HTTP 403)" in str(err.value)
    assert "not asked again until 21:30 IST" in str(err.value)   # 17:30 + 4 h
    clock.at += timedelta(minutes=15)   # the next run
    with pytest.raises(collector.FeedError) as again:
        collector.fetch_politely(fetch, BSE, 4, manners)
    assert again.value.kind == "ON_HOLD" and calls == ["bse-announcements"] and clock.slept == []   # asked once, never again
    clock.at += timedelta(hours=4)
    with pytest.raises(collector.FeedError) as after:
        collector.fetch_politely(fetch, BSE, 4, manners)
    assert after.value.kind == "REFUSED" and len(calls) == 2   # the hold ended: one more polite ask


def test_a_429_holds_for_at_least_an_hour_or_the_sites_retry_after_if_longer():
    clock = Clock()
    manners = collector.Politeness(now=clock.now, sleep=clock.sleep)
    fetch, _ = _failing(collector.http_error(429, 30.0))
    with pytest.raises(collector.FeedError, match="until 18:30 IST"):
        collector.fetch_politely(fetch, BSE, 4, manners)
    clock.at = T0
    manners.held.clear()
    fetch, _ = _failing(collector.http_error(429, 7200.0))
    with pytest.raises(collector.FeedError, match="until 19:30 IST"):
        collector.fetch_politely(fetch, BSE, 4, manners)


def test_a_5xx_is_asked_once_only_and_the_next_read_is_the_next_quarter_hour():
    clock = Clock()
    manners = collector.Politeness(now=clock.now, sleep=clock.sleep)
    fetch, calls = _failing(collector.http_error(503))
    with pytest.raises(collector.FeedError) as err:
        collector.fetch_politely(fetch, BSE, 4, manners)
    assert err.value.kind == "BUSY" and str(err.value) == "the site was busy (HTTP 503)"
    assert calls == ["bse-announcements"] and clock.slept == [] and not manners.held   # no second ask, no long hold
    other = {**BSE, "id": "x", "ask_once": False, "refused_hold_seconds": None}   # a source without the policy: as before
    fetch2, calls2 = _failing(collector.http_error(503))
    with pytest.raises(collector.FeedError):
        collector.fetch_politely(fetch2, other, 4, manners)
    assert len(calls2) == 2


# ---- one run: what a failing BSE does to the News page ----

@pytest.fixture
def run_env(news_env, monkeypatch):   # noqa: F811
    monkeypatch.setattr(sources, "build_sources", lambda: [])
    monkeypatch.setattr(official, "enabled", lambda: [NSE, BSE])
    answers: dict = {}

    def run(now=T0, **changed):
        answers.update(changed)
        monkeypatch.setattr(collector, "POLITENESS", collector.Politeness(now=lambda: now, sleep=lambda _s: None))
        return job.run_once(fetch=lambda source, _t: _answer(answers[source["id"]]), now=now)
    return run, answers


def _answer(value):
    if isinstance(value, Exception):
        raise value
    return value


def _page(owner: bool, **kw):
    conn = store.connect()
    try:
        return store.page(conn, region="IN", min_sources=1, now=T0 + timedelta(minutes=1), owner=owner, **kw)
    finally:
        conn.close()


BOARD = ("Quess Corp Ltd (539978)", PDF + "q1.pdf", "Outcome of Board Meeting held on today i.e. November 19, 2026.",
         "19-Nov-2026 16:50:48")
NSE_BOARD = ("Quess Corp Limited", "https://nsearchives.nseindia.com/corporate/QUESS_1.pdf",
             "Outcome of Board Meeting held on 19 November 2026", "Outcome of Board Meeting", "19-Nov-2026 16:52:10")


@pytest.mark.parametrize("error, kind", [(collector.http_error(503), "BUSY"), (collector.http_error(403), "REFUSED"),
                                         (collector.http_error(429), "RATE_LIMITED")])
def test_a_failing_bse_never_breaks_the_news_page_the_others_still_arrive(run_env, error, kind):
    run, _ = run_env
    result = run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": error})
    assert result["status"] == "DEGRADED" and result["source_ok"] == 1 and result["source_total"] == 2
    assert [f["source_id"] for f in result["failed"]] == ["bse-announcements"] and result["failed"][0]["kind"] == kind
    page = _page(owner=True)
    assert page["status"] == "OK" and [s["title"] for s in page["items"]] == ["Quess Corp Limited: Outcome of Board Meeting"]
    row = next(s for s in page["ingestion"]["sources"] if s["source_id"] == "bse-announcements")
    assert row["health"] == "FAILING" and row["consecutive_errors"] == 1 and row["last_ok_at"] is None
    assert row["last_error"] and row["owner_only"] is True and row["last_items_at"] is None


def test_the_health_row_keeps_the_last_good_read_through_a_failure_and_a_quiet_quarter(run_env):
    run, _ = run_env
    run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": _bse(BOARD)})
    good = next(s for s in _page(owner=True)["ingestion"]["sources"] if s["source_id"] == "bse-announcements")
    assert good["health"] == "OK" and good["items_last"] == 1 and good["last_items_at"] == good["last_ok_at"] == T0.isoformat()
    later = T0 + timedelta(minutes=15)
    old = ("Quess Corp Ltd (539978)", PDF + "old.pdf", "Outcome of Board Meeting", "19-Nov-2026 14:00:00")
    run(now=later, **{"bse-announcements": _bse(old)})   # nothing new in a good answer: up to date, not EMPTY
    quiet = next(s for s in _page(owner=True)["ingestion"]["sources"] if s["source_id"] == "bse-announcements")
    assert quiet["health"] == "OK" and quiet["last_ok_at"] == later.isoformat() and quiet["last_items_at"] == T0.isoformat()
    run(now=later + timedelta(minutes=15), **{"bse-announcements": collector.http_error(503)})
    failing = next(s for s in _page(owner=True)["ingestion"]["sources"] if s["source_id"] == "bse-announcements")
    assert failing["health"] == "FAILING" and failing["last_ok_at"] == later.isoformat()   # the last good read stays shown


def test_a_304_is_a_good_read_with_nothing_new(run_env):
    run, _ = run_env
    run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": _bse(BOARD)})
    result = run(now=T0 + timedelta(minutes=15), **{"bse-announcements": collector.NotModified()})
    assert result["status"] == "OK" and result["failed"] == []
    row = next(s for s in _page(owner=True)["ingestion"]["sources"] if s["source_id"] == "bse-announcements")
    assert row["health"] == "OK" and row["last_items_at"] == T0.isoformat()


# ---- one card for one filing, both sources named ----

def _titles(page):
    return sorted(s["title"] for s in page["items"])


def test_a_filing_on_both_exchanges_is_one_card_naming_both_sources(run_env):
    run, _ = run_env
    result = run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": _bse(BOARD)})
    assert result["filing_twins"] == 1 and result["stored"] == 2
    [card] = _page(owner=True)["items"]
    assert card["provenance"]["display_sources"] == ["NSE corporate announcements", "BSE"]
    assert card["provenance"]["source_count"] == 2 and card["provenance"]["feed_ids"] == ["nse-announcements", "bse-announcements"]
    assert card["source_id"] == "nse-announcements" and card["url"] == NSE_BOARD[1]   # the first seen stays the text and link
    again = run(now=T0 + timedelta(minutes=15))   # the same answers again: nothing is stored twice
    assert again["new"] == 0 and len(_page(owner=True)["items"]) == 1


def test_bse_seen_first_then_nse_is_still_one_card_and_the_public_source_gives_the_text(run_env):
    run, answers = run_env
    run(**{"nse-announcements": _nse(("Atul Limited", "https://nsearchives.nseindia.com/c/x.pdf", "Other", "Bagging/Receiving of orders/contracts", "19-Nov-2026 10:00:00")),
           "bse-announcements": _bse(BOARD)})
    answers["nse-announcements"] = _nse(NSE_BOARD)
    run(now=T0 + timedelta(minutes=15))
    cards = _page(owner=True)["items"]
    quess = next(c for c in cards if c["symbols"] == ["QUESS"])
    assert quess["provenance"]["display_sources"] == ["BSE", "NSE corporate announcements"] and quess["source_id"] == "nse-announcements"
    assert quess["url"] == NSE_BOARD[1] and "bseindia" not in quess["url"]   # BSE's link never becomes a viewer's link
    assert len([c for c in cards if c["symbols"] == ["QUESS"]]) == 1


def test_two_filings_of_one_exchange_stay_two_cards_and_each_pairs_with_one_of_the_other(run_env):
    run, _ = run_env
    nse = _nse(("Coal India Limited", "https://nsearchives.nseindia.com/c/1.pdf", "Order for magnet", "Bagging/Receiving of orders/contracts", "19-Nov-2026 11:00:00"),
               ("Coal India Limited", "https://nsearchives.nseindia.com/c/2.pdf", "Order for coal handling", "Bagging/Receiving of orders/contracts", "19-Nov-2026 12:00:00"))
    bse = _bse(("Coal India Ltd (533278)", PDF + "c1.pdf", "Bagging/Receiving of orders/Contracts- magnet", "19-Nov-2026 11:02:00"),
               ("Coal India Ltd (533278)", PDF + "c2.pdf", "Bagging/Receiving of orders/Contracts- coal handling", "19-Nov-2026 12:03:00"))
    result = run(**{"nse-announcements": nse, "bse-announcements": bse})
    assert result["filing_twins"] == 2
    cards = _page(owner=True)["items"]
    assert len(cards) == 2 and all(c["provenance"]["source_count"] == 2 for c in cards)


@pytest.mark.parametrize("nse, bse, why", [
    (("Quess Corp Limited", "https://n/1.pdf", "Intimation of Board Meeting on 25 November 2026", "Board Meeting Intimation", "19-Nov-2026 16:52:10"),
     BOARD, "an intimation is not the outcome"),
    (("Quess Corp Limited", "https://n/1.pdf", "Outcome of Board Meeting held on 19 November 2026", "Outcome of Board Meeting", "18-Nov-2026 16:52:10"),
     BOARD, "another day"),
    (("Atul Limited", "https://n/1.pdf", "Outcome of Board Meeting held on 19 November 2026", "Outcome of Board Meeting", "19-Nov-2026 16:52:10"),
     BOARD, "another company"),
])
def test_filings_that_are_not_the_same_stay_apart(run_env, nse, bse, why):
    run, _ = run_env
    result = run(**{"nse-announcements": _nse(nse), "bse-announcements": _bse(bse)})
    assert result["filing_twins"] == 0, why
    assert len(_page(owner=True)["items"]) == 2, why


def test_the_match_rule_in_words():
    ok = filing_match.similar
    assert ok(filing_match.words("Outcome of Board Meeting held on today i.e. November 19, 2026."),
              filing_match.words("Outcome of Board Meeting"))
    assert not ok(filing_match.words("Intimation of Board Meeting"), filing_match.words("Outcome of Board Meeting"))
    assert not ok(filing_match.words("Letter attached"), filing_match.words("Updates"))
    assert filing_match.day_of("2026-11-19T18:40:00+00:00") == "2026-11-20"   # IST day, not UTC


# ---- owner only on screen ----

def test_a_viewer_gets_no_bse_story_no_bse_name_and_no_bse_health_row(run_env):
    run, _ = run_env
    lone = ("Godrej Consumer Products Ltd (532424)", PDF + "g1.pdf", "Bagging/Receiving of orders/Contracts- export", "19-Nov-2026 15:00:00")
    run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": _bse(BOARD, lone)})
    owner, public = _page(owner=True), _page(owner=False)
    assert _titles(owner) == ["Godrej Consumer Products Ltd: Bagging/Receiving of orders/Contracts- export",
                              "Quess Corp Limited: Outcome of Board Meeting"]
    assert _titles(public) == ["Quess Corp Limited: Outcome of Board Meeting"]   # the BSE-only filing is not served
    [card] = public["items"]
    assert card["provenance"]["display_sources"] == ["NSE corporate announcements"] and card["provenance"]["source_count"] == 1
    assert card["provenance"]["feed_ids"] == ["nse-announcements"] and [r["publisher"] for r in card["reports"]] == [card["publisher"]]
    assert "BSE" not in str(card["provenance"]) and "bseindia" not in str(card)
    assert "bse-announcements" in {s["source_id"] for s in owner["ingestion"]["sources"]}
    assert "bse-announcements" not in {s["source_id"] for s in public["ingestion"]["sources"]}
    assert public["total"] == 1 and owner["total"] == 2


def test_one_story_read_by_key_follows_the_same_rule(run_env):
    run, _ = run_env
    run(**{"nse-announcements": _nse(NSE_BOARD), "bse-announcements": _bse(BOARD)})
    conn = store.connect()
    try:
        key = conn.execute("SELECT dedup_key FROM news_items").fetchone()[0]
        assert "BSE" in store.get(conn, key, owner=True)["provenance"]["display_sources"]
        assert "BSE" not in store.get(conn, key)["provenance"]["display_sources"]   # the default is the public read
    finally:
        conn.close()


def test_the_ai_routes_default_to_the_public_read(api_client, monkeypatch):
    page = store.page

    def page_at_fixture_time(conn, **kwargs):
        return page(conn, now=T0, **kwargs)

    monkeypatch.setattr(store, "page", page_at_fixture_time)
    client, headers, key = api_client
    public = client.get("/v1/news", params={"region": "IN"}, headers=headers).json()
    owner = client.get("/v1/news", params={"region": "IN", "owner": "true"}, headers=headers).json()
    assert [i["source_id"] for i in public["items"]] == [] and [i["source_id"] for i in owner["items"]] == ["bse-announcements"]
    assert client.get(f"/v1/news/items/{key}", headers=headers).status_code == 404
    assert client.get(f"/v1/news/items/{key}", params={"owner": "true"}, headers=headers).status_code == 200


@pytest.fixture
def api_client(tmp_path, run_env):
    run, _ = run_env
    run(**{"nse-announcements": _nse(), "bse-announcements": _bse(BOARD)})
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    conn = store.connect()
    key = conn.execute("SELECT dedup_key FROM news_items").fetchone()[0]
    conn.close()
    return (TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766"),
            {"Authorization": f"Bearer {token}"}, key)


# ---- a 3,000-item read must not take minutes ----

def _scan_by_every_name(body, keyword_map):
    """The name rule as it was before T-4067: every name of the map searched in turn (the reference answer)."""
    import re
    n = collector._normalize(collector.mask_exchange_mentions(body))
    taken, found, others = [], [], []
    for needle, ticker in sorted(keyword_map, key=lambda kv: len(kv[0]), reverse=True):
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", n):
            if any(m.start() < end and start < m.end() for start, end in taken):
                continue
            taken.append((m.start(), m.end()))
            if not ticker or collector._named_elsewhere(needle, n):
                others.append(needle)
            elif not collector._OTHER_ENTITY.match(n, m.end()):
                found.append((m.start(), ticker, needle))
    return sorted(found), others


@pytest.mark.parametrize("text", [
    "Tech Mahindra Ltd: Outcome of Board Meeting", "Mahindra & Mahindra Ltd: order", "SBI Securities Ltd: Updates",
    "Quess Corp Ltd: tie-up with Infosys and Reliance Industries", "NSE/BSE listed Atul Ltd", "Bosch Ltd", "nothing named", "",
    "Aditya Birla Capital Ltd: Aditya Birla Capital Limited has informed about SBI Cards and Payment Services",
])
def test_the_name_rule_gives_the_same_answer_when_it_searches_only_the_names_the_text_contains(text):
    names = NAMES + [("tech mahindra", "TECHM"), ("mahindra", "M&M"), ("mahindra & mahindra", "M&M"), ("sbi", "SBIN"),
                     ("sbi securities", ""), ("nse", ""), ("bse", "BSE")] + [(f"company number {i}", f"S{i}") for i in range(600)]
    assert collector._scan(text, names) == _scan_by_every_name(text, names)


# ---- what the rest of the app never gets from BSE ----

def test_the_shared_rag_store_and_the_company_research_intake_never_get_a_bse_only_story(run_env):
    from aiad.news import extract
    run, _ = run_env
    atul = ("Atul Limited", "https://nsearchives.nseindia.com/c/a.pdf", "Order for export", "Bagging/Receiving of orders/contracts",
            "19-Nov-2026 15:00:00")
    result = run(**{"nse-announcements": _nse(atul), "bse-announcements": _bse(BOARD)})
    assert result["stored"] == 2 and result["indexed"] == 2   # both handled ...
    import sqlite3
    kconn = sqlite3.connect(os.environ["AI_KNOWLEDGE_DB"])
    try:
        rag = [r[0] for r in kconn.execute("SELECT title FROM rag_documents WHERE source_type = 'news'")]
    finally:
        kconn.close()
    assert rag == ["Atul Limited: Bagging/Receiving of orders/contracts"]   # ... and only the NSE story is in the shared RAG store
    conn = store.connect()
    try:
        assert conn.execute("SELECT COUNT(1) FROM news_items WHERE rag_indexed = 0").fetchone()[0] == 0   # and not retried
        assert [i["source_id"] for i in extract.filings_for(conn, "ATUL", now=T0)["items"]] == ["nse-announcements"]
        assert extract.filings_for(conn, "QUESS", now=T0)["items"] == []   # the intake would fetch BSE's PDF from it
    finally:
        conn.close()
