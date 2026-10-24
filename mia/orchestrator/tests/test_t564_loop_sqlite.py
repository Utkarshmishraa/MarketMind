"""T-564: no synchronous SQLite on the Orchestrator event loop.

9 Oct 2026, 15:00-15:31 (after the T-530 fix): the loop froze 59 times for 30 s, each the SQLite busy wait of a
synchronous call on the loop thread while another connection held the lock. The watchdog named one call (14:04:
ideas/service.py _hot_symbols -> _prev_context -> store.daily_bars); a code read found the rest (review
docs/reviews/2026-10/postsession-2026-10-09/B-performance.md, finding 1).

Each test runs one path while another connection holds an EXCLUSIVE lock on the file for a few seconds (in WAL mode a
plain write lock does not stop readers; the exclusive lock stops reads and writes alike, which is what a checkpoint, a
WAL recovery or the 31-minute holder of 9 Oct did) and requires the loop to keep ticking: another coroutine's 20 ms
timer must fire on time. On the old code the loop stops for the whole hold. Every price and position is SIMULATED.

T-1732: that wall-clock hold (2.5 s, ~35 s for the file) is kept for the 9 Oct culprit only (_hot_symbols, below; the
file is marked `timing`). Every other path runs under LoopSqliteProbe (bottom of the file): an Orchestrator SQLite call
made on a thread that is running the event loop fails the test deterministically, and the path must have run SQLite
off the loop at least once (the probe's counterpart of the hold's "the path really waited" check).
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.timing   # the one wall-clock lock-hold test below (T-1709)

HOLD_SECONDS = 2.5
MAX_GAP_SECONDS = 1.0
UTC = timezone.utc


def hold_exclusive(path, seconds: float = HOLD_SECONDS) -> threading.Thread:
    """Another connection takes an EXCLUSIVE lock (locking_mode EXCLUSIVE: no reader or writer gets in) for ``seconds``.
    T-565 keeps one pooled connection per thread open, and WAL cannot grant the exclusive lock while any other
    connection is open: the pool is closed first (the code under test reopens its connections during the hold)."""
    from market_observability import sqlite_pool
    sqlite_pool.close_all()
    ready = threading.Event()

    failure: list[BaseException] = []

    def run():
        try:
            conn = sqlite3.connect(str(path), timeout=30)
            conn.execute("PRAGMA locking_mode = EXCLUSIVE")
            conn.execute("BEGIN EXCLUSIVE")
        except BaseException as exc:  # surfaced by the assert below
            failure.append(exc)
            ready.set()
            return
        ready.set()
        time.sleep(seconds)
        conn.rollback()
        conn.close()

    thread = threading.Thread(target=run, name="t564-lock-holder", daemon=True)
    thread.start()
    assert ready.wait(35) and not failure, f"could not take the exclusive lock: {failure}"
    return thread


async def max_loop_gap(work, db_path, hold: float = HOLD_SECONDS, must_wait: bool = True):
    """Run ``await work()`` while ``db_path`` is exclusively locked; return (largest heartbeat lateness, result)."""
    gaps: list[float] = []
    stop = False

    async def heartbeat():
        last = time.monotonic()
        while not stop:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            gaps.append(now - last - 0.02)
            last = now

    beat = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.1)
    holder = hold_exclusive(db_path, hold)
    started = time.monotonic()
    try:
        result = await work()
    finally:
        waited = time.monotonic() - started
        stop = True
        await beat
        holder.join(10)
    if must_wait:
        assert waited >= hold * 0.7, "the path never waited for the lock: the test did not exercise contention"
    return max(gaps), result


def no_sqlite_on_the_loop(work, what: str, *, must_use_sqlite: bool = True):
    """Run ``await work()`` under LoopSqliteProbe and return its result. Fails when Orchestrator code ran SQLite on the
    loop thread (the T-564 defect), or, with ``must_use_sqlite``, when the path ran no SQLite at all (it then proves
    nothing). Pooled connections are closed first and after: one opened before the probe would bypass it."""
    from market_observability import sqlite_pool
    sqlite_pool.close_all()
    with pytest.MonkeyPatch.context() as patch:
        probe = LoopSqliteProbe(patch)
        try:
            result = asyncio.run(work())
        finally:
            sqlite_pool.close_all()
    unexpected = _unexpected(probe.hits)
    assert not unexpected, f"SQLite on the event loop in {what}:\n" + _hits_text(unexpected)
    if must_use_sqlite:
        assert probe.off_loop > 0, f"{what} ran no SQLite: the test did not exercise the path"
    return result


# ------------------------------------------------------------------------------------------- ideas/service.py
def _service(tmp_path, monkeypatch, **kw):
    from orchestrator.ideas import service as service_module
    from orchestrator.tests.fake_kite import build_service
    service, kite, names = build_service(tmp_path, monkeypatch=monkeypatch, scale=400.0, **kw)
    return service, kite, names, service_module


def test_hot_symbols_prev_context_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """The 14:04 culprit: _hot_symbols -> _prev_context -> store.daily_bars, one synchronous read per symbol."""
    from orchestrator.tests.fake_kite import SESSION
    service, _, names, _ = _service(tmp_path, monkeypatch, symbols=8, watch=2)
    service.tuning = replace(service.tuning, quote_screen=False)
    targets = [("NIFTY 50", 256265, "NIFTY")] + [(n, i + 1, n) for i, n in enumerate(names)]
    gap, distances = asyncio.run(max_loop_gap(lambda: service._hot_symbols(SESSION, targets), service.store.database_path))
    assert gap < MAX_GAP_SECONDS, f"event loop stalled {gap:.1f} s in _hot_symbols / _prev_context"
    assert set(distances) == {t[0] for t in targets}
    assert all((s, SESSION) in service._prev and service._prev[(s, SESSION)] is not None for s, _, _ in targets)


def test_fast_pass_store_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """fast_pass: latest_scan, the F&O ban status (ban_list reads + DDL), the prev contexts and the index plan."""
    from orchestrator.ban_list import BanListStore
    from orchestrator.tests.fake_kite import SESSION, at_ist
    service, _, _, _ = _service(tmp_path, monkeypatch, symbols=10, watch=3)
    bans = BanListStore(service.store.database_path)
    bans.initialize()
    bans.set_ban_list([], SESSION, "MANUAL")
    service.ban_list = bans
    now = at_ist(SESSION, "11:00").astimezone(UTC)
    no_sqlite_on_the_loop(lambda: service.fast_pass(now), "the fast pass")
    assert service.state["ban_list"]["loaded"] is True


def test_slow_pass_store_reads_never_freeze_the_loop(tmp_path, monkeypatch):
    """slow_pass: latest_scan, daily bars per equity symbol and per F&O underlying, the ban status."""
    from orchestrator.tests.fake_kite import SESSION, at_ist
    service, kite, _, _ = _service(tmp_path, monkeypatch, symbols=10, watch=4)
    now = at_ist(SESSION, "11:01").astimezone(UTC)
    no_sqlite_on_the_loop(lambda: service.slow_pass(now), "the slow pass")
    assert kite.requests, "the pass ran (history was requested)"


def test_daily_refresh_store_calls_never_freeze_the_loop(tmp_path, monkeypatch):
    """refresh_daily (last_daily_session read, upsert_daily_bars write)."""
    from orchestrator.tests.fake_kite import SESSION
    service, _, names, _ = _service(tmp_path, monkeypatch, symbols=3, watch=1)
    tokens = {n: i + 1 for i, n in enumerate(names)}

    async def work():
        await service.refresh_daily(names, tokens, SESSION + timedelta(days=1))
        return await asyncio.to_thread(service.store.last_daily_session, names[0])

    last = no_sqlite_on_the_loop(work, "refresh_daily")
    assert last is not None


# ------------------------------------------------------------------------------- card facts, levels, universe
def _store_with_daily(tmp_path, symbols=("NIFTY_50",), sessions=120):
    from orchestrator.ideas.series import IST, Bar
    from orchestrator.ideas.store import IdeaStore
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    first = datetime(2026, 4, 1, 9, 15, tzinfo=IST)
    bars = [Bar(first + timedelta(days=i), 100 + i, 103 + i, 98 + i, 101 + i, 1e5) for i in range(sessions)]
    for symbol in symbols:
        store.upsert_daily_bars(symbol, bars)
    return store


def test_card_facts_daily_series_never_freezes_the_loop(tmp_path, monkeypatch):
    """Every pending entry card on /monitor and /inbox: card_risk.daily_series -> store.daily_bars."""
    from orchestrator.ideas import card_risk

    async def no_engine(symbol, timeout=3.0):
        return None
    monkeypatch.setattr(card_risk, "indicators", no_engine)
    store = _store_with_daily(tmp_path, ("NIFTY_50", "RELIANCE"))
    service = SimpleNamespace(store=store)

    async def work():
        return await card_risk.card_facts(
            service, subject={"kind": "OPTION", "contract": {"underlying": "NIFTY"}, "entry": 100.0, "stop": 80.0},
            idea={}, budget={"one_r": 1000}, cfg={"exposure": {"correlation_sessions": 20}}, og_cfg=None, day=None,
            positions=[{"underlying": "RELIANCE"}], positions_reason=None, sizing=None,
            now=datetime(2026, 10, 9, 5, 0, tzinfo=UTC))

    facts = no_sqlite_on_the_loop(work, "card_risk.daily_series")
    assert "stop_check" in facts


def test_levels_gather_store_calls_never_freeze_the_loop(tmp_path):
    """POST /levels: levels.gather -> last_daily_session / upsert_daily_bars / daily_bars."""
    from orchestrator.ideas import levels as lv
    from orchestrator.ideas.series import IST, Bar
    store = _store_with_daily(tmp_path, ("APLAPOLLO",))
    opened = datetime(2026, 10, 1, 10, 50, tzinfo=IST)

    class Market:
        async def catalogue(self):
            return [{"symbol": "APLAPOLLO", "exchange": "NSE", "segment": "NSE", "instrument_token": 7,
                     "provider_symbol": "NSE:APLAPOLLO", "underlying": "APLAPOLLO"}]

    async def history(token, interval, start, end):
        if interval == "day":   # the refresh: two more sessions, written with upsert_daily_bars
            return [Bar(datetime(2026, 9, 29, 9, 15, tzinfo=IST), 1, 2, 1, 2, 1),
                    Bar(datetime(2026, 9, 30, 9, 15, tzinfo=IST), 1, 2, 1, 2, 1)]
        return [Bar(opened - timedelta(minutes=1), 1, 1, 1, 2159.9, 1)]

    service = SimpleNamespace(watch_market=Market(), store=store, _history=history,
                              last_completed_session=lambda now: date(2026, 9, 30))
    req = {"kind": "OPTION", "underlying": "APLAPOLLO", "tradingsymbol": "APLAPOLLO26OCT2140PE", "side": "BUY",
           "entry": 51.0, "strike": 2140, "option_type": "PE", "expiry": "2026-10-27", "lot_size": 350,
           "opened_at": opened.isoformat()}
    ctx, spot, source, notes = no_sqlite_on_the_loop(lambda: lv.gather(service, req, opened), "levels.gather")
    assert ctx is not None and spot == 2159.9 and notes == []
    assert store.last_daily_session("APLAPOLLO") == date(2026, 9, 30)


def test_universe_snapshot_never_freezes_the_loop(tmp_path):
    """api.py: index_universe.snapshot() read its cached membership synchronously inside an async def."""
    from orchestrator.storage import Repository
    from orchestrator.universe import IndexUniverse
    repo = Repository(tmp_path / "o.sqlite3")
    repo.initialize()
    universe = IndexUniverse(client=None, repo=repo)   # a FRESH cached row: no network call
    row = {"members": [], "version": "v1", "fetched_at": datetime.now(UTC).isoformat(), "source": "test",
           "quality": "FRESH", "live_alert_eligible": True, "historical_effective_date": None}
    with repo.connect() as conn:
        conn.execute("INSERT INTO index_membership_snapshots VALUES (?,?,?)", ("v1", row["fetched_at"], json.dumps(row)))
    snap = no_sqlite_on_the_loop(universe.snapshot, "IndexUniverse.snapshot")
    assert snap["quality"] == "FRESH" and snap["version"] == "v1"


# ------------------------------------------------------------------- ideas/router.py: accept / decide / link routes
def _router_app(tmp_path, monkeypatch):
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    simulated_eligible_evidence(monkeypatch)
    import httpx
    from fastapi import FastAPI
    from market_observability.service_token import LOOPBACK_WRITE_HEADER
    from orchestrator.ideas import monitor
    from orchestrator.ideas.router import build_router
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.tests.test_monitor_links import Tracker, at
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)

    async def catalogue():
        return {"X": 1}, {}
    service = SimpleNamespace(state={}, ban_list=None, catalogue=catalogue,
                              watch_market=SimpleNamespace(catalogue=lambda: []))
    app = FastAPI()
    app.include_router(build_router(SimpleNamespace(trade_tracker_url="http://tracker.test"), service, store))

    def client():
        # T-1768: approve / reject need the web proxy's from-this-PC marker
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                                 headers={LOOPBACK_WRITE_HEADER: "1"})
    return client, store, tracker


def _post(client, path, json=None):
    async def work():
        async with client() as c:
            return await c.post(path, json=json)
    return work


def test_link_routes_never_freeze_the_loop(tmp_path, monkeypatch):
    """link enter / unlink / skip: link_or_404 (read) and link_transition (write) were sync helpers in async defs."""
    from orchestrator.tests.test_monitor_links import approve, make_idea, position
    client, store, tracker = _router_app(tmp_path, monkeypatch)
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    lid = link["link_id"]
    steps = [(f"/api/orchestrator/links/{lid}/enter", {"position_id": "p1", "note": "SIMULATED"}, "ENTERED"),
             (f"/api/orchestrator/links/{lid}/unlink", {"note": "SIMULATED wrong link"}, "WAITING_ENTRY"),
             (f"/api/orchestrator/links/{lid}/skip", {"note": "SIMULATED not taking it"}, "SKIPPED")]
    for path, body, state in steps:
        response = no_sqlite_on_the_loop(_post(client, path, body), path)
        assert response.status_code == 200, response.text
        assert response.json()["state"] == state


def test_reject_never_freezes_the_loop(tmp_path, monkeypatch):
    from orchestrator.tests.test_monitor_links import make_idea
    client, store, _ = _router_app(tmp_path, monkeypatch)
    created = store.save_ideas([make_idea("r", "X26OCT100CE", 1)])
    event_id = [c for c in created if c["payload"]["event_type"] == "IDEA"][0]["event_id"]
    response = no_sqlite_on_the_loop(
        _post(client, f"/api/orchestrator/inbox/{event_id}/reject", {"note": "SIMULATED"}), "reject")
    assert response.status_code == 200, response.text
    assert store.inbox.get(event_id)["status"] == "REJECTED"


def test_inbox_event_routes_never_freeze_the_loop(tmp_path, monkeypatch):
    """POST /inbox/events (Trade Tracker) and /inbox/personal-events: inbox.accept writes."""
    client, store, _ = _router_app(tmp_path, monkeypatch)
    now = datetime.now(UTC).isoformat()
    trade = {"event_id": "t1", "event_type": "TARGET_HIT", "mode": "ALERT", "underlying": "X",
             "tradingsymbol": "X26OCT100CE", "event_timestamp": now}
    personal = {"event_id": "p1", "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": "STOP_NEAR",
                "tradingsymbol": "X26OCT100CE", "underlying": "X", "message": "SIMULATED near the stop.",
                "event_timestamp": now}
    for path, body in (("/api/orchestrator/inbox/events", trade), ("/api/orchestrator/inbox/personal-events", personal)):
        response = no_sqlite_on_the_loop(_post(client, path, body), path)
        assert response.status_code == 200 and response.json()["status"] == "accepted", response.text
    assert store.inbox.get("t1") is not None and store.inbox.get("p1")["status"] == "ALERT_ONLY"


def test_approve_never_freezes_the_loop(tmp_path, monkeypatch):
    """approve: the inbox reads, risk.yaml and (stock ideas) the equity handoff's store.ideas read."""
    from orchestrator.ideas import monitor
    from orchestrator.tests.test_monitor_links import make_idea
    client, store, _ = _router_app(tmp_path, monkeypatch)
    # the lapse check already ran in a thread (its own test); skipped so this one checks approve's own reads
    monkeypatch.setattr(monitor, "check_before_approval", lambda *a, **k: None)
    created = store.save_ideas([make_idea("ap", "X26OCT100CE", 1)])
    event_id = [c for c in created if c["payload"]["event_type"] == "IDEA"][0]["event_id"]
    body = {"note": "SIMULATED", "override_reason": "SIMULATED: checked the chart and the quote myself"}
    response = no_sqlite_on_the_loop(
        _post(client, f"/api/orchestrator/inbox/{event_id}/approve?mode=live", body), "approve")
    assert response.status_code in (200, 409), response.text


def test_commit_backtest_gate_settings_never_read_sqlite_on_the_loop(tmp_path, monkeypatch):
    """_commit -> backtest_gate.enforce_mode -> load_settings -> (before T-878) resolve_drawdown_limit ->
    capital_snapshot._get: a SQLite read (500 ms busy wait, executescript) on the loop for every pass that found
    something. T-878 removed that read; enforce_mode still runs in a thread."""
    from orchestrator import capital_snapshot
    from orchestrator.storage import Repository
    from orchestrator.tests.test_monitor_links import at, make_idea
    service, _, _, _ = _service(tmp_path, monkeypatch, symbols=2, watch=1)
    repo = Repository(service.store.database_path)
    # (capital_snapshot._get creates its own table)
    capital_snapshot.bind(repo)
    capital_snapshot.reset_memory()
    try:
        created = no_sqlite_on_the_loop(
            lambda: service._commit([], [make_idea("c", "X26OCT100CE", 1)], at("10:05"), service.params(), {}, None),
            "_commit (backtest gate settings / capital snapshot)")
    finally:
        capital_snapshot.bind(None)
        capital_snapshot.reset_memory()
    assert created >= 1


# ------------------------------------------------------------------------------------------- suite-level probe
class LoopSqliteProbe:
    """Records every sqlite3 connect / execute made on a thread that is running an event loop, from Orchestrator
    code, and counts the ones made off the loop. TestClient runs the app's loop in its portal thread; sync (def)
    routes and asyncio.to_thread calls run in worker threads, which have no running loop, so they are not recorded."""

    def __init__(self, monkeypatch):
        import traceback
        self.hits: dict[str, str] = {}
        self.off_loop = 0   # Orchestrator SQLite calls on threads without a running loop (where they belong)
        real = sqlite3.connect
        probe = self

        def record():
            on_loop = asyncio._get_running_loop() is not None
            frames = [f for f in traceback.extract_stack()[:-2]
                      if "/orchestrator/" in f.filename.replace("\\", "/")
                      and "/orchestrator/tests/" not in f.filename.replace("\\", "/")]
            if frames and not on_loop:
                probe.off_loop += 1
            elif frames:
                key = " < ".join(f"{f.filename.replace(chr(92), '/').split('/orchestrator/')[-1]}:{f.name}"
                                 for f in reversed(frames[-4:]))
                probe.hits.setdefault(key, "".join(traceback.format_list(frames[-12:])))

        class Conn(sqlite3.Connection):
            def execute(self, *a, **k):
                record()
                return super().execute(*a, **k)

            def executemany(self, *a, **k):
                record()
                return super().executemany(*a, **k)

            def executescript(self, *a, **k):
                record()
                return super().executescript(*a, **k)

        def connect(*a, **k):
            record()
            k.setdefault("factory", Conn)
            return real(*a, **k)

        monkeypatch.setattr(sqlite3, "connect", connect)


# Explicit exemptions: "path/module.py:function" of any Orchestrator frame in the chain, each with its reason.
# Empty: none of the requests below is allowed to touch SQLite on the loop thread.
LOOP_SQLITE_EXEMPT: dict[str, str] = {}


def _unexpected(hits: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in hits.items() if not any(part in LOOP_SQLITE_EXEMPT for part in k.split(" < "))}


def _hits_text(hits: dict[str, str]) -> str:
    return "\n\n".join(f"{k}\n{v}" for k, v in hits.items())


def test_no_sqlite_on_the_event_loop_during_inbox_monitor_and_decide_requests(tmp_path, monkeypatch):
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    simulated_eligible_evidence(monkeypatch)
    """A representative desk session: /monitor, /inbox (live list and queue), an approve, a reject, a link skip, a
    Tracker event and the decision cycle (POST /refresh). Fails when any of them runs SQLite on the loop thread."""
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.ideas import monitor
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.tests.test_monitor_links import Tracker, approve, at, make_idea, position
    from orchestrator.tests.test_runtime import make_settings
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    monkeypatch.setattr(monitor, "check_before_approval", lambda *a, **k: None)
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    tracker = Tracker()
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    link = approve(store, make_idea("w", "X26OCT100CE", 1), "10:05")
    pending = []
    for name in ("a", "r"):
        created = store.save_ideas([make_idea(name, "X26OCT105CE", 2)])
        pending.append([c for c in created if c["payload"]["event_type"] == "IDEA"][0]["event_id"])
    with TestClient(create_app(settings)) as client:
        probe = LoopSqliteProbe(monkeypatch)   # after start-up: the requests are what is measured
        reasons = {"override_reason": "SIMULATED: checked the chart and the quote myself", "note": "SIMULATED"}
        calls = [client.get("/api/orchestrator/monitor"),
                 client.get("/api/orchestrator/inbox", params={"mode": "live", "limit": 200}),
                 client.get("/api/orchestrator/inbox", params={"mode": "live", "view": "queue", "limit": 50}),
                 client.post(f"/api/orchestrator/inbox/{pending[0]}/approve", json=reasons),
                 client.post(f"/api/orchestrator/inbox/{pending[1]}/reject", json={"note": "SIMULATED"}),
                 client.post(f"/api/orchestrator/links/{link['link_id']}/skip", json={"note": "SIMULATED"}),
                 client.post("/api/orchestrator/inbox/events", json={
                     "event_id": "t1", "event_type": "TARGET_HIT", "mode": "ALERT", "underlying": "X",
                     "tradingsymbol": "X26OCT100CE", "event_timestamp": datetime.now(UTC).isoformat()}),
                 client.post("/api/orchestrator/refresh")]
        monkeypatch.undo()
    statuses = [c.status_code for c in calls]
    assert all(s < 500 for s in statuses), statuses
    unexpected = _unexpected(probe.hits)
    assert not unexpected, "SQLite on the event loop:\n" + _hits_text(unexpected)


def test_signal_gateway_post_runs_no_sqlite_on_the_loop(tmp_path, monkeypatch):
    """POST /api/orchestrator/signals (signal engine, every 5-minute bar): evaluate read the session budget
    (accepted_today) and the F&O ban list synchronously on the loop. The probe catches it deterministically (a
    lock-hold test cannot: the thread hops before it absorb the hold)."""
    from orchestrator.tests.test_signal_router import Harness, payload
    from orchestrator.ideas import risk_gate
    import yaml
    monkeypatch.setattr(risk_gate, "load_config", lambda path=None: ({}, None))
    cfg = tmp_path / "signal_engine.yaml"
    cfg.write_text(yaml.safe_dump({"gateway": {"mode": "submit", "max_ideas_per_session": 3, "max_signal_age_min": 5},
                                   "rules": {"window": {"start": "09:30", "end": "14:30"}}}), encoding="utf-8")
    harness = Harness(tmp_path, cfg)
    probe = LoopSqliteProbe(monkeypatch)
    reply = harness.post(payload())
    monkeypatch.undo()
    assert reply.status_code == 200 and reply.json()["status"] == "accepted", reply.text
    unexpected = _unexpected(probe.hits)
    assert not unexpected, "SQLite on the event loop:\n" + _hits_text(unexpected)
