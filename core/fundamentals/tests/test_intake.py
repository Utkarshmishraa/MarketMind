"""Filing intake on mocked HTTP (no live network): robots obeyed, the daily request cap enforced and persisted, a
refusal disables the source, dedupe by URL and by content, publish time kept apart from retrieval time, PDF text."""
from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from fundamentals import intake as ik
from fundamentals.records import DocKind
from fundamentals.store import Store
from fundamentals.tests.pdf_fixture import make_pdf

NOW = datetime(2026, 11, 16, 13, 0, tzinfo=UTC)   # 18:30 IST, after the close
ORDER_PDF = make_pdf("Bharat Electronics Limited\nhas received orders worth Rs 569 crore\nfrom the Ministry of Defence.")


def _sources(**over):
    base = {sid: ik.SourceConfig(sid, True, 10, 2.0, pub) for sid, pub in
            (("company_ir", "Company"), ("bse_announcements", "BSE"), ("ai_filings", "NSE"))}
    for sid, cfg in over.items():
        base[sid] = cfg
    return base


class Site:
    def __init__(self, pages: dict[str, tuple[int, bytes, str]], robots: str = "User-agent: *\nAllow: /\n"):
        self.pages, self.robots, self.calls = pages, robots, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        assert "MarketMind-research" in request.headers["user-agent"]
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=self.robots)
        status, body, ctype = self.pages.get(url, (404, b"", "text/plain"))
        return httpx.Response(status, content=body, headers={"content-type": ctype})


def _fetcher(store, site, **sources):
    slept = []
    f = ik.PoliteFetcher(store, _sources(**sources), transport=httpx.MockTransport(site), now=lambda: NOW,
                         sleep=slept.append)
    return f, slept


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "f.sqlite3")


def _item(url, published_at=None):
    return ik.ListedFiling(url, "Bagging of orders", "company_ir", "Bharat Electronics", published_at,
                           DocKind.ORDER_ANNOUNCEMENT)


def test_pdf_text_and_provenance_publish_vs_retrieved(store):
    url = "https://ir.example.com/orders/a.pdf"
    site = Site({url: (200, ORDER_PDF, "application/pdf")})
    fetcher, _ = _fetcher(store, site)
    published = datetime(2026, 11, 14, 9, 12, tzinfo=UTC)
    got = ik.intake(fetcher, store, None, _item(url, published))
    assert got.status == "NEW" and "569 crore" in got.text
    doc = store.find_document(url=url)
    assert doc["published_at"].startswith("2026-11-14T09:12") and doc["retrieved_at"].startswith("2026-11-16T13:00")
    assert doc["pages"] == 1 and len(doc["sha256"]) == 64 and doc["bytes"] == len(ORDER_PDF)
    unknown = "https://ir.example.com/orders/b.pdf"
    site.pages[unknown] = (200, make_pdf("another filing"), "application/pdf")
    ik.intake(fetcher, store, None, _item(unknown, None))
    assert store.find_document(url=unknown)["published_at"] is None   # unknown stays unknown, never the fetch time


def test_duplicates_are_not_fetched_or_stored_twice(store):
    a, b = "https://ir.example.com/a.pdf", "https://ir.example.com/copy-of-a.pdf"
    site = Site({a: (200, ORDER_PDF, "application/pdf"), b: (200, ORDER_PDF, "application/pdf")})
    fetcher, _ = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(a)).status == "NEW"
    calls = len(site.calls)
    assert ik.intake(fetcher, store, None, _item(a)).status == "ALREADY_STORED" and len(site.calls) == calls
    assert ik.intake(fetcher, store, None, _item(b)).status == "DUPLICATE_CONTENT"
    assert len(store.documents()) == 1


def test_robots_disallow_is_obeyed(store):
    url = "https://ir.example.com/private/a.pdf"
    site = Site({url: (200, ORDER_PDF, "application/pdf")}, robots="User-agent: *\nDisallow: /private/\n")
    fetcher, _ = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(url)).status == "REFUSED_ROBOTS_DISALLOW"
    assert url not in site.calls


def test_request_cap_is_enforced_across_runs(store):
    urls = [f"https://ir.example.com/{i}.pdf" for i in range(5)]
    site = Site({u: (200, make_pdf(f"filing {i}"), "application/pdf") for i, u in enumerate(urls)})
    capped = ik.SourceConfig("company_ir", True, 3, 0.0, "Company")
    fetcher, _ = _fetcher(store, site, company_ir=capped)
    statuses = [ik.intake(fetcher, store, None, _item(u)).status for u in urls[:3]]
    assert statuses == ["NEW", "NEW", "REFUSED_CAP_REACHED"]          # robots.txt + 2 documents = 3 requests
    again, _ = _fetcher(store, site, company_ir=capped)                  # a re-run the same day
    assert ik.intake(again, store, None, _item(urls[3])).status == "REFUSED_CAP_REACHED"
    assert len(site.calls) == 3 and store.requests_today("company_ir", "2026-11-16") == 3


def test_a_refusal_disables_the_source_until_the_owner_enables_it(store):
    blocked, later = "https://ir.example.com/a.pdf", "https://ir.example.com/b.pdf"
    site = Site({blocked: (403, b"Forbidden", "text/html"), later: (200, ORDER_PDF, "application/pdf")})
    fetcher, _ = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(blocked)).status == "REFUSED_BLOCKED"
    assert store.source_state("company_ir")["state"] == "DISABLED"
    calls = len(site.calls)
    assert ik.intake(fetcher, store, None, _item(later)).status == "REFUSED_DISABLED" and len(site.calls) == calls
    store.enable_source("company_ir")
    assert ik.intake(fetcher, store, None, _item(later)).status == "NEW"


def test_a_challenge_page_disables_the_source(store):
    url = "https://ir.example.com/a.pdf"
    site = Site({url: (200, b"<html><form><input type='password'></form> please sign in</html>", "text/html")})
    fetcher, _ = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(url)).status == "REFUSED_BLOCKED"
    assert "challenge" in store.source_state("company_ir")["reason"]


def test_a_switched_off_source_sends_nothing(store):
    site = Site({})
    fetcher, _ = _fetcher(store, site, company_ir=ik.SourceConfig("company_ir", False, 10, 1.0, "Company"))
    assert ik.intake(fetcher, store, None, _item("https://ir.example.com/a.pdf")).status == "REFUSED_SWITCHED_OFF"
    assert site.calls == []


def test_pace_between_requests_to_one_host(store):
    urls = [f"https://ir.example.com/{i}.pdf" for i in range(3)]
    site = Site({u: (200, make_pdf(f"f {i}"), "application/pdf") for i, u in enumerate(urls)})
    fetcher, slept = _fetcher(store, site)
    for u in urls:
        ik.intake(fetcher, store, None, _item(u))
    assert len(slept) == 3 and all(0 < s <= 2.0 for s in slept)   # robots + 3 documents: 3 waits


def test_company_ir_page_lists_pdf_links_without_inventing_a_time(store):
    page = "https://ir.example.com/investors"
    html = (b"<html><script>var x='<a href=/evil.pdf>'</script><a href='/q2-results.pdf'>Q2 FY27 results</a>"
            b"<a href='https://ir.example.com/order-win.pdf'>Order win: Rs 500 crore</a><a href='/about'>About</a></html>")
    fetcher, _ = _fetcher(store, Site({page: (200, html, "text/html")}))
    items = ik.list_company_ir(fetcher, page, "Example Ltd")
    assert [(i.url, i.kind) for i in items] == [("https://ir.example.com/q2-results.pdf", DocKind.RESULT),
                                                ("https://ir.example.com/order-win.pdf", DocKind.ORDER_ANNOUNCEMENT)]
    assert all(i.published_at is None for i in items)


class Flaky(Site):
    """The page answers the given statuses in turn, then 200 with its body."""

    def __init__(self, url, statuses, body=ORDER_PDF, ctype="application/pdf", robots_status=200):
        super().__init__({url: (200, body, ctype)})
        self.statuses, self.robots_status = list(statuses), robots_status

    def __call__(self, request):
        if str(request.url).endswith("/robots.txt") and self.robots_status != 200:
            self.calls.append(str(request.url))
            return httpx.Response(self.robots_status, text="down")
        if not str(request.url).endswith("/robots.txt") and self.statuses:
            self.calls.append(str(request.url))
            return httpx.Response(self.statuses.pop(0), text="busy", headers={"content-type": "text/html"})
        return super().__call__(request)


def test_a_5xx_is_asked_once_more_and_then_a_named_problem_never_an_empty_result(store):
    """T-4067: a 503 used to read as "no filings" (list_bse gave [], intake said HTTP_503) with no name and no retry."""
    url = "https://ir.example.com/a.pdf"
    site = Flaky(url, [503, 503])
    fetcher, slept = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(url)).status == "REFUSED_SERVER_ERROR"
    assert max(slept) >= ik.SERVER_RETRY_PAUSE_SECONDS            # the one more ask came after a pause
    assert site.calls.count(url) == 2                             # asked twice, not in a loop
    assert store.source_state("company_ir") is None               # a busy site is not a refusal: the source stays on
    assert store.requests_today("company_ir", "2026-11-16") == 3  # robots.txt + both asks, against the daily cap
    assert ik.intake(fetcher, store, None, _item(url)).status == "NEW"   # the next run asks again and gets it


def test_a_5xx_that_clears_on_the_second_ask_is_an_ordinary_read(store):
    url = "https://ir.example.com/a.pdf"
    fetcher, _ = _fetcher(store, Flaky(url, [502]))
    assert ik.intake(fetcher, store, None, _item(url)).status == "NEW"


def test_the_bse_list_raises_the_named_problem_on_5xx_so_the_job_counts_it_as_refused(store):
    url = ik.BSE_LIST.format(code="500049", start="20261016", end="20261116")
    fetcher, _ = _fetcher(store, Flaky(url, [503, 503], body=b"{}", ctype="application/json"))
    with pytest.raises(ik.FetchRefused) as err:
        ik.list_bse(fetcher, "500049", days=30)
    assert err.value.reason == "SERVER_ERROR" and "HTTP 503" in str(err.value) and "also when asked again" in str(err.value)


def test_an_unreachable_robots_file_means_do_not_crawl_in_words(store):
    url = "https://ir.example.com/a.pdf"
    site = Flaky(url, [], robots_status=503)
    fetcher, _ = _fetcher(store, site)
    assert ik.intake(fetcher, store, None, _item(url)).status == "REFUSED_SERVER_ERROR"
    assert url not in site.calls                                  # the document itself was never asked for


def test_bse_listing_fixture():
    body = json.dumps({"Table": [
        {"NEWSSUB": "Bharat Electronics Ltd - 500049 - Announcement under Regulation 30 - Order Receipt",
         "NEWS_DT": "2026-11-14T18:30:12.25", "ATTACHMENTNAME": "abc123.pdf", "CATEGORYNAME": "Company Update"},
        {"NEWSSUB": "no attachment", "NEWS_DT": "2026-11-14T10:00:00", "ATTACHMENTNAME": ""},
        {"NEWSSUB": "path trick", "NEWS_DT": "2026-11-14T10:00:00", "ATTACHMENTNAME": "../x.pdf"}]}).encode()
    items = ik.parse_bse(body)
    assert len(items) == 1 and items[0].url.endswith("/AttachLive/abc123.pdf")
    assert items[0].kind == DocKind.ORDER_ANNOUNCEMENT and items[0].published_at.utcoffset().total_seconds() == 19800
    assert items[0].notes == ["publish time had no zone: read as IST"]
    assert ik.parse_bse(b"not json") == []
