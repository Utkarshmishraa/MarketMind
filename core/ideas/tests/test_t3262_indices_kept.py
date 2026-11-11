"""T-3262 / T-3258 (perf probe 10 Nov 20:31, 23:03, 03:35 IST: /api/ideas/market/indices 4.8-5.2 s): every strip read
asked market-data again and waited for it. Counting tests: how many reads waited on market-data. Mocked market-data,
pinned clocks, no network."""
import asyncio
import types
from datetime import datetime, timedelta

import httpx
import pytest

from ideas import market_client as mc
from ideas.clock import IST
from ideas.tests.test_runtime import make_settings

BODY = {"source": "KITE_CLOSED", "provider": "KITE",
        "indices": [{"symbol": "NIFTY", "last": 25000.0, "timestamp": "2026-11-11T15:30:00+05:30"}]}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(mc, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))
    quiet = {"since": datetime(2026, 11, 11, 15, 30, tzinfo=IST)}   # off-market: the close that began the quiet spell
    import shared.session
    monkeypatch.setattr(shared.session, "quiet_since", lambda now, schedule=None: quiet["since"])
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=BODY)
    client = mc.MarketClient(make_settings(tmp_path / "o.sqlite3"), httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return client, calls, clock, quiet


def test_off_market_reads_after_a_quiet_spell_never_wait_for_market_data(setup):
    """Old: each of the six reads called market-data while the reader waited (6 calls on the request path)."""
    client, calls, clock, _quiet = setup

    async def run():
        first = await client.served_kite_indices()
        clock[0] += 1800                                   # the next probe, half an hour later
        served = [await client.served_kite_indices() for _ in range(5)]
        on_request_path = len(calls)
        await asyncio.sleep(0)                             # let the ONE background read run
        await asyncio.sleep(0)
        return first, served, on_request_path
    first, served, on_request_path = asyncio.run(run())
    assert on_request_path == 1                            # only the very first read waited
    assert len(calls) <= 2                                 # plus ONE background read, not one per reader
    assert all(s["indices"] == first["indices"] for s in served)
    assert served[0]["orchestrator"]["status"] == "DELAYED"   # still labelled the last session's values
    assert served[0]["orchestrator"]["received_at"] == first["orchestrator"]["received_at"]


def test_in_session_an_answer_older_than_the_serve_window_waits(setup):
    client, calls, clock, quiet = setup
    quiet["since"] = None                                  # prices can move: the in-session window

    async def run():
        await client.served_kite_indices()
        clock[0] += mc.INDICES_KEEP_S + 1                  # inside the window: served at once, one read behind
        await client.served_kite_indices()
        behind = len(calls)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        clock[0] += mc.INDICES_SERVE_STALE_S + 1           # past it: this read waits for market-data
        before = len(calls)
        await client.served_kite_indices()
        return behind, before, len(calls)
    behind, before, after = asyncio.run(run())
    assert behind == 1 and after == before + 1


def test_a_kept_answer_is_labelled_again_on_every_read(setup):
    client, _calls, clock, quiet = setup
    quiet["since"] = None
    live = {**BODY, "source": "KITE_LIVE"}
    stamp = datetime.now(IST).replace(microsecond=0)
    live["indices"] = [{**BODY["indices"][0], "timestamp": stamp.isoformat()}]
    payload_age = client.label_kite_indices(live, stamp.astimezone(mc.timezone.utc) + timedelta(seconds=2))
    later = client.label_kite_indices(live, stamp.astimezone(mc.timezone.utc) + timedelta(seconds=600))
    assert payload_age["orchestrator"]["status"] == "VALID"
    assert later["orchestrator"]["status"] == "STALE"     # the same kept body is never live past its freshness
