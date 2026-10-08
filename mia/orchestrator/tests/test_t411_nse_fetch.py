"""T-411 / T-396: NSE downloads and the ban-list timer.

Measured 8 Oct 2026 from the live machine's WSL (curl, one request each): NSE's www host resets a request whose
User-Agent carries the identifying "MarketMind-MIA/1.0 (personal research tool ...)" tokens, on the home-page
handshake and on the event-calendar JSON alike; a browser UA gets the cookies and HTTP 200 JSON. The ban CSV on
nsearchives had the same block (fixed in 0ad0325, confirmed by the 17:30 timer run: OK, 4 names, under 1 s).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from market_events import sources as src

FETCHED = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)
IDENTIFYING = "Mozilla/5.0 (X11; Linux x86_64) MarketMind-MIA/1.0 (personal research tool; low-volume scheduled fetch)"
EVENT_URL = "https://www.nseindia.com/api/event-calendar?index=equities"
BOARD_URL = "https://www.nseindia.com/api/corporate-board-meetings?index=equities"
HOME = "https://www.nseindia.com/"


def nse_edge(seen: list[tuple[str, str]]):
    """Mimics NSE's edge as measured: identifying UA -> connection reset; browser UA -> home 403 (+cookie), API 200."""
    def handler(request: httpx.Request) -> httpx.Response:
        ua = request.headers.get("user-agent", "")
        seen.append((request.url.host + request.url.path, ua))
        if request.url.host == "www.rbi.org.in":
            return httpx.Response(200, text="ok")
        if "MarketMind" in ua:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=request)
        if request.url.path == "/":
            return httpx.Response(403, headers={"set-cookie": "nsit=abc; Path=/"})
        if request.url.path.startswith("/api/"):
            return httpx.Response(200, json=[{"symbol": "ANANDRATHI", "purpose": "Financial Results"}])
        return httpx.Response(404)
    return handler


def client(handler, **http_cfg):
    cfg = {"user_agent": IDENTIFYING, "min_interval_seconds": 0, "retries": 2, **http_cfg}
    return src.PoliteHttp(cfg, None, 0, transport=httpx.MockTransport(handler), now=lambda: FETCHED,
                          sleep=lambda s: None)


@pytest.mark.parametrize("url,referer", [
    (EVENT_URL, "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar"),
    (BOARD_URL, "https://www.nseindia.com/companies-listing/corporate-filings-board-meetings")])
def test_nse_json_sources_send_the_browser_user_agent_on_handshake_and_api(url, referer):
    seen: list[tuple[str, str]] = []
    body, fetched = client(nse_edge(seen)).get(url, handshake_url=HOME, referer=referer)
    assert b"ANANDRATHI" in body and fetched == FETCHED
    assert seen[0][0] == "www.nseindia.com/" and len(seen) == 2          # one handshake + one API call, no retries
    assert all(ua == src.STATIC_USER_AGENT for _, ua in seen)


def test_nse_ua_override_and_non_nse_hosts_keep_the_identifying_agent():
    seen: list[tuple[str, str]] = []
    http = client(nse_edge(seen), static_user_agent="Mozilla/5.0 custom")
    http.get(EVENT_URL, handshake_url=HOME)
    assert {ua for _, ua in seen} == {"Mozilla/5.0 custom"}
    seen.clear()
    http.get("https://www.rbi.org.in/Scripts/x.aspx")
    assert seen == [("www.rbi.org.in/Scripts/x.aspx", IDENTIFYING)]


@pytest.mark.parametrize("host,nse", [("www.nseindia.com", True), ("nsearchives.nseindia.com", True),
                                      ("archives.nseindia.com:443", True), ("nseindia.com", True),
                                      ("evilnseindia.com", False), ("www.rbi.org.in", False)])
def test_is_nse_host(host, nse):
    assert src.is_nse_host(host) is nse


# ---------------------------------------------------------------- the timer covers the pre-open
TIMER = Path(__file__).resolve().parents[2] / "deploy" / "systemd" / "mia-ban-list.timer"


def _slots() -> list[tuple[int, int]]:
    text = TIMER.read_text(encoding="utf-8")
    return [(int(h), int(m)) for h, m in re.findall(r"^OnCalendar=Mon\.\.Fri (\d\d):(\d\d) Asia/Kolkata$", text, re.M)]


def test_ban_timer_retries_through_the_morning_and_finishes_before_the_preopen():
    """8 Oct: 08:05 and 08:40 both failed and the next automatic try was 17:30 (for tomorrow). The morning now starts
    at 07:30, retries at least every 20 minutes, and the last slot plus the random delay ends before 09:00."""
    text = TIMER.read_text(encoding="utf-8")
    delay = int(re.search(r"^RandomizedDelaySec=(\d+)$", text, re.M).group(1))
    morning = sorted(h * 60 + m for h, m in _slots() if h < 9)
    assert morning[0] <= 7 * 60 + 30 and len(morning) >= 5
    assert all(b - a <= 20 for a, b in zip(morning, morning[1:]))
    assert morning[-1] * 60 + delay < 9 * 3600
    assert any(h >= 17 for h, _ in _slots())                              # the evening list for the next day
    assert "Persistent=true" in text
