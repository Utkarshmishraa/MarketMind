"""T-1340: the stop watch covers every ACTIVE option idea, the stock option families too (it covered staged families
only), and its degraded log line names the idea (it named none). Live 22 Oct MAXHEALTH NOV 800 PE: its STOP_HIT on the
12:50 bar was seen at 13:47:17.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from ideas.ideas import service as service_module
from ideas.ideas import stop_watch
from ideas.ideas.pacing import PassTuning

UTC = timezone.utc


def _quote(price: float, at: datetime, symbol: str) -> dict:
    return {"source": "KITE_WS_LIVE", "timestamp": at.isoformat(), "symbol": symbol, "leg": {"lastPrice": price}}


def test_t1340_stop_watch_covers_intraday_option_ideas_and_names_degraded_ones(caplog):
    service = service_module.IdeasService.__new__(service_module.IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch.stop_watch_incidents()   # T-1834: made in __init__, which __new__ skips
    service._stop_watch_clean_since = None   # T-1990: made in __init__ too
    now = datetime(2026, 10, 22, 7, 20, tzinfo=UTC)
    crossed = {"idea_id": "INTRA1", "symbol": "MAXHEALTH", "status": "ACTIVE", "family": "INTRADAY_BREAKDOWN",
               "stop": 10.0, "contract": {"tradingsymbol": "MAXHEALTH26NOV800PE"}}
    missing = {"idea_id": "STAGED9", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 5.0,
               "contract": {"tradingsymbol": "AAA26NOV100CE"}}

    async def quotes(contracts):
        return {"MAXHEALTH26NOV800PE": (_quote(9.5, now - timedelta(seconds=3), "MAXHEALTH26NOV800PE"), None)}
    service._option_quotes = quotes
    with caplog.at_level(logging.WARNING, logger=stop_watch._log.name):
        fast_lane = asyncio.run(service._stop_watch([crossed, missing], now))
    assert fast_lane == frozenset({"MAXHEALTH"})        # its underlying is named with the crossed ones
    assert "INTRA1" in service._stop_crossed            # old code: intraday ideas were never watched
    assert any("unavailable_ids=STAGED9" in r.getMessage() for r in caplog.records)


