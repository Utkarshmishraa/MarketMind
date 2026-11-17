"""Owner 5 Nov 2026 (03:10, /trades NIFTY NOV 23450 CE: "calculation mismatch").

Live: the Targets & stop table listed Target 1 576.65 and Target 2 627.90 as targets to come under a stop in force of
594.30, while the events said "Target 1 hit 585.05", "Target 2 hit 629.05", "Trail moved 656.00" and "Trailing stop hit
587.30", and the verdict said "T1 reached: stop 594.30 · next T2 627.90". Root causes fixed here (mocked server / ideas
service, fixed clock):
  * an event's figure was the price that TRADED (or the trail's peak), shown as if it were the level: each event now
    carries `level` (the target reached, the stop moved to, the stop hit) beside `traded`;
  * the trail call let the ideas service recompute the levels, so R came from another stop (437.35 vs 436.10): the
    call now sends the tracked initial stop and targets;
  * the verdict read targets from the price NOW only and ignored a recorded stop hit: it reads the recorded hits.
Fails on the old code: no `level`, no `level_hits`, no tracked levels in the trail call, verdict "T1 reached".
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from trades.personal_rules import event_level, recorded_hits, verdict_for
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_personal_trades import Upstream

NOW = datetime(2026, 10, 5, 10, 0, tzinfo=IST)


@pytest.fixture
def setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def poll(tracker, upstream, at):
    upstream.clock = at
    asyncio.run(tracker.sync_once(at))


def view(tracker):
    return tracker.positions(NOW)["items"][0]


def test_events_quote_the_level_and_the_table_marks_reached_levels(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    upstream.ltp = 61.0                                     # T1 60.0 reached, trail to 54.25 (peak 61)
    poll(tracker, upstream, NOW + timedelta(minutes=5))
    poll(tracker, upstream, NOW + timedelta(minutes=6))
    upstream.ltp = 54.0                                     # through the trailed stop
    poll(tracker, upstream, NOW + timedelta(minutes=7))
    events = {e["type"]: e for e in view(tracker)["events"]}
    assert (events["TARGET_1_HIT"]["level"], events["TARGET_1_HIT"]["traded"]) == (60.0, 61.0)
    assert (events["TRAIL_MOVED"]["level"], events["TRAIL_MOVED"]["traded"]) == (54.25, 61.0)
    assert (events["TRAILING_STOP_HIT"]["level"], events["TRAILING_STOP_HIT"]["traded"]) == (54.25, 54.0)
    hits = view(tracker)["level_hits"]
    assert hits["targets_hit"] == 1 and hits["targets"][0]["level"] == 60.0 and hits["targets"][0]["at"]
    assert hits["stop"]["type"] == "TRAILING_STOP_HIT" and hits["stop"]["level"] == 54.25

    # the price comes back above the stop: the stop in force WAS hit (the chip's event), the verdict says so
    upstream.ltp = 58.0
    poll(tracker, upstream, NOW + timedelta(minutes=9))
    verdict = view(tracker)["verdict"]
    assert verdict["action"] == "EXIT" and verdict["reason"] == "STOP_HIT_RECORDED"     # old: HOLD (no target now)
    assert "54.25 was touched" in verdict["headline"] and "traded 54.00" in verdict["headline"]


def test_the_trail_call_sends_the_tracked_levels(setup):
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    upstream.ltp = 61.0
    poll(tracker, upstream, NOW + timedelta(minutes=5))
    poll(tracker, upstream, NOW + timedelta(minutes=6))
    trail = [b["trail_state"] for _, p, b in upstream.calls if p == "/api/ideas/levels" and b.get("trail_state")]
    assert trail and trail[0]["initial_stop"] == 42.0 and trail[0]["targets"] == [60.0, 65.0, 72.0]


def test_the_message_and_risk_now_say_the_same_net_at_the_stop(setup):
    """Check 4: the stop row's position figure is gross (before charges); 'keeps ₹x' is net of entry + exit charges and
    exit slippage; the stop-hit message quotes that same net (one function, daily_budget.leg_at_stop)."""
    tracker, upstream = setup
    poll(tracker, upstream, NOW)
    upstream.ltp = 61.0
    poll(tracker, upstream, NOW + timedelta(minutes=5))
    poll(tracker, upstream, NOW + timedelta(minutes=6))
    risk = view(tracker)["risk_now"]
    assert risk["stop"] == 54.25 and risk["gross_at_stop"] == round((54.25 - 51.0) * 700, 2)
    net = -risk["risk_at_stop"]
    assert net == pytest.approx(risk["gross_at_stop"] - risk["entry_charges"] - risk["exit_charges"]
                                - risk["exit_slippage"], abs=0.01)
    upstream.ltp = 54.0
    poll(tracker, upstream, NOW + timedelta(minutes=7))
    hit = next(e for e in view(tracker)["events"] if e["type"] == "TRAILING_STOP_HIT")
    assert f"₹{net:,.2f} net of charges and slippage" in hit["message"]


def test_event_level_reads_events_stored_before_the_level_key():
    """The live trade's stored events (no `level`): targets from the rule levels at the time, the trail's new stop,
    the trailed stop from the trail detail. Never the traded price."""
    levels = {"targets": [576.65, 627.9, 681.15]}
    assert event_level({"event_type": "TARGET_1_HIT", "price": 585.05, "levels": levels}) == 576.65
    assert event_level({"event_type": "TARGET_2_HIT", "price": 629.05, "levels": levels}) == 627.9
    assert event_level({"event_type": "TRAIL_MOVED", "price": 656.0, "new_stop": 594.3}) == 594.3
    assert event_level({"event_type": "TRAILING_STOP_HIT", "price": 587.3, "stop_source": "MIA_RULE",
                        "detail": {"trail": {"stop": 594.3}}}) == 594.3
    assert event_level({"event_type": "TARGET_1_HIT", "price": 111.0, "plan_basis": "USER_PLAN"}) is None
    assert event_level({"event_type": "PERSONAL_OPENED", "price": 514.8}) is None


def live_leg(ltp, events):
    return {"ltp": ltp, "anchor_entry": 519.6, "avg_price": 519.6, "quantity": 65, "lots": 1, "events": events,
            "levels": {"stop": 436.1, "targets": [576.65, 627.9, 681.15], "trailing_stop": 593.35},
            "level_sources": {"in_force": {"stop": 593.35, "source": "MIA_RULE"}}}


def ev(kind, at, level, traded):
    return {"type": kind, "at": at, "level": level, "traded": traded}


def test_the_verdict_counts_recorded_targets_and_names_the_next_one():
    events = [ev("TARGET_1_HIT", "2026-11-04T03:47:17+00:00", 576.65, 585.05),
              ev("TARGET_2_HIT", "2026-11-04T03:52:29+00:00", 627.9, 629.05)]
    out = verdict_for(live_leg(621.75, events))
    assert out["reason"] == "TARGET_REACHED_SINGLE_LOT"
    assert out["headline"].startswith("T2 reached") and "next T3 681.15" in out["headline"]   # old: T1 · next T2
    hits = recorded_hits(events)
    assert hits["targets_hit"] == 2 and hits["stop"] is None


def test_the_verdict_of_the_live_trade_after_its_trailing_stop_hit():
    events = [ev("TARGET_1_HIT", "2026-11-04T03:47:17+00:00", 576.65, 585.05),
              ev("TARGET_2_HIT", "2026-11-04T03:52:29+00:00", 627.9, 629.05),
              ev("TRAILING_STOP_HIT", "2026-11-04T04:47:27+00:00", 593.35, 587.3)]
    out = verdict_for(live_leg(621.75, events))
    assert out["action"] == "EXIT" and out["reason"] == "STOP_HIT_RECORDED"
    # T-3910: the price is back above the stop: "touched", with the time and the price now (was "Exit — ... was hit")
    assert out["headline"] == ("The trailing stop 593.35 was touched Wed 10:17 (traded 587.30); LTP now 621.75 is back "
                               "above it")
    # a stop hit on another stop than the one in force now (e.g. you set your own stop after it) is history only
    moved = {**live_leg(621.75, events), "level_sources": {"in_force": {"stop": 600.0, "source": "USER_PLAN"}}}
    assert verdict_for(moved)["reason"] != "STOP_HIT_RECORDED"
    assert datetime(2026, 11, 4, 4, 47, 27, tzinfo=timezone.utc).astimezone(IST).strftime("%a %H:%M") == "Wed 10:17"
