"""T-1623: the board header names the part behind header.overall (header.causes).

Live 24 Oct (Saturday, 387f5b60): /api/system/status said overall FAULT because the Kite login had expired (source
"kite"), every service card said OK and the System tile read "Fault · Market data" (the slowing card), so the tile and
the Market data card disagreed. The sources below are copied from that live answer (statuses, Kite alarm text).
Fails on the old board: header had no "causes".
"""
import pytest

from orchestrator import ops_board
from orchestrator.tests.test_t1216_ops_board import NOW, ai_down, store, summary_with  # noqa: F401 - fixture reuse

LIVE_STATUS = {"overall": "FAULT", "market_session": "CLOSED", "market_open": False, "alarms": [], "sources": {
    "workers": {"status": "OK", "workers": []},
    "services": {"status": "OK", "services": []},
    "kite": {"status": "FAULT", "state": "expired", "judged_by": "insight_data",
             "detail": "Kite rejected the access token (HTTP 403 TokenException): log in again from MIA Settings "
                       "(checked by the Insight data service)",
             "alarms": [{"code": "KITE_EXPIRED", "message": "Kite rejected the access token: log in again"}]},
    "data": {"status": "OK", "market_trading": False, "providers": []},
    "incidents": {"status": "WARN", "count_today": 3, "needs_human_today": 0, "latest": []},
    "watchdog": {"status": "OK", "observed_at": "2026-10-24T01:03:43+00:00", "age_seconds": 45.2},
    "http_5xx": {"status": "WARN", "requests": 1608, "errors_5xx": 502, "rate_5xx": 0.3122}}}


def test_causes_name_the_faulting_source_first_in_words():
    cards = [{"id": "market-data", "label": "Market data", "health": "OK"}, {"id": "jobs", "label": "Jobs", "health": "WARN"}]
    causes = ops_board.overall_causes(LIVE_STATUS, cards)
    assert causes[0] == {"id": "kite", "label": "Kite login", "status": "FAULT",
                         "reason": "Kite rejected the access token: log in again"}
    assert [c["label"] for c in causes[1:]] == ["Incidents", "Server errors"]
    assert "Market data" not in [c["label"] for c in causes]       # an OK card is never a cause


def test_a_faulting_card_is_a_cause_too():
    causes = ops_board.overall_causes({"sources": {}}, [{"id": "web", "label": "Web", "health": "FAULT"},
                                                        {"id": "ai", "label": "AI", "health": "FAULT"}])
    assert causes == [{"id": "web", "label": "Web", "status": "FAULT", "reason": None}]


@pytest.mark.asyncio
async def test_the_board_header_carries_the_causes(store):  # noqa: F811
    async def status_get():
        return LIVE_STATUS
    board = await ops_board.OpsBoard(status_get=status_get, summary=summary_with({}), store=store,
                                     aiad_cfg=lambda: ("http://ai:8766", "t"), server_base="http://server:8000",
                                     http_get=ai_down, ttl=10.0, monotonic=lambda: 0.0, now=lambda: NOW).get()
    assert board["header"]["overall"] == "FAULT"
    assert board["header"]["causes"][0]["label"] == "Kite login"
