"""T-4224 (live 19 Nov 2026, 16:13): the BANKEX chart said "Last 70,255.83 +0.50 %" while the ticker and the Option chain
said 71,035.37 +1.80 %. 70,255.83 is the close of the 11:14 minute: the collector's stream of that index stopped there, and
after the close the stream stood in for Kite's queued final read with whatever it held, so the last bar of a closed
market was a bar of 11:14. After the close the stream now stands in only when its series REACHES the close; Kite's final
bars (the settled close the ticker shows) are the answer otherwise. Every candle is SIMULATED; no Kite, no network."""
from __future__ import annotations

import asyncio
from datetime import timezone

from src.services import chart_history_service as svc
from tests.test_t3051_chart_stream_tail import (  # noqa: F401 - the fixtures and fakes of the stream-tail tests
    PREVIOUS, TOKEN, Collector, MarketData, _clean, day_checked, ist, kite_rows, reader, seed)

AFTER = ist(16, 13)


def _read_while_kite_is_queued(tmp_path, collector):
    seed(tmp_path, "BANKEX", "5minute")
    day_checked("BANKEX", base=tmp_path)

    class Queued(MarketData):
        async def get(self, url, headers=None, params=None):
            await asyncio.Event().wait()

    async def go():
        got = await svc.get_candles("BANKEX", "5minute", PREVIOUS.astimezone(timezone.utc), AFTER.astimezone(timezone.utc),
                                    client_factory=lambda: Queued(seen=AFTER), cache_base=tmp_path, token=TOKEN,
                                    now=AFTER.astimezone(timezone.utc), tail_wait_seconds=0.01,
                                    stream_reader=reader(collector))
        for task in svc._TAIL_TASKS.values():
            task.cancel()
        return got
    return asyncio.run(go())


def test_a_stream_that_stopped_at_11_15_is_not_the_closed_markets_last_price(tmp_path):
    got = _read_while_kite_is_queued(tmp_path, Collector(through=ist(11, 15)))
    assert got["tail_pending"] is True
    assert got["source"] == "cache"                                          # old: "stream+cache"
    assert got["candles"][-1]["time"] < int(ist(9, 15).timestamp())          # old: the 11:10 bar of today, a stale 'last price'
    assert not any(c["time"] >= int(ist(9, 15).timestamp()) for c in got["candles"])


def test_a_stream_that_reaches_the_close_still_stands_in_while_kites_read_is_queued(tmp_path):
    got = _read_while_kite_is_queued(tmp_path, Collector(through=ist(15, 30)))
    assert got["tail_pending"] is True and got["source"] == "stream+cache"
    assert got["candles"][-1]["time"] == int(ist(15, 25).timestamp())        # the settled last bar, the ticker's close
