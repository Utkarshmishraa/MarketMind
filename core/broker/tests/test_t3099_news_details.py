"""T-3099: /news carries each story's reports, whether any text beyond the headline exists and its real publisher, and passes
the page's filters to the AI app; the old store's fallback honours the same filters before it cuts the page."""
from datetime import datetime, timedelta, timezone

import pytest

from src.dto.news_dto import NewsListResponse
from src.services import ai_gateway, market_feed, news_reader
from tests.news_store_fixture import write_rows

STORY = {"dedup_key": "a" * 32, "source_id": "google-in-001", "url": "https://x.test/a", "title": "Dhoot declared bankrupt",
         "publisher": "Moneycontrol.com", "published_at": "2026-11-06T08:00:00+00:00", "first_reported_at": "2026-11-06T06:00:00+00:00",
         "ingested_at": "2026-11-06T08:10:00+00:00", "region": "IN", "symbols": ["SBIN"], "summary": "", "detail": "HEADLINE_ONLY",
         "report_count": 2, "reports": [
             {"dedup_key": "a" * 32, "title": "Dhoot declared bankrupt", "publisher": "Moneycontrol.com", "url": "https://x.test/a",
              "published_at": "2026-11-06T08:00:00+00:00", "summary": ""},
             {"dedup_key": "b" * 32, "title": "Dhoot bankrupt over dues", "publisher": "BW", "url": None, "published_at": None, "summary": "The order."}],
         "provenance": {"sources": ["Moneycontrol.com", "BW"], "display_sources": ["Google India Feed 016", "Moneycontrol.com", "BW"], "source_count": 2}}


@pytest.fixture(autouse=True)
def _fresh():
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()
    yield
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()


def test_a_story_keeps_its_publisher_detail_and_every_report():
    item = news_reader.to_legacy_item(STORY)
    assert item["publisher"] == "Moneycontrol.com"   # the row said "Google India Feed 005": the last name of a joined list
    assert item["detail"] == "HEADLINE_ONLY" and item["firstReportedAt"] == STORY["first_reported_at"]
    assert item["description"] == ""   # never a made-up sentence where the feed gave nothing
    assert item["reportCount"] == 2
    assert [r["publisher"] for r in item["reports"]] == ["Moneycontrol.com", "BW"]
    assert item["reports"][1] == {"id": "b" * 32, "title": "Dhoot bankrupt over dues", "publisher": "BW", "url": None,
                                  "publishedAt": "", "summary": "The order."}


def test_the_response_model_keeps_what_the_page_needs():
    page = {"items": [{**news_reader.to_legacy_item(STORY)}], "total": 1, "reportsTotal": 2, "hiddenNotNews": 7,
            "page": {"offset": 0, "limit": 1, "returned": 1, "hasMore": False, "nextOffset": None},
            "marketMood": {"bias": "balanced", "topFactors": []},
            "ingestion": {"sourceCount": 1, "totalRawFetched": 1, "dedupeMode": "x", "errors": []}, "fetchedAt": None}
    body = NewsListResponse.model_validate(page).model_dump()
    assert (body["reportsTotal"], body["hiddenNotNews"]) == (2, 7)
    assert body["items"][0]["reports"][1]["summary"] == "The order." and body["items"][0]["publisher"] == "Moneycontrol.com"


def test_the_filters_and_more_time_for_a_long_window_reach_the_ai_app(monkeypatch):
    seen = []

    class Answer:
        status_code = 200

        @staticmethod
        def json():
            return {"schema_version": "aiad.news.v1", "status": "OK", "items": [], "total": 0,
                    "reports_total": 3, "hidden_not_news": 2,
                    "page": {"offset": 0, "limit": 60, "returned": 0, "hasMore": False, "nextOffset": None}}

    def request(method, path, params=None, timeout=None):
        seen.append((params, timeout))
        return Answer()

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    body = news_reader.list_news("WORLD", False, True, 1, 0, 60, False, window_hours=72, linked_only=True, about="SBIN,NIFTY 50")
    assert (body["reportsTotal"], body["hiddenNotNews"]) == (3, 2)
    assert seen[0][0]["region"] == "WORLD" and seen[0][0]["linked_only"] == "true" and seen[0][0]["about"] == "SBIN,NIFTY 50"
    assert seen[0][1] == news_reader._timeout()
    news_reader.list_news("IN", False, True, 1, 0, 60, False, window_hours=720)
    assert seen[1][1] == news_reader.LONG_WINDOW_TIMEOUT_SECONDS


def test_the_old_store_honours_the_filters_before_it_cuts_the_page(monkeypatch, tmp_path):
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("MARKETMIND_ROLE", "live")
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}, "fetched_at": None})
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()

    def row(i, region, tickers, title):
        return {"id": f"old-{i}", "title": title, "description": "x", "source": "Mint", "url": None, "publishedAt": published,
                "signal": "INFORMATION", "confidence": None, "tickers": tickers, "region": region, "marketCapBucket": "LARGE",
                "sectors": ["Macro"], "macroFactors": [], "rankScore": 1.0, "whyThisCall": "x",
                "verification": {"verified": False, "sources": ["Mint"], "sourceCount": 1, "clusterSize": 1},
                "aiPreview": {"model": "NOT_RUN", "runId": "", "keyTakeaways": []}}

    write_rows(db_path, [row(1, "GLOBAL", [], "Fed story"), row(2, "IN", ["SBIN"], "SBI story"), row(3, "IN", [], "Rupee story")])
    read = lambda **kw: news_reader.list_news(kw.pop("region", "ALL"), False, True, 1, 0, 60, False, **kw)
    assert [i["title"] for i in read(region="WORLD")["items"]] == ["Fed story"]
    assert [i["title"] for i in read(linked_only=True)["items"]] == ["SBI story"]
    only = read(about="SBIN")
    assert [i["title"] for i in only["items"]] == ["SBI story"] and only["total"] == 1 and only["freshness"]["status"] == "STALE"


def test_t3268_the_news_page_first_read_is_two_pages_in_one(monkeypatch):
    """T-3268: the News page read its list twice on load (offset 0 and 60); the route now lets one read carry 120 stories
    (news_reader pages the AI service itself), still 200 for a read about named symbols."""
    from src.controllers import knowledge_controller
    from src.services import news_briefing

    asked = []

    class Facade:
        def list_news(self, **kw):
            asked.append(kw["limit"])
            return {"items": []}

    monkeypatch.setattr(knowledge_controller, "_facade", lambda: Facade())
    monkeypatch.setattr(news_briefing, "push_watch_soon", lambda: None)
    monkeypatch.setattr(knowledge_controller, "_valid_news_payload", lambda payload: payload)   # the limit only
    base = dict(region="IN", large_only=False, include_us_macro=False, min_sources=1, offset=0, window_hours=72, linked_only=False)
    for limit, about in ((120, ""), (500, ""), (500, "SBIN")):
        knowledge_controller.news(limit=limit, about=about, **base)
    assert asked == [120, 120, 200]
