"""T-2241: one closed leg's whole file is GET /api/trades/personal/closed/{id} (execution facts, fills, full review) with
the same ``rev`` as the range read, and both answer 304 to an unchanged re-read (ETag); an unchanged store is never
rebuilt. Owner 8 Nov 2026 (Trades rebuild): the lean ``view=list`` of the old Trades page retired with it (the page
reads its prepared view, trades/tests/test_trades_view.py); the range read is the whole legs for the server-side readers.

Fail on the code before T-2241: there was no per-trade route (404) and no ETag (a re-read with If-None-Match was a 200
with the whole body)."""
from __future__ import annotations

import asyncio
import json
from datetime import date

from fastapi.testclient import TestClient

from trades.tests.test_t977_order_history import DAY, _store_leg, ist, world  # noqa: F401 (fixture)


def _recorded(world):  # noqa: F811
    repo, fake, recorder, tracker = world
    asyncio.run(recorder.poll_once(ist("12:10:00")))
    fake.after_close = True
    asyncio.run(recorder.poll_once(ist("16:05:00")))
    _store_leg(tracker)
    return repo, tracker


def test_detail_read_is_the_whole_leg_with_its_execution_facts(world):  # noqa: F811
    _, tracker = _recorded(world)
    full = tracker.closed_trades(DAY, DAY)["items"][0]
    body = tracker.closed_trade("iex")
    assert body["item"] == full and body["item"]["execution"]["status"] == "AVAILABLE"
    assert body["item"]["rev"] == tracker.closed_trades(DAY, DAY)["items"][0]["rev"]
    assert tracker.closed_trade("nope") is None


def test_unchanged_reads_answer_304(world, monkeypatch):  # noqa: F811
    repo, _ = _recorded(world)
    for name in ("SERVER_API_BASE_URL", "ORCHESTRATOR_API_BASE_URL", "SIGNAL_ENGINE_URL"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    from trades.api import create_app
    client = TestClient(create_app(repo))   # no lifespan: no worker writes between the reads
    url = "/api/trades/personal/closed?from=2026-10-16&to=2026-10-16"
    first = client.get(url)
    assert first.status_code == 200 and first.headers["etag"] and first.json()["items"][0]["execution"]["status"] == "AVAILABLE"
    again = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == first.headers["etag"]
    assert client.get(url, headers={"If-None-Match": '"trades-other"'}).status_code == 200
    one = client.get("/api/trades/personal/closed/iex")
    assert one.status_code == 200 and one.json()["item"]["execution"]["status"] == "AVAILABLE"
    assert client.get("/api/trades/personal/closed/iex", headers={"If-None-Match": one.headers["etag"]}).status_code == 304
    assert client.get("/api/trades/personal/closed/nope").status_code == 404
    assert date.fromisoformat(first.json()["from"]) == DAY
    assert client.get("/api/trades/personal/closed?from=2026-10-16&to=2026-10-15").status_code == 422


def test_unchanged_store_is_not_rebuilt_and_a_write_rebuilds(world, monkeypatch):  # noqa: F811
    """A repeat read of a range answers from the kept bytes while the closed-trades store is unchanged; any write to
    it (an event row here) rebuilds. Fails on the code that rebuilt on every read."""
    repo, tracker = _recorded(world)
    builds = []
    real = tracker._closed_trades
    monkeypatch.setattr(tracker, "_closed_trades", lambda s, e: builds.append(1) or real(s, e))
    first = tracker.closed_trades_wire(DAY, DAY)
    again = tracker.closed_trades_wire(DAY, DAY)
    assert again == first and len(builds) == 1
    tracker.closed_trades_wire(DAY, date(2026, 10, 17))
    assert len(builds) == 2   # another range is its own entry
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_events (event_id, position_id, type, at, payload) VALUES (?,?,?,?,?)",
                     ("e-t2241", "iex", "NOTE", "2026-10-16T10:00:00+05:30", json.dumps({"event_type": "NOTE"})))
    tracker.closed_trades_wire(DAY, DAY)
    assert len(builds) == 3
