"""T-408: a planned restart must not raise WATCH_LOST (now a siren); a real loss of the positions read still does.

Live 8 Oct 2026: `marketmind update` at 12:44:33 and 12:58:10 IST restarted Athena and the Tracker together. The
Tracker's first poll after start (12:44:34, 12:58:31) and the old process's last poll during the stop (12:58:10) got
`ConnectError` from Athena and raised WATCH_LOST on the first failed read (journal: personal_positions_unavailable
error=ConnectError at each of those seconds).
"""
from __future__ import annotations

import asyncio
import os
from datetime import timedelta

import httpx
import pytest

from trade_tracker.personal_trades import PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker.tests.test_t400_alerts import NOW, Up, fill, open_b, row


class Down(Up):
    """Athena not listening (a restart) -> ConnectError, like the live journal."""

    def __init__(self):
        super().__init__()
        self.refused = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.refused and request.url.path.startswith("/broker/kite/"):
            raise httpx.ConnectError("connection refused", request=request)
        return super().handler(request)


def make(tmp_path, up, **cfg_overrides):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds, cfg.budget_refresh_seconds = "/api/orchestrator/inbox/personal-events", 0, 0
    cfg.maintenance_flag = tmp_path / "maintenance"   # never the machine's real flag
    for key, value in cfg_overrides.items():
        setattr(cfg, key, value)
    return repo, cfg, PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))


def poll(tracker, up, at):
    up.clock = at
    return asyncio.run(tracker.sync_once(at, price_alerts=True))


def lost(up):
    return [e for e in up.inbox if e["event_type"] == "WATCH_LOST"]


@pytest.fixture
def held(tmp_path):
    """A position stored by an earlier Tracker process (the one the deploy restarted)."""
    up = Down()
    open_b(up)
    repo, cfg, first = make(tmp_path, up)
    poll(first, up, NOW)
    assert first.positions(NOW)["items"][0]["status"] == "OPEN"
    up.inbox.clear()
    return tmp_path, up, repo, cfg


def test_restart_first_read_refused_raises_no_watch_lost(held):
    """12:44:34 / 12:58:31: a NEW Tracker process whose first poll finds Athena not listening yet."""
    tmp_path, up, repo, cfg = held
    restarted = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    up.refused = True
    poll(restarted, up, NOW + timedelta(seconds=1))
    poll(restarted, up, NOW + timedelta(seconds=4))      # still starting
    up.refused = False
    poll(restarted, up, NOW + timedelta(seconds=7))      # Athena up: read OK
    assert lost(up) == []
    assert restarted.positions(NOW)["items"][0]["status"] == "OPEN"


def test_planned_update_flag_suppresses_watch_lost_even_after_the_warm_up(held):
    """12:58:10: the old process's last poll while the update (maintenance flag present) stopped Athena."""
    tmp_path, up, repo, cfg = held
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    poll(tracker, up, NOW)                               # had a successful read (no warm-up protection left)
    flag = tmp_path / "maintenance"
    flag.write_text("update 2026-10-08T12:58:05+05:30\n", encoding="utf-8")
    up.refused = True
    for seconds in (60, 120, 180, 240):
        at = NOW + timedelta(seconds=seconds)
        os.utime(flag, (at.timestamp(), at.timestamp()))
        state = poll(tracker, up, at)
    assert lost(up) == []
    assert state["watch_lost_suppressed"].startswith("planned maintenance (update 2026-10-08")


def test_stale_maintenance_flag_does_not_silence_a_real_outage(held):
    tmp_path, up, repo, cfg = held
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    poll(tracker, up, NOW)
    flag = tmp_path / "maintenance"
    flag.write_text("manual 2026-10-08T08:00:00+05:30", encoding="utf-8")
    old = (NOW - timedelta(hours=2)).timestamp()
    os.utime(flag, (old, old))
    up.athena_down = True
    poll(tracker, up, NOW + timedelta(minutes=1))
    poll(tracker, up, NOW + timedelta(minutes=2))
    assert len(lost(up)) == 1


def test_real_outage_at_start_still_alerts_after_the_warm_up(held):
    """Kite session invalid from the start: no successful read ever; WATCH_LOST once the warm-up has passed."""
    tmp_path, up, repo, cfg = held
    restarted = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    up.athena_down = True
    for seconds in (0, 30, 60, 90):
        poll(restarted, up, NOW + timedelta(seconds=seconds))
    assert lost(up) == []                                 # inside the 120 s warm-up
    poll(restarted, up, NOW + timedelta(seconds=125))
    poll(restarted, up, NOW + timedelta(seconds=180))
    events = lost(up)
    assert len(events) == 1 and "Kite session not valid" in events[0]["message"]


def test_a_single_failed_read_is_not_an_outage_but_a_lasting_one_alerts_once(held):
    tmp_path, up, repo, cfg = held
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    poll(tracker, up, NOW)
    up.refused = True
    poll(tracker, up, NOW + timedelta(seconds=3))         # one blip
    up.refused = False
    poll(tracker, up, NOW + timedelta(seconds=6))
    assert lost(up) == []
    up.refused = True
    for seconds in (9, 12, 21, 42, 60, 90):
        poll(tracker, up, NOW + timedelta(seconds=seconds))
    assert len(lost(up)) == 1                             # >= 30 s and >= 2 failed reads, then once per outage


def test_empty_read_after_restart_does_not_close_until_confirmed(held):
    """An AVAILABLE but empty positions read with no fills confirming a close (Kite not ready after a restart) must
    not close the position on one read; a second consecutive read showing it gone does."""
    tmp_path, up, repo, cfg = held
    restarted = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    saved_rows, saved_fills = up.rows, up.fills
    up.rows, up.fills = [], []
    poll(restarted, up, NOW + timedelta(seconds=1))
    assert restarted.positions(NOW)["items"][0]["status"] == "OPEN"
    assert "PERSONAL_CLOSED" not in up.types()
    up.rows, up.fills = saved_rows, saved_fills          # it was a bad read: the position is still there
    poll(restarted, up, NOW + timedelta(seconds=4))
    up.rows, up.fills = [], []
    poll(restarted, up, NOW + timedelta(seconds=7))       # counter restarted by the good read
    assert "PERSONAL_CLOSED" not in up.types()
    poll(restarted, up, NOW + timedelta(seconds=10))      # second consecutive read showing it gone
    assert up.types().count("PERSONAL_CLOSED") == 1


def test_fills_confirmed_close_is_immediate(held):
    tmp_path, up, repo, cfg = held
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    up.rows = [row(0, 130.0)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1"), fill("SELL", 130.0, NOW + timedelta(seconds=2), "s1")]
    poll(tracker, up, NOW + timedelta(seconds=3))
    assert up.types().count("PERSONAL_CLOSED") == 1
