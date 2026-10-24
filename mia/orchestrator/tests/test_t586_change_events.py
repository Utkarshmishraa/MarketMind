"""T-586: push instead of poll. Small SSE change events on /api/orchestrator/events (contract:
docs/ORCHESTRATOR_EVENTS.md). Every idea / position here is SIMULATED; no Kite, no orders.

Bus tests run in-process; HTTP tests run the real Orchestrator app under uvicorn in a thread and read the stream with
httpx (Starlette's TestClient buffers a streaming body, so it cannot read an endless SSE response)."""
from __future__ import annotations

import asyncio
import json
import queue
import socket
import threading
import time
from datetime import date, datetime, time as dtime

import httpx

from market_observability.service_token import service_headers
import pytest

from orchestrator import events as change_events
from orchestrator.events import DecisionEvents
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import IST

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

DAY = date(2026, 10, 5)


def _at(hm: str) -> datetime:
    return datetime.combine(DAY, dtime.fromisoformat(hm), IST)


def _idea(idea_id: str) -> Idea:
    contract = {"tradingsymbol": "XSIM26OCT100CE", "instrument_token": 1, "expiry": "2026-10-27", "exchange": "NFO",
                "label": "XSIM 100 CE (SIMULATED)", "display_name": "XSIM 100 CE", "expiry_display": "27 Oct 2026",
                "strike_display": "100", "option_type": "CE", "lot_size": 100, "strike": 100.0, "underlying": "XSIM"}
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="XSIM", side="BUY", family="STAGED_BREAKOUT", horizon="OPTION",
                entry=10.0, entry_at=_at("10:00"), stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
                opened_session=DAY, contract=contract)
    idea.emit("IDEA", _at("10:00"), 10.0, horizon="OPTION", stop=8.0, targets=[11.0, 12.0, 13.0], reasons=["SIMULATED"],
              underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def _parse(frame: str) -> tuple[str, str | None, dict | None]:
    name, ident, data = "message", None, None
    for line in frame.strip().splitlines():
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("id: "):
            ident = line[4:]
        elif line.startswith("data: "):
            data = json.loads(line[6:])
    return name, ident, data


# ------------------------------------------------------------------------------------------------ bus (in-process)
def test_slow_subscriber_gets_resync_and_never_blocks_the_writer():
    async def run():
        bus = DecisionEvents(queue_size=4)
        stream = bus.stream()
        assert await anext(stream) == ": connected\n\n"
        # The subscriber reads nothing while a writer thread publishes 500 changes.
        took: list[float] = []

        def writer():
            began = time.perf_counter()
            for n in range(500):
                bus.change("inbox_changed", [f"e{n}"], status="PENDING_APPROVAL")
            took.append(time.perf_counter() - began)
        thread = threading.Thread(target=writer)
        thread.start()
        await asyncio.to_thread(thread.join)
        assert took[0] < 0.5, f"writer was held back by a slow subscriber: {took[0]:.3f}s for 500 events"
        await asyncio.sleep(0.05)   # let the loop run the scheduled deliveries
        name, ident, data = _parse(await asyncio.wait_for(anext(stream), 1))
        assert name == "resync" and data["reason"] == "slow_consumer"
        assert ident == f"{bus.epoch}-{bus.stats()['seq']}"    # covers everything published so far
        assert bus.stats()["drops"] >= 1 and bus.stats()["resync_slow_consumer"] >= 1
        # Delivery resumes normally after the resync.
        bus.change("new_idea", ["after"])
        name, _, data = _parse(await asyncio.wait_for(anext(stream), 1))
        assert name == "change" and data["type"] == "new_idea" and data["ids"] == ["after"]
        await stream.aclose()
        assert not bus.listeners
    asyncio.run(run())


def test_last_event_id_replays_missed_events_or_resyncs():
    async def run():
        bus = DecisionEvents(ring_size=8)
        first = bus.stream()
        await anext(first)
        bus.change("new_idea", ["a"])
        _, seen, _ = _parse(await asyncio.wait_for(anext(first), 1))
        await first.aclose()
        for n in range(3):                               # missed while disconnected
            bus.change("inbox_changed", [f"m{n}"])
        again = bus.stream(seen)
        await anext(again)
        replay = [_parse(await asyncio.wait_for(anext(again), 1)) for _ in range(3)]
        assert [d["ids"] for _, _, d in replay] == [["m0"], ["m1"], ["m2"]]
        assert [d["seq"] for _, _, d in replay] == sorted(d["seq"] for _, _, d in replay)
        bus.change("new_idea", ["live"])                 # then the live stream continues without duplicates
        assert _parse(await asyncio.wait_for(anext(again), 1))[2]["ids"] == ["live"]
        await again.aclose()
        for n in range(20):                              # the ring (8) no longer holds the gap
            bus.change("inbox_changed", [f"x{n}"])
        old = bus.stream(seen)
        await anext(old)
        name, _, data = _parse(await asyncio.wait_for(anext(old), 1))
        assert name == "resync" and data["reason"] == "gap"
        await old.aclose()
        other = bus.stream("deadbeef-3")                 # an id from an earlier process
        await anext(other)
        assert _parse(await asyncio.wait_for(anext(other), 1))[2]["reason"] == "restarted"
        await other.aclose()
    asyncio.run(run())


def test_rolled_back_store_write_announces_nothing(tmp_path):
    from orchestrator.ideas.store import IdeaStore

    async def run():
        bus = DecisionEvents()
        store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
        store.initialize()
        change_events.attach(store, bus)
        stream = bus.stream()
        await anext(stream)

        def failing():
            with store.inbox.connect() as conn:
                store.inbox.accept_in(conn, event_id="rb1", source="IDEAS", category="STOCK_IDEA", title="t",
                                      message="m (SIMULATED)", payload={"idea_id": "rb"})
                raise RuntimeError("rollback")
        with pytest.raises(RuntimeError):
            await asyncio.to_thread(failing)
        await asyncio.to_thread(lambda: store.inbox.accept(event_id="ok1", source="IDEAS", category="STOCK_IDEA",
                                                           title="t", message="m (SIMULATED)", payload={"idea_id": "ok"}))
        _, _, data = _parse(await asyncio.wait_for(anext(stream), 1))
        assert data["type"] == "inbox_changed" and data["ids"] == ["ok1"]   # rb1 never announced
        assert store.inbox.get("rb1") is None
        await stream.aclose()
    asyncio.run(run())


# ------------------------------------------------------------------------------------------------ real app over HTTP
class _Reader:
    """Reads SSE frames from the live server in a thread; records (monotonic time, name, id, data)."""

    def __init__(self, url: str, headers: dict | None = None) -> None:
        self.frames: queue.Queue = queue.Queue()
        self.connected = threading.Event()
        self._client = httpx.Client(timeout=httpx.Timeout(10.0, read=30.0))
        self._thread = threading.Thread(target=self._run, args=(url, headers or {}), daemon=True)
        self._thread.start()
        assert self.connected.wait(10), "event stream did not connect"

    def _run(self, url, headers):
        try:
            with self._client.stream("GET", url, headers={"Accept": "text/event-stream", **headers}) as response:
                self.headers = response.headers
                buf = ""
                for chunk in response.iter_text():
                    buf += chunk
                    while "\n\n" in buf:
                        frame, buf = buf.split("\n\n", 1)
                        if frame.startswith(": connected"):
                            self.connected.set()
                            continue
                        if frame.startswith(":"):
                            continue
                        self.frames.put((time.monotonic(), *_parse(frame)))
        except Exception:   # noqa: BLE001 - the stream is closed at teardown
            pass

    def next(self, predicate, timeout: float = 5.0):
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError("expected event not received")
            item = self.frames.get(timeout=left)
            if predicate(item):
                return item

    def close(self):
        self._client.close()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from orchestrator.api import create_app
    from orchestrator.operations import Operations
    from orchestrator.tests.test_runtime import make_settings

    mp = pytest.MonkeyPatch()
    for key, value in {"IDEAS_WORKER_ENABLED": "false", "CONTRACT_FACTS_WORKER_ENABLED": "false",
                       "APPROVAL_INBOX_URL": "", "AIAD_CLIENT_TOKEN": ""}.items():
        mp.setenv(key, value)

    async def fake_batch(self):   # no probes of the live services on this machine
        while True:
            await asyncio.sleep(300)
    mp.setattr(Operations, "batch", fake_batch)
    app = create_app(make_settings(tmp_path_factory.mktemp("t586") / "orchestrator.sqlite3", insight=False))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                        timeout_graceful_shutdown=2))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not srv.started:
        assert thread.is_alive() and time.monotonic() < deadline, "orchestrator did not start"
        time.sleep(0.05)
    yield app, f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(timeout=15)
    mp.undo()


def _url(base):
    return f"{base}/api/orchestrator/events"


def test_creating_an_idea_emits_new_idea_within_one_second(server):
    app, base = server
    store = app.state.ideas_service.store
    reader = _Reader(_url(base))
    try:
        began = time.monotonic()
        threading.Thread(target=store.save_ideas, args=([_idea("t586-new-1")],)).start()
        at, name, ident, data = reader.next(lambda f: f[1] == "change" and f[3]["type"] == "new_idea"
                                            and "t586-new-1" in f[3]["ids"])
        latency = at - began
        print(f"T-586 new_idea latency: {latency * 1000:.1f} ms")
        assert latency < 1.0, f"new_idea arrived after {latency:.2f}s"
        assert ident == f"{data['epoch']}-{data['seq']}" and data["schema"] == 1 and data["status"] == "ACTIVE"
        # The idea's inbox item is announced in the same commit.
        reader.next(lambda f: f[1] == "change" and f[3]["type"] == "inbox_changed")
    finally:
        reader.close()


def test_an_inbox_decision_emits_inbox_changed(server):
    app, base = server
    store = app.state.ideas_service.store
    store.inbox.accept(event_id="t586-inbox-1", source="IDEAS", category="STOCK_IDEA", title="SIMULATED",
                       message="SIMULATED idea for T-586", payload={"idea_id": "t586-x", "kind": "EQUITY"})
    reader = _Reader(_url(base))
    try:
        response = httpx.post(f"{base}/api/orchestrator/inbox/t586-inbox-1/reject", json={"note": "test"}, timeout=10, headers=service_headers())   # T-1190: a write needs the service token
        assert response.status_code == 200, response.text
        _, _, _, data = reader.next(lambda f: f[1] == "change" and f[3]["type"] == "inbox_changed"
                                    and f[3]["ids"] == ["t586-inbox-1"])
        assert data["status"] == "REJECTED"
    finally:
        reader.close()


def test_tracker_event_emits_position_changed_and_alert_raised(server):
    _, base = server
    reader = _Reader(_url(base))
    try:
        event = {"event_id": "t586-pos-1", "category": "PERSONAL_TRADE", "source": "PERSONAL",
                 "event_type": "PERSONAL_OPENED", "position_id": "P-SIM-1", "tradingsymbol": "XSIM26OCT100CE",
                 "message": "SIMULATED position opened"}
        response = httpx.post(f"{base}/api/orchestrator/inbox/personal-events", json=event, timeout=10, headers=service_headers())   # T-1190: a write needs the service token
        assert response.status_code == 200, response.text
        types = set()
        while not {"position_changed", "alert_raised"} <= types:
            _, _, _, data = reader.next(lambda f: f[1] == "change")
            types.add(data["type"])
            if data["type"] == "position_changed":
                assert data["ids"] == ["P-SIM-1"]
    finally:
        reader.close()


def test_reconnect_with_last_event_id_header_replays_from_the_buffer(server):
    app, base = server
    bus = app.state.decision_events
    reader = _Reader(_url(base))
    try:
        bus.change("alert_acked", ["t586-before"])
        _, _, seen, _ = reader.next(lambda f: f[1] == "change" and f[3]["ids"] == ["t586-before"])
    finally:
        reader.close()
    for n in range(3):
        bus.change("alert_acked", [f"t586-missed-{n}"])
    again = _Reader(_url(base), {"Last-Event-ID": seen})
    try:
        got = [again.next(lambda f: f[1] == "change")[3]["ids"][0] for _ in range(3)]
        assert got == ["t586-missed-0", "t586-missed-1", "t586-missed-2"]
    finally:
        again.close()
    stats = httpx.get(f"{base}/api/orchestrator/events/stats", timeout=10).json()
    assert stats["replayed"] >= 3 and stats["connects"] >= 2


def test_trade_alarm_decision_events_still_arrive_unchanged(server):
    """trade-alarm.js: new EventSource('/api/orchestrator/events'); addEventListener('decision', JSON.parse(data))."""
    app, base = server
    reader = _Reader(_url(base))
    try:
        assert reader.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in reader.headers
        # T-1651: the web app's Next proxy gzips (and so buffers) any response without no-transform
        assert "no-transform" in reader.headers["cache-control"]
        decision = {"decision_id": "t586-d1", "decision": "ALERT_CE", "mode": "PAPER", "risk": {"status": "ALLOWED"},
                    "trade_setup": {"entry": 1.0}}
        threading.Thread(target=app.state.decision_events.publish, args=(decision,)).start()
        _, name, _, data = reader.next(lambda f: f[1] == "decision")
        assert data == decision
        _, _, _, hint = reader.next(lambda f: f[1] == "change")
        assert hint["type"] == "decision_recorded" and hint["ids"] == ["t586-d1"] and hint["decision"] == "ALERT_CE"
    finally:
        reader.close()
