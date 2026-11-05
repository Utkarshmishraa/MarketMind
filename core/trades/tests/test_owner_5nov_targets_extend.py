"""Owner 5 Nov 2026 13:05 ("NIFTY NOV 24500 CE and one other: the target levels are not updated in real time, showing
old targets already passed long back"): a held leg that passed its last target kept T1-T3 (all reached at 09:15) as its
only targets for hours, the verdict said "every target reached" and nothing moved. Now the plan extends on a grid of
+1 R steps beyond the last target (config/ideas.yaml exits.extend_targets, R = first entry - stop at entry), recorded
once as TARGETS_EXTENDED, extended hits recorded like any target, the ladder moves the stop, an add keeps the R basis
and a MarketMind signal on the contract replaces the extension. Mocked server and ideas service, fixed clock,
SIMULATED prices; no Kite, no orders. Each test fails on the old code (no extension: the targets stay 150/170/190)."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest

from trades import target_extension
from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from trades.tests.test_t400_alerts import NOW, Up, fill, poll, row  # entry 120, stop 96 (R 24), targets 150/170/190

PLAN = "/api/ideas/signal-plan"


class LadderUp(Up):
    """The ideas service with the trail switched on and a stand-in of levels.trailing_step's target ladder on the
    targets the Tracker sends (after T1 the entry, after Tn the target T(n-1)); no premium trail, so every stop move
    here is the ladder's. ``plan`` is the signal plan of the contract (None: no signal)."""

    def __init__(self):
        super().__init__()
        self.plan: dict | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == PLAN:
            if self.plan is None:
                return httpx.Response(200, json={"status": "NO_SIGNAL", "reasons": ["no open signal"]})
            at = self.clock.isoformat()
            return httpx.Response(200, json={"status": "ACTIVE", "idea_id": "I-SIM", "signal_at": at, "levels_at": at,
                                             **self.plan})
        if request.url.path != "/api/ideas/levels":
            return super().handler(request)
        state = json.loads(request.content).get("trail_state") or {}
        stop, hit, targets = state.get("stop") or 96.0, int(state.get("targets_hit") or 0), state.get("targets") or []
        ladder = (120.0 if hit == 1 else targets[hit - 2]) if hit else None
        best = max(stop, ladder) if ladder is not None else stop
        return httpx.Response(200, json={
            "status": "AVAILABLE", "label": "rule levels", "stop": 96.0, "targets": [150.0, 170.0, 190.0],
            "underlying_invalidation": 24940.0, "setup_timeframe": "15m", "inputs": {"spot": 25000.0},
            "method": "test", "config_version": "t", "entry_price": 120.0,
            "trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "moved": best > stop, "trailing_stop": best,
                         "state": {"peak": state.get("peak"), "stop": best, "notices": 0, "targets_hit": hit}},
            "risk": {"rupees_to_stop": 1560.0, "reward_risk_t1": 1.25}})


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = LadderUp()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler)), up


def at_price(tracker, up, minute, ltp, qty=130, avg=120.0):
    up.rows = [row(qty, ltp, avg=avg)]
    poll(tracker, up, NOW + timedelta(minutes=minute))
    return tracker.positions(NOW + timedelta(minutes=minute))["items"][0]


def opened(up, qty=130):
    up.rows = [row(qty, 121.5)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1", qty=qty)]


def of(view, kind):
    return [e for e in view["events"] if e["type"] == kind]


def test_the_config_is_read_from_the_exits_block():
    assert target_extension.load_config() == {"step_r": 1.0, "count": 3, "tick": 0.05}


def test_every_target_reached_extends_the_plan_in_one_r_steps(env):
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)
    view = at_price(tracker, up, 1, 200.0)                      # through T1-T3 (150 / 170 / 190) at once
    assert view["levels"]["targets"] == [150.0, 170.0, 190.0, 214.0, 238.0, 262.0]   # old: [150, 170, 190]
    assert view["levels"]["extended"]["from_n"] == 4 and view["levels"]["extended"]["r"] == 24.0
    assert view["levels"]["extended"]["label"] == "extended (+1 R steps after the last target)"
    [event] = of(view, target_extension.TARGETS_EXTENDED)
    assert event["summary"] == "Targets extended 10:01 · T4 214.00 · T5 238.00 · T6 262.00"
    assert "not a signal" in event["message"]
    assert view["level_hits"]["targets_hit"] == 3
    assert view["verdict"]["action"] != "EXIT"                  # old: "Exit — every target reached (T3 190.00)"
    assert "next T4 214.00 (extended)" in view["verdict"]["headline"]
    assert view["levels"]["current_stop"] == 170.0              # the ladder after T3: T2
    view = at_price(tracker, up, 2, 205.0)                      # nothing new: the extension is recorded once
    assert len(of(view, target_extension.TARGETS_EXTENDED)) == 1 and len(view["levels"]["targets"]) == 6


def test_a_later_extended_hit_is_recorded_and_moves_the_ladder_then_extends_again(env):
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)
    at_price(tracker, up, 1, 200.0)
    view = at_price(tracker, up, 2, 215.0)                      # T4 214 reached
    hit = [h for h in view["level_hits"]["targets"] if h["n"] == 4]
    assert hit and hit[0]["level"] == 214.0 and hit[0]["traded"] == 215.0
    assert view["levels"]["current_stop"] == 190.0              # ladder after T4: T3
    assert len(of(view, target_extension.TARGETS_EXTENDED)) == 1
    view = at_price(tracker, up, 3, 263.0)                      # T5 238 and T6 262: every target again
    assert view["levels"]["targets"][6:] == [286.0, 310.0, 334.0]
    assert view["levels"]["extended"]["from_n"] == 4            # one extension block, grown
    assert [e["summary"] for e in of(view, target_extension.TARGETS_EXTENDED)][-1] == \
        "Targets extended 10:03 · T7 286.00 · T8 310.00 · T9 334.00"
    assert view["levels"]["current_stop"] == 238.0              # ladder after T6: T5


def test_a_gap_past_extended_rungs_records_them_reached_and_keeps_three_ahead(env):
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)
    view = at_price(tracker, up, 1, 250.0)
    assert view["levels"]["targets"][3:] == [214.0, 238.0, 262.0, 286.0, 310.0]
    assert view["level_hits"]["targets_hit"] == 5
    [event] = of(view, target_extension.TARGETS_EXTENDED)
    assert event["summary"] == ("Targets extended 10:01 · T4–T5 214.00–238.00 already passed · T6 262.00 · "
                                "T7 286.00 · T8 310.00")
    assert view["levels"]["current_stop"] == 214.0              # ladder after T5: T4


def test_an_add_keeps_the_r_of_the_first_entry(env):
    tracker, up = env
    opened(up, qty=65)
    at_price(tracker, up, 0, 121.5, qty=65)
    up.fills.append(fill("BUY", 160.0, NOW + timedelta(minutes=1), "b2"))
    view = at_price(tracker, up, 1, 165.0, qty=130, avg=140.0)  # an add at 160: average 140
    assert view["avg_price"] == 140.0
    view = at_price(tracker, up, 2, 200.0, qty=130, avg=140.0)
    # R from the first entry 120 - stop 96 = 24 (from the average 140 it would be 44: T4 234)
    assert view["levels"]["targets"][3:] == [214.0, 238.0, 262.0]
    assert view["levels"]["extended"]["r"] == 24.0


def test_a_signal_on_the_contract_replaces_the_extension_and_stops_it(env):
    tracker, up = env
    opened(up)
    at_price(tracker, up, 0, 121.5)
    at_price(tracker, up, 1, 200.0)
    up.plan = {"stop": 180.0, "targets": [230.0, 250.0, 270.0]}   # a MarketMind signal appears on the contract
    view = at_price(tracker, up, 3, 205.0)
    assert view["levels"]["targets"] == [230.0, 250.0, 270.0]
    assert view["levels"]["extended"] is None
    assert view["levels"]["source"]["kind"] == "SIGNAL"


def test_no_extension_while_a_signal_is_followed_or_before_every_target_is_reached():
    cfg = {"step_r": 1.0, "count": 3, "tick": 0.05}
    pos = {"side": "BUY", "anchor_entry": 120.0, "targets_hit": 3, "tradingsymbol": "X",
           "levels": {"status": "AVAILABLE", "stop": 96.0, "targets": [150.0, 170.0, 190.0]}}
    assert target_extension.extend(pos, 200.0, NOW, cfg)["targets"][3:] == [214.0, 238.0, 262.0]
    assert target_extension.extend({**pos, "levels_source": {"kind": "SIGNAL"}}, 200.0, NOW, cfg) is None
    ended = {"kind": "SIGNAL", "ended_at": NOW.isoformat()}
    assert target_extension.extend({**pos, "levels_source": ended}, 200.0, NOW, cfg) is not None
    assert target_extension.extend({**pos, "targets_hit": 2}, 200.0, NOW, cfg) is None
    assert target_extension.extend(pos, 200.0, NOW, None) is None


def test_a_short_leg_extends_below_and_never_to_zero():
    cfg = {"step_r": 1.0, "count": 3, "tick": 0.05}
    pos = {"side": "SELL", "anchor_entry": 100.0, "targets_hit": 3, "tradingsymbol": "X",
           "levels": {"status": "AVAILABLE", "stop": 130.0, "targets": [80.0, 70.0, 60.0]}}
    out = target_extension.extend(pos, 55.0, NOW, cfg)
    assert out["targets"][3:] == [30.0]                         # 60 - 30 = 30; 0 is no target
