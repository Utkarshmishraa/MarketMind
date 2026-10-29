"""T-2183: the Tracker's STOP_NEAR is about the stop IN FORCE (level_sources.in_force, T-2050) and names its source.

Before: T-2139 moved the critical STOP_HIT onto the stop in force, but the STOP_NEAR branches (MIA's underlying
invalidation touched / one ATR away) were unchanged: with your broker GTT stop in force the ACTION alert (siren on the
web) still called MIA's invalidation "your stop" and quoted the loss at MIA's stop. Lead decision 29 Oct (same rule as
T-2139, industry practice: the warning is about the stop the trader runs): while MIA's rule stop is in force STOP_NEAR
names it ("the stop in force, the MIA rule stop 96.0"); with your plan / GTT stop in force a touch of MIA's invalidation
is the informational MIA_STOP_REACHED notice, and nearing it raises nothing. Long CE (invalidation below the spot) and
long PE (above). Fixed clock, mocked server, SIMULATED positions."""
from __future__ import annotations

from datetime import timedelta

import httpx

from orchestrator import alert_budget
from orchestrator.alerts.facts import from_inbox
from trade_tracker.personal_trades import MIA_STOP_REACHED
from trade_tracker.tests.test_t400_alerts import NOW, Up, env, gtt_stop, open_b, poll, row  # noqa: F401


def test_with_mias_stop_in_force_stop_near_names_the_stop_in_force_never_your_stop(env):
    tracker, up = env
    open_b(up, ltp=110.0)
    poll(tracker, up, NOW)
    up.spot, up.bar_close = 24939.98, {"15m": 24952.0}       # touched, no closed bar through
    poll(tracker, up, NOW + timedelta(minutes=1))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1
    msg = near[0]["message"]
    assert "the premium 110.0 is above the stop in force, the MIA rule stop 96.0" in msg
    assert "your stop" not in msg                             # old: "Watch it: a close through is your stop."
    assert (near[0]["stop_source"], near[0]["stop_in_force"]) == ("MIA_RULE", 96.0)


def test_with_mias_stop_in_force_one_atr_away_names_the_mia_rule_stop(env):
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    up.spot = 24978.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1
    assert "one average bar from the stop in force, the MIA rule stop 96.0" in near[0]["message"]
    assert "your stop" not in near[0]["message"]              # old: "one average bar from your stop."


def test_with_your_gtt_stop_in_force_nearing_mias_invalidation_is_no_stop_near(env):
    """T-2004's case (GTT 80 farther than MIA 96): old code raised STOP_NEAR (ACTION, siren) on MIA's invalidation and
    quoted the loss at MIA's 96 while the GTT 80 is the stop in force."""
    tracker, up = env
    up.gtts = [gtt_stop(80.0, 80.0)]
    open_b(up)
    poll(tracker, up, NOW)
    assert tracker.positions(NOW)["items"][0]["level_sources"]["in_force"]["source"] == "BROKER_GTT"
    up.spot = 24978.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_NEAR" not in up.types()
    assert MIA_STOP_REACHED not in up.types()                 # nearing a reference level is no event


def test_with_your_gtt_stop_in_force_a_touch_of_mias_invalidation_is_an_info_notice(env):
    tracker, up = env
    up.gtts = [gtt_stop(80.0, 80.0)]
    open_b(up, ltp=110.0)
    poll(tracker, up, NOW)
    up.spot, up.bar_close = 24939.98, {"15m": 24952.0}
    poll(tracker, up, NOW + timedelta(minutes=1))
    poll(tracker, up, NOW + timedelta(minutes=2))
    assert "STOP_NEAR" not in up.types() and "STOP_HIT" not in up.types()
    notes = [e for e in up.inbox if e["event_type"] == MIA_STOP_REACHED]
    assert len(notes) == 1                                    # once per level
    msg = notes[0]["message"]
    assert "touched MIA's underlying invalidation 24,940.00" in msg
    assert "your broker GTT stop 80.0 is the stop in force and still holds" in msg
    assert (notes[0]["stop_source"], notes[0]["stop_in_force"]) == ("BROKER_GTT", 80.0)
    fact = from_inbox({"event_id": notes[0]["event_id"], "status": "ALERT_ONLY", "category": "PERSONAL_TRADE",
                       "source": "TRACKER", "payload": notes[0], "event_at": notes[0]["event_timestamp"]},
                      alert_budget.load_config())
    assert fact.severity == alert_budget.INFO                 # no tier, no sound
    up.bar_close = {"15m": 24938.0}                           # the closed bar through: still MIA's level, a notice
    poll(tracker, up, NOW + timedelta(minutes=15))
    assert "STOP_HIT" not in up.types() and up.types().count(MIA_STOP_REACHED) == 2


class PutUp(Up):
    """A long PE: MIA's underlying invalidation 25,060 sits ABOVE the spot 25,000."""

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/orchestrator/levels":
            return httpx.Response(200, json={
                "status": "AVAILABLE", "label": "MIA rule levels", "stop": 96.0, "targets": [150.0, 170.0, 190.0],
                "underlying_invalidation": 25060.0, "setup_timeframe": "15m", "inputs": {"spot": 25000.0},
                "method": "test", "config_version": "t", "entry_price": 120.0,
                "trailing": {"mode": "off", "trailing_stop": 96.0, "moved": False, "state": {}},
                "risk": {"rupees_to_stop": 1560.0, "reward_risk_t1": 1.25}})
        return super().handler(request)


def test_a_long_put_is_directional_the_invalidation_above_the_spot(tmp_path):
    from trade_tracker.personal_trades import PersonalConfig, PersonalTracker
    from trade_tracker.storage import TradeRepository
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = PutUp()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    open_b(up)
    up.rows = [{**row(65, 121.5), "option_type": "PE"}]
    poll(tracker, up, NOW)
    up.spot = 24990.0                                          # moving away from the invalidation: nothing
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_NEAR" not in up.types()
    up.spot = 25022.0                                          # 38 pts (1 ATR) below 25,060
    poll(tracker, up, NOW + timedelta(minutes=2))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1 and "the stop in force, the MIA rule stop 96.0" in near[0]["message"]
