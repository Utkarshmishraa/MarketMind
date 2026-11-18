"""T-848: every NSE download failed with "DecodingError after N attempt(s)" (16 Oct 2026, scheduler logs).

Root cause: since T-450 (9 Oct) PoliteHttp._request streams the body (iter_bytes, which DECOMPRESSES it) and rebuilt an
httpx.Response with the server's own `Content-Encoding: gzip` header; httpx then gunzipped the plain bytes again and
raised httpx.DecodingError on every gzip'd HTTP 200. NSE serves its JSON gzip'd (read 17 Oct 2026 00:16Z:
https://www.nseindia.com/api/event-calendar?index=equities and /api/corporate-board-meetings?index=equities, HTTP 200,
Content-Encoding gzip; see fixtures/t848_nse_corporate_events.json). The handler below mimics that edge with a real
gzip body; on the old code each test fails with SourceUnavailable("DecodingError after N attempt(s)"). No network.
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from market_events import service, sources as src
from market_events.repository import EventStore

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "t848_nse_corporate_events.json").read_text(encoding="utf-8"))
FETCHED = datetime(2026, 10, 17, 0, 16, tzinfo=timezone.utc)
HOME = "https://www.nseindia.com/"
EVENT_URL = FIXTURE["_source"]["event_calendar_url"]
BOARD_URL = FIXTURE["_source"]["board_meetings_url"]
BAN_URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"


def gz(body: bytes, ctype: str) -> httpx.Response:
    return httpx.Response(200, content=gzip.compress(body),
                          headers={"content-type": ctype, "content-encoding": "gzip"})


def nse_edge(seen: list[str], *, corrupt: bool = False):
    """NSE as read on 17 Oct 2026: home page 403 + cookie (uncompressed HTML), the APIs HTTP 200 gzip'd JSON."""
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/":
            return httpx.Response(403, headers={"set-cookie": "AKA_A2=A; Path=/", "content-type": "text/html"})
        if request.url.path == "/api/event-calendar":
            if corrupt:   # says gzip but is not: a genuinely undecodable body must stay UNAVAILABLE with the reason
                return httpx.Response(200, content=b"not gzip", headers={"content-encoding": "gzip"})
            return gz(json.dumps(FIXTURE["event_calendar"]).encode(), "application/json; charset=utf-8")
        if request.url.path == "/api/corporate-board-meetings":
            return gz(json.dumps(FIXTURE["board_meetings"]).encode(), "application/json; charset=utf-8")
        if request.url.path == "/content/fo/fo_secban.csv":
            return gz(b"Securities in Ban For Trade Date 19-OCT-2026:\n1,SAIL\n", "text/csv")
        return httpx.Response(404)
    return handler


def http(handler) -> src.PoliteHttp:
    return src.PoliteHttp({"min_interval_seconds": 0, "retries": 3}, None, 0, transport=httpx.MockTransport(handler),
                          now=lambda: FETCHED, sleep=lambda s: None)


@pytest.mark.parametrize("url,key", [(EVENT_URL, "event_calendar"), (BOARD_URL, "board_meetings")])
def test_gzip_json_from_nse_is_decoded_once(url, key):
    seen: list[str] = []
    body, fetched = http(nse_edge(seen)).get(url, handshake_url=HOME, referer=HOME)
    assert json.loads(body) == FIXTURE[key] and fetched == FETCHED
    assert seen == ["/", urlpath(url)]                       # one handshake, one API call: no retries


def urlpath(url: str) -> str:
    return httpx.URL(url).path


def test_gzip_static_archive_file_is_decoded_once():
    body, _ = http(nse_edge([])).get_static(BAN_URL, attempts=1)
    assert body.decode().startswith("Securities in Ban For Trade Date 19-OCT-2026:")


def test_rebuilt_response_drops_the_encoding_headers():
    response = http(nse_edge([]))._request(EVENT_URL, max_bytes=src.MAX_DOWNLOAD_BYTES)
    assert "content-encoding" not in response.headers and response.headers["content-type"].startswith("application/json")
    assert response.json() == FIXTURE["event_calendar"]


def test_real_nse_rows_parse_into_results_events():
    cal = src.parse_event_calendar(FIXTURE["event_calendar"], fetched_at=FETCHED, source_url=EVENT_URL)
    assert [(e["symbol"], e["event_type"], e["date"]) for e in cal] == [
        ("AKSHARCHEM", "RESULTS", "2026-10-19"), ("AONESTEELS", "RESULTS", "2026-10-19"), ("BAJFINANCE", "RESULTS", "2026-10-19")]
    board = src.parse_board_meetings(FIXTURE["board_meetings"], fetched_at=FETCHED, source_url=BOARD_URL)
    assert [(e["symbol"], e["event_type"], e["date"]) for e in board] == [
        ("SETCO", "RESULTS", "2026-10-23"), ("RAMCOSYS", "RESULTS", "2026-10-23")]
    assert board[0]["known_at"] == "2026-10-16T23:26:55+05:30"        # bm_timestamp (IST) is when NSE was informed


def config(tmp_path):
    page = "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar"
    return {"data_dir": str(tmp_path / "events"), "cache_dir": str(tmp_path / "cache"), "cache_ttl_minutes": 0,
            "fo_universe_only": False, "http": {"min_interval_seconds": 0, "retries": 3},
            "sources": {"nse_event_calendar": {"enabled": True, "url": EVENT_URL, "handshake_url": HOME, "page_url": page},
                        "nse_board_meetings": {"enabled": True, "url": BOARD_URL, "handshake_url": HOME}}}


def test_download_stores_both_nse_sources_ok(tmp_path):
    results = service.download(config(tmp_path), http=http(nse_edge([])), now=lambda: FETCHED, push=False)
    assert results["nse_event_calendar"]["status"] == "OK" and results["nse_event_calendar"]["rows"] == 3
    assert results["nse_board_meetings"]["status"] == "OK" and results["nse_board_meetings"]["rows"] == 2
    stored = EventStore(tmp_path / "events").read("nse_event_calendar")
    assert stored["last_success_at"] and {e["symbol"] for e in stored["events"]} == {"AKSHARCHEM", "AONESTEELS", "BAJFINANCE"}


def test_an_undecodable_body_stays_unavailable_with_its_reason(tmp_path):
    results = service.download(config(tmp_path), http=http(nse_edge([], corrupt=True)), now=lambda: FETCHED, push=False)
    bad = results["nse_event_calendar"]
    assert bad["status"] == "UNAVAILABLE" and bad["reason"].startswith("DecodingError after 4 attempt(s)")
    stored = EventStore(tmp_path / "events").read("nse_event_calendar")
    assert stored["last_success_at"] is None and "DecodingError" in stored["error"]   # recorded, never an empty OK
    assert results["nse_board_meetings"]["status"] == "OK"
