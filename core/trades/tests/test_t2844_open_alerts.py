"""T-2844 (live 5 Nov 2026 09:15:00, BANKNIFTY NOV 55700 CE carried from 4 Nov): STOP_NEAR "BANKNIFTY 55,381.65 touched
the invalidation 55,536.32 ... the premium 848.4" while BANKNIFTY opened near 57,100; one second later the same leg showed
T1-T3 hit at 1,371.3. Root causes (fixed clock, mocked server / signal engine / ideas service, SIMULATED positions):
  * the tick path checked on the underlying quote STORED by an earlier pass (the pre-open read) and never re-checked its
    age: a quote is now used only while its own price time is within the stale limit and of today's session, else it
    is read again;
  * the first packet of a session repeats the previous session's last trade under today's exchange timestamp, and a
    REST last_price before the first trade is Kite's close_price: no price alert (STOP_NEAR, STOP_HIT, TARGET_n_HIT,
    TRAIL_MOVED) until the premium is a trade of today's session.
And the trail after a gap: a target reached since the last trail answer is a rung of the target ladder
(ideas levels.trailing_step), asked even when the peak is not one trail step past the last trail level.
Each test fails on the old code."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import httpx
import pytest

from trades.live_ticks import LiveTick
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_t400_alerts import NOW, Up, env, fill, open_b, poll, row  # noqa: F401

DAY2_OPEN = datetime(2026, 10, 9, 9, 15, tzinfo=IST)   # Friday, the next session's open


def carried(up, ltp):
    """The leg bought on 8 Oct (NOW - 5 min), held into 9 Oct."""
    open_b(up, ltp=ltp)
    up.rows[0]["overnight_quantity"] = 65


def tick(ltp, at, traded):
    return {7: LiveTick(7, ltp, at, at, "KITE_EXCHANGE_TIME", traded)}


def test_first_tick_after_the_open_never_uses_the_pre_open_underlying_quote(env):
    tracker, up = env
    carried(up, ltp=121.5)
    poll(tracker, up, NOW)                                    # opened 8 Oct
    up.spot = 24939.98                                        # the pre-open read touches the invalidation 24,940
    poll(tracker, up, DAY2_OPEN - timedelta(seconds=10))      # 09:14:50: no alert before the open; quote stored
    assert "STOP_NEAR" not in up.types()
    up.spot, up.clock = 25210.0, DAY2_OPEN                    # the index opened far above
    at = DAY2_OPEN + timedelta(milliseconds=300)
    asyncio.run(tracker.on_ticks(tick(121.0, DAY2_OPEN, DAY2_OPEN), at))
    assert "STOP_NEAR" not in up.types()                      # old: STOP_NEAR on the stored 24,939.98


def test_a_fresh_underlying_touch_at_the_open_still_warns(env):
    tracker, up = env
    carried(up, ltp=121.5)
    poll(tracker, up, NOW)
    poll(tracker, up, DAY2_OPEN - timedelta(seconds=10))
    up.spot, up.clock = 24939.98, DAY2_OPEN
    asyncio.run(tracker.on_ticks(tick(121.0, DAY2_OPEN, DAY2_OPEN), DAY2_OPEN + timedelta(milliseconds=300)))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1 and "NIFTY 24,939.98 touched the rule stop on the underlying 24,940.00" in near[0]["message"]


def test_a_tick_repeating_the_previous_sessions_trade_raises_no_price_alert(env):
    tracker, up = env
    carried(up, ltp=121.5)
    poll(tracker, up, NOW)
    up.clock = DAY2_OPEN
    yesterday = NOW.replace(hour=15, minute=29)
    asyncio.run(tracker.on_ticks(tick(95.0, DAY2_OPEN, yesterday), DAY2_OPEN + timedelta(milliseconds=300)))
    assert up.types().count("STOP_HIT") == 0                  # old: STOP_HIT on 95.0 (stop 96.0), yesterday's trade
    first_trade = DAY2_OPEN + timedelta(seconds=1)
    asyncio.run(tracker.on_ticks(tick(160.0, first_trade, first_trade), first_trade + timedelta(milliseconds=200)))
    assert "TARGET_1_HIT" in up.types() and "STOP_HIT" not in up.types()


def test_a_rest_price_equal_to_the_previous_close_is_no_trade_of_today(env):
    tracker, up = env
    open_b(up, ltp=121.5)
    poll(tracker, up, NOW)
    up.rows = [{**row(65, 160.0), "close_price": 160.0}]
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "TARGET_1_HIT" not in up.types()                   # old: T1 on Kite's previous close
    up.rows = [{**row(65, 160.5), "close_price": 160.0}]
    poll(tracker, up, NOW + timedelta(minutes=2))
    assert "TARGET_1_HIT" in up.types()


class TrailUp(Up):
    """The ideas service answers the trail with a small stand-in of levels.trailing_step: stop 96, entry 120 (R 24),
    step 0.5 R, lock 0.75 R, targets 150 / 170 / 190 and the target ladder."""

    def __init__(self):
        super().__init__()
        self.trail_calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/ideas/levels":
            return super().handler(request)
        body = json.loads(request.content)
        state = body.get("trail_state") or {}
        if state:
            self.trail_calls.append(state)
        stop, level = state.get("stop") or 96.0, state.get("trail_level")
        peak, hit = state.get("peak") or 0.0, int(state.get("targets_hit") or 0)
        best, moved = stop, False
        if peak >= (level or 120.0) + 12.0 and peak - 18.0 > best:
            best, level = peak - 18.0, peak
        ladder = (120.0 if hit == 1 else [150.0, 170.0, 190.0][hit - 2]) if hit else None
        if ladder is not None and ladder > best:
            best = ladder
        moved = best > stop
        return httpx.Response(200, json={
            "status": "AVAILABLE", "label": "rule levels", "stop": 96.0, "targets": [150.0, 170.0, 190.0],
            "underlying_invalidation": 24940.0, "setup_timeframe": "15m", "inputs": {"spot": 25000.0},
            "method": "test", "config_version": "t", "entry_price": 120.0,
            "trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "moved": moved, "trailing_stop": best,
                         "state": {"peak": peak or None, "stop": best, "trail_level": level, "notices": 0,
                                   "targets_hit": hit}},
            "risk": {"rupees_to_stop": 1560.0, "reward_risk_t1": 1.25}})


@pytest.fixture
def trail_env(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = TrailUp()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler)), up


def moves(tracker):
    """T-3194: a trail move stays in the position's History (it is no longer delivered as an alert)."""
    with tracker.repo.connect() as conn:
        rows = conn.execute("SELECT payload FROM personal_events WHERE type='TRAIL_MOVED' ORDER BY at, rowid").fetchall()
    return [json.loads(r[0])["new_stop"] for r in rows]


def test_a_target_reached_below_the_next_trail_step_still_moves_the_stop_to_its_ladder_rung(trail_env):
    tracker, up = trail_env
    up.rows = [row(65, 121.5)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1")]
    for minute, ltp in ((0, 121.5), (1, 151.0), (2, 165.0)):
        up.rows = [row(65, ltp)]
        poll(tracker, up, NOW + timedelta(minutes=minute))
    assert moves(tracker) == [133.0, 147.0]                        # trailed at 151 and 165
    up.rows = [row(65, 171.0)]                                # T2 170 reached; 171 < 165 + one step (177)
    poll(tracker, up, NOW + timedelta(minutes=3))
    assert moves(tracker) == [133.0, 147.0, 150.0]                 # old: no trail call, the stop stayed 147
    calls = len(up.trail_calls)
    poll(tracker, up, NOW + timedelta(minutes=4))             # the same targets are asked about once
    assert len(up.trail_calls) == calls


# ── after an add (live 5 Nov 11:03 NIFTY 24500 CE): one open risk everywhere, the add priced from its own fills ──

def test_an_add_waits_for_its_fills_and_says_its_own_price_and_the_one_open_risk(env):
    tracker, up = env
    open_b(up, ltp=121.5)
    poll(tracker, up, NOW)
    # the positions read shows the add before the trade journal holds its fill: Kite's net average only
    up.rows = [row(130, 135.0, avg=125.0)]
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "POSITION_ADDED" not in up.types()                 # old: "Added 1 lot at 130.00" (from two averages)
    up.fills.append(fill("BUY", 140.0, NOW + timedelta(minutes=1), "b2"))
    poll(tracker, up, NOW + timedelta(minutes=2))
    added = [e for e in up.inbox if e["event_type"] == "POSITION_ADDED"]
    assert len(added) == 1 and added[0]["price"] == 140.0 and "Added 1 lot at 140.00" in added[0]["message"]
    view = tracker.positions(NOW + timedelta(minutes=2))["items"][0]
    assert view["avg_price"] == 130.0                         # fills FIFO: (120 + 140) / 2
    one = view["risk_now"]["risk_at_stop"]
    assert one is not None and added[0]["open_risk_at_stop"] == one
    assert f"Open risk now ₹{one:,.2f}" in added[0]["message"]
    assert view["risk"]["rupees_to_stop"] == one              # old: the ideas service's entry figure 1,560
    assert view["risk"]["rupees_to_stop_at_entry"] == 1560.0


def test_every_closed_leg_says_how_it_closed(env):
    from trades.personal_config import close_kind_of
    tracker, up = env
    open_b(up, ltp=121.5)
    poll(tracker, up, NOW)
    up.rows = [row(0, 130.0)]
    up.fills.append(fill("SELL", 130.0, NOW + timedelta(minutes=1), "s1"))
    poll(tracker, up, NOW + timedelta(minutes=2))
    closed = [p for p in tracker.positions(NOW, "all")["items"] if p["status"] == "CLOSED"]
    assert [p["close_kind"] for p in closed] == ["EXIT_FILLS"]          # old: None
    trades = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert [t["close_kind"] for t in trades] == ["EXIT_FILLS"]
    # a record closed before T-2844 says it from its exit basis
    assert close_kind_of({"status": "CLOSED", "exit_price_basis": "LAST_POLLED_LTP"}) == "NOT_IN_ACCOUNT"
    assert close_kind_of({"status": "OPEN"}) is None
