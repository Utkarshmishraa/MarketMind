"""T-3485 (review 13 Nov 2026): the trades service ran its SQLite reads / writes and JSON hydration inside async paths
(the positions sync's stored-sale repair and _apply, deliver_pending, local_pass, the per-leg checks of personal_levels),
so a slow database froze the whole event loop: no tick, no heartbeat, no page read while it waited. Now that work runs
on a worker thread (asyncio.to_thread), in the same order, inside the same lock, through Repository.connect().

A repository whose connect() takes SLOW_S (a database held by another writer), and an asyncio heartbeat that ticks
every few milliseconds: during a pass the heartbeat never stops for a whole connect. Fails on the old code (every
connect blocked the loop for SLOW_S). Mocked server (SIMULATED), fixed clock."""
from __future__ import annotations

import asyncio
import time
from contextlib import contextmanager

import httpx
import pytest

from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import NOW, Upstream

SLOW_S = 0.15        # one slow connect
BEAT_S = 0.005       # the heartbeat's tick
MAX_GAP_S = 0.1      # a heartbeat gap this long means the loop was blocked by a connect


class SlowRepository(TradeRepository):
    """The tracker's repository; once ``slow`` is set every connect() first waits SLOW_S (blocking its thread)."""
    slow = False

    @contextmanager
    def connect(self):
        if self.slow:
            time.sleep(SLOW_S)
        with super().connect() as conn:
            yield conn


@pytest.fixture
def env(tmp_path):
    repo = SlowRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler))
    tracker.initialize()
    return tracker, upstream, repo


async def heartbeat_during(work) -> tuple[float, int]:
    """(the longest gap between heartbeat ticks, ticks) while ``work()`` runs."""
    gaps: list[float] = []
    done = asyncio.Event()

    async def beat():
        last = time.perf_counter()
        while not done.is_set():
            await asyncio.sleep(BEAT_S)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    task = asyncio.create_task(beat())
    await asyncio.sleep(BEAT_S * 2)
    try:
        await work()
    finally:
        done.set()
        await task
    return max(gaps), len(gaps)


def test_a_positions_sync_keeps_the_event_loop_ticking_while_the_database_is_slow(env):
    tracker, upstream, repo = env
    upstream.clock, upstream.fills = NOW, []
    repo.slow = True
    gap, ticks = asyncio.run(heartbeat_during(lambda: tracker.sync_once(NOW, price_alerts=False)))
    assert tracker.state["last_sync_status"] == "OK" and tracker.state["opened"] == 1   # the pass did its work
    assert gap < MAX_GAP_S, f"the loop stopped for {gap:.3f} s"                         # old: >= SLOW_S per connect
    assert ticks > 10


def test_delivering_the_inbox_keeps_the_event_loop_ticking(env):
    tracker, upstream, repo = env
    upstream.clock, upstream.fills = NOW, []
    asyncio.run(tracker.sync_once(NOW, price_alerts=False))      # opens one leg; its OPENED event is delivered
    upstream.inbox.clear()
    with repo.connect() as conn:
        conn.execute("UPDATE personal_events SET delivered=0")
    repo.slow = True
    gap, _ = asyncio.run(heartbeat_during(tracker.deliver_pending))
    assert len(upstream.inbox) == 1 and gap < MAX_GAP_S, f"the loop stopped for {gap:.3f} s"
    with repo.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM personal_events WHERE delivered=0").fetchone()[0] == 0


def test_a_legs_checks_around_the_price_rules_keep_the_event_loop_ticking(env, monkeypatch):
    tracker, upstream, repo = env
    upstream.clock, upstream.fills = NOW, []
    asyncio.run(tracker.sync_once(NOW, price_alerts=False))
    (pos,) = tracker._stored_open().values()

    async def no_levels(*_a, **_k):   # the price rules themselves are not this test (their own suites)
        return None

    monkeypatch.setattr(tracker, "_check_levels", no_levels)
    repo.slow = True

    async def check():
        async with tracker._client() as client:
            await tracker._check(client, pos, NOW)

    gap, _ = asyncio.run(heartbeat_during(check))
    assert gap < MAX_GAP_S, f"the loop stopped for {gap:.3f} s"
