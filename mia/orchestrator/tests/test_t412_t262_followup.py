"""T-412 review fixes and the T-262 follow-up (8 Oct evening). Every position, idea and catalogue row is SIMULATED;
no Kite, no orders.

T-412 (a) transition_link read a link, then wrote it with no state check: a user's skip committed in between was
          overwritten by auto-link. (b) the T-260 gap check measured on the wall clock: a clock step invented or hid a
          gap. T-262 the Kite catalogue was scanned linearly per contract (GIL held for seconds, /health starved), a
          missing catalogue cost one SQLite connection per contract check, and the Tracker read waited for the sweep.
"""
from __future__ import annotations

import asyncio
import time as _time
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest

from orchestrator import contract_validity
from orchestrator.decision_scheduler import CycleRunner, DecisionScheduler
from orchestrator.ideas import monitor
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.session import MarketSessionEngine
from orchestrator.tests.test_monitor_links import CFG, DAY, Tracker, approve, at, make_idea, position

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    s.initialize()
    return s


# ---- T-412 (a): a link change that loses the race writes nothing -------------------------------------------------

def _race_on_read(store: IdeaStore, monkeypatch, competing):
    """Make `competing()` commit right after transition_link has read the link row (before its UPDATE)."""
    real = store.connect
    fired = {"done": False}

    class Conn:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, params=()):
            cursor = self._conn.execute(sql, params)
            if not fired["done"] and sql.startswith("SELECT * FROM idea_position_links WHERE link_id=?"):
                row = cursor.fetchone()
                fired["done"] = True
                competing()

                class One:
                    def fetchone(self_inner):
                        return row
                return One()
            return cursor

        def __getattr__(self, name):
            return getattr(self._conn, name)

    @contextmanager
    def connect():
        with real() as conn:
            yield Conn(conn)
    monkeypatch.setattr(store, "connect", connect)
    return fired


def test_auto_link_never_overwrites_a_skip_committed_after_its_read(store, monkeypatch):
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:01")
    other = IdeaStore(store.database_path, "LIVE")   # the user's skip, through its own connection

    def user_skips():
        other.transition_link(link["link_id"], "SKIPPED", only_from=("WAITING_ENTRY",), reason="skipped by user",
                              at=at("10:03").isoformat(), by="person")
    fired = _race_on_read(store, monkeypatch, user_skips)
    ambiguous = monitor.auto_link(store, [position("p1", "X26OCT100CE", "10:02")], at("10:05"), CFG)
    assert fired["done"] and ambiguous == {}
    final = other.link(link["link_id"])
    assert final["state"] == "SKIPPED" and final["position_id"] is None
    assert [h["to"] for h in final["history"]] == ["WAITING_ENTRY", "SKIPPED"]


def test_a_lost_race_raises_with_the_current_state(store, monkeypatch):
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:01")
    other = IdeaStore(store.database_path, "LIVE")
    _race_on_read(store, monkeypatch, lambda: other.transition_link(
        link["link_id"], "SKIPPED", only_from=("WAITING_ENTRY",), reason="skip", at=at("10:03").isoformat()))
    with pytest.raises(ValueError, match="Link is SKIPPED"):
        store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="AUTO_SYMBOL",
                              position_id="p1", reason="auto", at=at("10:05").isoformat())


def test_a_position_linked_elsewhere_in_between_is_refused(store, monkeypatch):
    first = approve(store, make_idea("a", "X26OCT100CE", 1), "10:01")
    second = approve(store, make_idea("b", "Y26OCT100CE", 2), "10:01")
    other = IdeaStore(store.database_path, "LIVE")
    _race_on_read(store, monkeypatch, lambda: other.transition_link(
        second["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL", position_id="p1",
        reason="I took this", at=at("10:03").isoformat()))
    with pytest.raises(ValueError, match="already linked"):
        store.transition_link(first["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL",
                              position_id="p1", reason="I took this", at=at("10:04").isoformat())
    assert other.link(first["link_id"])["state"] == "WAITING_ENTRY"


def test_an_uncontested_transition_still_applies(store):
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:01")
    done = store.transition_link(link["link_id"], "ENTERED", only_from=("WAITING_ENTRY",), basis="MANUAL",
                                 position_id="p1", reason="I took this", at=at("10:04").isoformat(), by="person")
    assert done["state"] == "ENTERED" and done["position_id"] == "p1"


# ---- T-412 (b): the cadence gap is measured on a monotonic clock -------------------------------------------------

MONDAY_ACTIVE = datetime(2026, 10, 5, 11, 0, tzinfo=IST)


def _scheduler(wall_steps, mono_steps, faults):
    wall = {"now": MONDAY_ACTIVE}
    mono = {"now": 1000.0}

    async def cycle(trigger):
        return {"decision": {}}

    async def fake_sleep(seconds):
        if not wall_steps:
            raise asyncio.CancelledError
        wall["now"] += timedelta(seconds=wall_steps.pop(0))
        mono["now"] += mono_steps.pop(0)
        await asyncio.sleep(0)

    scheduler = DecisionScheduler(CycleRunner(cycle, min_manual_interval=0), sessions=MarketSessionEngine(),
                                  clock=lambda: wall["now"], sleep=fake_sleep, record_fault=faults.append,
                                  monotonic=lambda: mono["now"])
    scheduler.enabled, scheduler.interval, scheduler.gap_tolerance = True, 30.0, 5.0
    return scheduler


def test_a_wall_clock_step_forward_is_not_a_gap():
    faults = []   # NTP / WSL resync moves the wall clock 20 min ahead; 30 s really passed
    scheduler = _scheduler([30, 1200, 30], [30.0, 30.0, 30.0], faults)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())
    assert faults == [] and scheduler.gap_faults == 0


def test_a_real_gap_is_a_fault_even_when_the_wall_clock_steps_back():
    faults = []   # the wall clock steps back 10 s while 40 s really passed between two cycle starts
    scheduler = _scheduler([30, -10, 30], [30.0, 40.0, 30.0], faults)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scheduler.loop())
    assert len(faults) == 1 and faults[0]["gap_seconds"] == 40.0 and scheduler.gap_faults == 1


def test_production_scheduler_uses_time_monotonic():
    scheduler = DecisionScheduler(CycleRunner(lambda t: None))
    assert scheduler.monotonic is _time.monotonic


# ---- T-262 follow-up: the catalogue is indexed once, not scanned per contract ------------------------------------

class CountingRow(dict):
    reads = 0

    def get(self, key, default=None):
        CountingRow.reads += 1
        return super().get(key, default)


def test_catalogue_is_indexed_once_per_list():
    rows = [CountingRow(instrument_token=k, symbol=f"S{k}") for k in range(2000)]
    contracts = [{"tradingsymbol": f"NOPE{k}", "instrument_token": 10**6 + k} for k in range(50)]
    contracts.append({"tradingsymbol": "S1999", "instrument_token": 1999})
    CountingRow.reads = 0
    previous = contract_validity.set_memory(None)
    try:
        states = [contract_validity.contract_check(c, rows, DAY)["state"] for c in contracts]
    finally:
        contract_validity.set_memory(previous)
    assert states[:-1] == ["INVALID_CONTRACT"] * 50 and states[-1] == "VALID"
    # one pass builds the index (token + symbol per row, the old scan read the same per row and per contract)
    assert CountingRow.reads <= 3 * len(rows), CountingRow.reads
    rows.append(CountingRow(instrument_token=5, symbol="NEW"))   # the same list grown in place is re-indexed
    assert contract_validity.contract_check({"tradingsymbol": "NEW", "instrument_token": 5}, rows, DAY)["state"] \
        == "VALID"
    assert contract_validity.contract_check({"tradingsymbol": "S3", "instrument_token": 3},
                                            iter([{"instrument_token": 3, "symbol": "S3"}]), DAY)["state"] == "VALID"


def test_missing_catalogue_reads_each_kept_contract_once_per_window(store, monkeypatch):
    store.remember_valid_contract("S1", 1, DAY, "listed")
    real = store.connect
    opened = []

    @contextmanager
    def counted():
        opened.append(1)
        with real() as conn:
            yield conn
    monkeypatch.setattr(store, "connect", counted)
    previous = contract_validity.set_memory(store)
    try:
        checks = [contract_validity.contract_check({"tradingsymbol": "S1", "instrument_token": 1}, None, DAY)
                  for _ in range(100)]
    finally:
        contract_validity.set_memory(previous)
    assert all(c["state"] == "VALID" and c.get("kept") for c in checks)
    assert len(opened) == 1


def test_tracker_read_overlaps_the_lapse_sweep(store, monkeypatch):
    tracker = Tracker()
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]

    async def slow_tracker(url, timeout):
        await asyncio.sleep(0.4)
        return await tracker(url, timeout)
    real_sweep = monitor.sweep

    def slow_sweep(*args, **kwargs):
        _time.sleep(0.4)
        return real_sweep(*args, **kwargs)
    monkeypatch.setattr(monitor, "tracker_positions", slow_tracker)
    monkeypatch.setattr(monitor, "sweep", slow_sweep)

    async def no_gate(items):
        return None
    started = _time.monotonic()
    body = asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), no_gate, now=at("10:05")))
    took = _time.monotonic() - started
    assert body["active"] and body["active"][0]["position_id"] == "p1"
    assert took < 0.75, f"build_monitor took {took:.2f} s: the Tracker read waited for the sweep"


# ---- T-261 follow-up: the ideas worker has a heartbeat ------------------------------------------------------------

def test_ideas_worker_beats_while_it_waits(monkeypatch):
    from orchestrator.ideas import service as service_module
    monkeypatch.setattr(service_module, "CREDENTIAL_RETRY_S", 0.05)
    svc = service_module.IdeasService.__new__(service_module.IdeasService)
    svc.clock = service_module.clk.now              # set by __init__ (the worker starts its P4 stall clock with it)
    svc._sweep_due = float("inf")                   # set by __init__ (T-1886 untracked sweep, not under test here)
    svc._credentials_ready = lambda: False          # no Kite session: the loop waits, and must still beat
    svc._slow_loop = lambda: asyncio.sleep(3600)
    beats = []

    async def run():
        task = asyncio.ensure_future(svc.worker(beat=lambda: beats.append(_time.monotonic())))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    assert len(beats) >= 4


def test_a_stale_ideas_worker_makes_ready_503(tmp_path, monkeypatch):
    from dataclasses import replace

    import httpx
    from fastapi.testclient import TestClient

    from orchestrator.api import create_app
    from orchestrator.providers import ProviderManager
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    monkeypatch.setenv("IDEAS_WORKER_ENABLED", "true")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    app = create_app(settings, repo, manager)
    with TestClient(app) as client:
        sv = app.state.supervisor
        fresh = client.get("/health/ready").json()
        assert "ideas_worker" in fresh["required_workers"]
        assert "ideas_worker" not in fresh["workers_without_heartbeat"]
        assert sv.states()["ideas_worker"]["max_silence"] == 900
        real_beat = sv.beat
        sv.beat = lambda name: None if name == "ideas_worker" else real_beat(name)   # the ideas loop "hangs"
        sv.workers["ideas_worker"].last_beat = _time.monotonic() - 10_000
        ready = client.get("/health/ready")
    assert ready.status_code == 503
    body = ready.json()
    assert "ideas_worker" in body["failing_workers"]
    assert next(f for f in body["failing"] if f["name"] == "ideas_worker")["state"] == "stale"
