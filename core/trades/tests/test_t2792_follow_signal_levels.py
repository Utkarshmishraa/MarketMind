"""T-2792 (owner decision 5 Nov 2026 06:35: "held trades follow the latest MarketMind signal levels").

Before, a held leg's levels stayed anchored to its first entry (trade-analysis conclusion 8): a newer signal plan on the
same contract (its T2 627.90 -> 640.10, its stop trailed up) never reached the Tracker. Now the Tracker asks the ideas
service for the latest ACTIVE signal plan every plan_recheck_seconds and: applies changed targets and a TIGHTER stop
(recorded "Targets and stop updated HH:MM · ..."), refuses a looser stop (recorded, ignored), lets your own plan win, and
keeps the levels of a leg with no open signal (said plainly). Mocked server and ideas service, fixed clock; SIMULATED
prices, no Kite, no orders. Fails on the old code: no signal-plan read, no LEVELS_UPDATED, levels never move."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import httpx
import pytest

from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.signal_levels import LEVELS_UPDATED, SIGNAL_STOP_NOT_APPLIED
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import NOW, Upstream

PATH = "/api/ideas/signal-plan"
SIGNAL_AT = NOW.replace(hour=9, minute=50).isoformat()   # 09:50 IST, the signal the leg follows


class SignalUpstream(Upstream):
    """Upstream with the ideas service's signal plan (None = NO_SIGNAL)."""

    def __init__(self):
        super().__init__()
        self.plan: dict | None = {"stop": 42.0, "targets": [60.0, 65.0, 72.0]}   # the leg's own levels at first
        self.down = False                                                         # the signal-plan read fails (503)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == PATH:
            self.calls.append((request.method, request.url.path, dict(request.url.params)))
            assert request.method == "GET" and request.url.params["tradingsymbol"] == "APLAPOLLO26OCT2140PE"
            if self.down:
                return httpx.Response(503)
            if self.plan is None:
                return httpx.Response(200, json={"status": "NO_SIGNAL", "reasons": ["no open signal"]})
            return httpx.Response(200, json={"status": "ACTIVE", "idea_id": "I-SIM", "signal_at": SIGNAL_AT,
                                             "levels_at": SIGNAL_AT, **self.plan})
        return super().handler(request)


@pytest.fixture
def setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = SignalUpstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def poll(tracker, upstream, at):
    upstream.clock = at
    asyncio.run(tracker.sync_once(at))


def view(tracker):
    return tracker.positions(NOW)["items"][0]


def of(tracker, kind):
    return [e for e in view(tracker)["events"] if e["type"] == kind]


def test_a_changed_signal_plan_is_recorded_and_applied_and_later_hits_use_it(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    assert upstream.count(PATH) == 1
    item = view(tracker)
    assert item["levels"]["targets"] == [60.0, 65.0, 72.0] and not of(tracker, LEVELS_UPDATED)   # same levels: no event
    assert item["levels"]["source"]["text"] == "from the 09:50 signal"

    upstream.plan = {"stop": 45.0, "targets": [60.0, 68.0, 75.0]}                     # the signal moved T2 / T3 and the stop up
    poll(tracker, upstream, NOW + timedelta(seconds=10))                               # inside the recheck interval
    assert upstream.count(PATH) == 1
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    item = view(tracker)
    assert item["levels"]["targets"] == [60.0, 68.0, 75.0]                              # old: [60, 65, 72] forever
    assert item["levels"]["current_stop"] == 45.0 and item["level_sources"]["in_force"]["stop"] == 45.0
    assert item["levels"]["stop"] == 42.0                                                # trade R: the stop at entry
    [event] = of(tracker, LEVELS_UPDATED)
    assert event["summary"] == ("Targets and stop updated 10:01 · T2 65.00 → 68.00 · T3 72.00 → 75.00 · "
                                "stop 42.00 → 45.00")
    poll(tracker, upstream, NOW + timedelta(minutes=2))                                # the same plan again: no new event
    assert len(of(tracker, LEVELS_UPDATED)) == 1

    upstream.ltp = 66.0                                                                  # past the OLD T2 65, short of the new 68
    poll(tracker, upstream, NOW + timedelta(minutes=3))
    hits = {e["type"]: e["level"] for e in view(tracker)["events"] if e["type"].startswith("TARGET_")}
    assert hits == {"TARGET_1_HIT": 60.0}, "the old T2 65.00 must not fire after the update"
    upstream.ltp = 68.5
    poll(tracker, upstream, NOW + timedelta(minutes=4))
    hits = {e["type"]: e["level"] for e in view(tracker)["events"] if e["type"].startswith("TARGET_")}
    assert hits == {"TARGET_1_HIT": 60.0, "TARGET_2_HIT": 68.0}


def test_a_looser_signal_stop_is_refused_and_recorded(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    upstream.plan = {"stop": 40.0, "targets": [60.0, 65.0, 72.0]}                     # below the long's stop 42: looser
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    item = view(tracker)
    assert item["levels"]["current_stop"] == 42.0 and item["level_sources"]["in_force"]["stop"] == 42.0
    assert not of(tracker, LEVELS_UPDATED)
    [event] = of(tracker, SIGNAL_STOP_NOT_APPLIED)
    assert "signal stop ₹40.00 not applied: looser than your stop in force ₹42.00" in event["summary"]


def test_your_own_stop_wins_over_signal_levels(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    pid = view(tracker)["id"]
    tracker.set_plan(pid, 44.0, now=NOW + timedelta(seconds=30))
    asked = upstream.count(PATH)
    upstream.plan = {"stop": 47.0, "targets": [61.0, 66.0, 73.0]}
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    item = view(tracker)
    assert upstream.count(PATH) == asked                                                 # not even asked
    assert item["level_sources"]["in_force"] == {"stop": 44.0, "source": "USER_PLAN", "label": "your plan stop"}
    assert item["levels"]["targets"] == [60.0, 65.0, 72.0] and item["levels"]["current_stop"] == 42.0
    assert item["levels"]["source"]["kind"] == "YOUR_PLAN"
    assert not of(tracker, LEVELS_UPDATED) and not of(tracker, SIGNAL_STOP_NOT_APPLIED)


def test_a_trade_with_no_signal_keeps_its_levels_said_plainly(setup):
    tracker, upstream = setup
    upstream.plan = None
    poll(tracker, upstream, NOW)
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    item = view(tracker)
    assert upstream.count(PATH) == 2
    assert item["levels"]["targets"] == [60.0, 65.0, 72.0] and item["levels"]["current_stop"] == 42.0
    assert item["levels"]["source"]["text"] == ("set at entry; no open MarketMind signal on this contract, so they stay "
                                                "as they are")
    assert not of(tracker, LEVELS_UPDATED)


def test_an_unreachable_ideas_service_changes_nothing(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    upstream.plan, upstream.down = {"stop": 45.0, "targets": [61.0]}, True
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    item = view(tracker)
    assert upstream.count(PATH) == 2
    assert item["levels"]["targets"] == [60.0, 65.0, 72.0] and item["levels"]["current_stop"] == 42.0
    assert item["levels"]["source"]["kind"] == "SIGNAL" and not of(tracker, LEVELS_UPDATED)


def test_owner_5nov_1620_the_ended_note_is_added_once_not_on_every_recheck():
    """Live 5 Nov 16:20: the Targets & stop card read 'Levels from the 14:07 signal (that signal is no longer open; the
    levels stay)' repeated 50 times: ended_source appended the note on every recheck."""
    from datetime import datetime, timedelta
    from trades import signal_levels as sl
    from trades.personal_trades import IST
    now = datetime(2026, 11, 5, 15, 0, tzinfo=IST)
    src = {"kind": "SIGNAL", "text": "from the 14:07 signal", "at": now.isoformat()}
    for k in range(5):
        src = sl.ended_source(src, now + timedelta(minutes=k))
    assert src["text"] == "from the 14:07 signal (that signal is no longer open; the levels stay)"
    # a source already stored with repeats (the live rows) is cleaned to one note
    dirty = {"kind": "SIGNAL", "ended_at": "2026-11-05T14:30:00+05:30", "text": "from the 14:07 signal" + " (that signal is no longer open; the levels stay)" * 3}
    clean = sl.ended_source(dirty, now)
    assert clean["text"].count("no longer open") == 1 and clean["ended_at"] == "2026-11-05T14:30:00+05:30"


def test_t2957_a_signal_replacing_extended_targets_recounts_the_targets_reached():
    """5 Nov: a leg past its extended T6 took a new signal with three targets above its best price, but kept
    targets_hit 6, so its verdict read 'every target reached'. Old code: no recount (targets_hit stayed 6)."""
    from trades import signal_levels as sl
    assert sl.targets_still_hit(6, [110.0, 125.0, 140.0], "BUY", 118.0) == 1      # only T1 at or below the best price
    assert sl.targets_still_hit(6, [130.0, 140.0, 150.0], "BUY", 118.0) == 0
    assert sl.targets_still_hit(1, [100.0, 105.0], "BUY", 120.0) == 1             # never more than before
    assert sl.targets_still_hit(6, [90.0, 80.0, 70.0], "SELL", None) == 3        # a short leg only loses the excess
    assert sl.targets_still_hit(None, [1.0], "BUY", None) == 0
