"""T-3114 (review of the T-3092 merge, 6 Nov 2026): Ready fails closed; the direction line has its own key; a hidden tab never
waits for a build and holds no lease; a bad idea_flow block costs only the flow control. SIMULATED rows, fixed clock; no Kite,
no orders. Each test fails on the code before the change."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
import yaml

from ideas import alert_budget
from ideas.alerts import facts
from ideas.ideas import desk_action, desk_snapshot, monitor_cards, read_views
from ideas.tests.test_t1380_monitor_snapshot import FakeClock
from ideas.tests.test_t2252_offmarket_reads import IN_SESSION, _snapshot, _spin
from ideas.tests.test_t3092_every_idea_notifies import _row

NOW = datetime(2026, 11, 6, 5, 0, tzinfo=timezone.utc)   # 10:30 IST
READY = {"ready": True, "text": "Ready, verified"}


# ---- Ready fails closed
def test_a_ready_alert_with_no_card_today_is_no_longer_ready():
    said = desk_action.alert_verification("READY_TO_TAKE", None, READY)   # old: the stored Ready, as it was when it fired
    assert said["ready"] is False and said["text"].startswith("No longer ready: ")
    assert desk_action.alert_verification("READY_TO_TAKE", None, None)["ready"] is False


def test_no_kind_keeps_a_stored_ready_without_a_row_but_other_stored_words_stay():
    assert desk_action.alert_verification("ACTIVATED", None, READY)["ready"] is False
    stored = {"ready": False, "text": "Not verified: held by the backtest"}
    assert desk_action.alert_verification("IDEA", None, stored) == stored


# ---- the direction line's own key; a viewer's body drops it (web test)
def _lanes(**over) -> dict:
    return {"items": [{**_row("IDEA"), "exposure": {"status": "NONE"}, "desk_action": "WATCH", **over}]}


def _exposure() -> dict:
    return {"i1": {"direction": "bullish", "place": 2, "held": 2, "text": "2nd bullish idea open now; you hold 2 bullish positions."}}


def test_the_direction_line_never_overwrites_the_correlated_exposure_block():
    lanes, alert = _lanes(), {"event_type": "IDEA", "idea_id": "i1"}
    desk_action.stamp_idea_flow([alert], lanes, _exposure(), None)
    row = lanes["items"][0]
    assert row["exposure"] == {"status": "NONE"}                     # old: the string, read as 'Related: UNAVAILABLE'
    assert row["direction_exposure"].startswith("2nd bullish")
    assert alert["direction_exposure"].startswith("2nd bullish") and alert["direction"] == "bullish"
    assert "exposure" not in alert


def test_the_direction_line_reaches_the_desk_list_and_the_alerts_view():
    lanes, alert = _lanes(), {"event_type": "IDEA", "idea_id": "i1"}
    desk_action.stamp_idea_flow([alert], lanes, _exposure(), None)
    row = lanes["items"][0]
    kept = read_views.desk_row(row)                                  # old: DESK_DETAIL_KEYS cut it with the block
    assert kept["direction_exposure"].startswith("2nd bullish") and "exposure" not in kept
    view = read_views.alerts_view({"alerts": [alert], "queue": {"items": [row]}})
    assert view["alerts"][0]["direction_exposure"].startswith("2nd bullish")
    assert view["queue"]["items"][0]["direction_exposure"].startswith("2nd bullish")


@pytest.mark.parametrize("lane", ["blocked", "held", "watch"])
def test_an_idea_in_any_lane_gives_its_alert_the_card_for_the_rail(lane):
    row = {**_row("ACTIVATED", price=121.5, detail={"stop": 100.0, "evidence": "not sent"}), "risk_1_lot": {"text": "Risk 1 lot: 2,380", "n": 1}}
    alert = {"event_type": "ACTIVATED", "idea_id": "i1"}
    desk_action.stamp_idea_flow([alert], {lane: [row]}, {}, None)
    view = read_views.alerts_view({"alerts": [alert]})["alerts"][0]   # old: no card, view=alerts lists queue.items only
    assert view["card"] == {"event_id": row["event_id"], "risk_1_lot": {"text": "Risk 1 lot: 2,380"},
                            "payload": {"event_type": "ACTIVATED", "price": 121.5, "detail": {"stop": 100.0}}}


# ---- a hidden tab's read
def test_a_hidden_read_in_session_is_served_the_kept_snapshot_and_holds_no_lease(monkeypatch):
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    state = {"version": "v1", "builds": 0}
    gate: dict = {}
    snap, _writes = _snapshot(bus, lambda: IN_SESSION, state, gate)
    key = ("live", None)

    async def scenario():
        await snap.serve(key, "alerts", hidden=True)              # nothing kept yet: the first read waits, as any read
        assert state["builds"] == 1 and key not in snap.viewed    # old: no such argument; every read renewed the lease
        clock.offset = 600.0
        state["version"] = "v2"
        bus.change("inbox_changed", ["e1"])                       # a change too: the wake-up follows the build
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(key, "alerts", hidden=True))
        await _spin()
        assert read.done(), "a hidden read waited for a full build"
        _body, _etag, how, meta = read.result()
        assert how == "kept" and meta["version"] == "v1" and meta["age_seconds"] == 600
        assert state["builds"] == 2 and key not in snap.viewed and snap.stats["hidden_kept"] == 1
        changes = []
        bus.add_listener(lambda body: changes.append(body.get("type")))
        gate["event"].set()
        await _spin()
        assert "monitor_changed" in changes                       # the tab is told: the next read is the new body
        visible = await snap.serve(key, "alerts")
        assert visible[2] == "unchanged" and visible[3]["version"] == "v2" and key in snap.viewed
    asyncio.run(scenario())


def test_a_visible_read_in_session_after_a_change_hint_still_waits_for_the_build(monkeypatch):
    """T-3280: an aged build with no hint since is served kept to a visible read too (test_t3280_monitor_aged_kept.py);
    after a change hint the visible read waits, as the hidden one does not."""
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    state = {"version": "v1", "builds": 0}
    gate: dict = {}
    snap, _writes = _snapshot(bus, lambda: IN_SESSION, state, gate)

    async def scenario():
        await snap.serve(("live", None), "alerts")
        clock.offset = 600.0
        bus.change("alert_raised", ["idea-1"])
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(("live", None), "alerts"))
        await _spin()
        assert not read.done()
        gate["event"].set()
        assert (await read)[2] == "rebuilt"
    asyncio.run(scenario())


# ---- config and stamping failures never take down the feed
class _Store:
    @staticmethod
    def live_ideas_today(_day):
        return []


def test_a_stamping_failure_keeps_the_feed_and_no_alert_says_ready(monkeypatch):
    alert = {"event_type": "READY_TO_TAKE", "idea_id": "i1", "alert_detail": {"verification": READY}}
    def broken(*_a, **_k):
        raise RuntimeError("SIMULATED")
    monkeypatch.setattr(desk_action, "stamp_alert_verification", broken)
    monkeypatch.setattr(desk_action, "stamp_idea_flow", broken)
    monitor_cards._stamp_idea_alerts(_Store(), [alert], {}, [], NOW)        # old: raised through the whole monitor build
    assert alert["verification"]["ready"] is False


def _config(tmp_path, mutate) -> dict:
    raw = yaml.safe_load(alert_budget.ALERTS_CONFIG.read_text(encoding="utf-8"))
    mutate(raw)
    path = tmp_path / "alerts.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return alert_budget.load_config(path)


@pytest.mark.parametrize("mutate", [
    lambda raw: raw["idea_flow"].update(rank_weights={"low_cost": "not a number"}),   # old: ValueError out of load_config
    lambda raw: raw["idea_flow"].update(rank_weights=["a", "list"]),               # old: AttributeError
    lambda raw: raw["idea_flow"].update(window_seconds=-5),                        # old: every alert critical
    lambda raw: raw.pop("idea_flow"),                                              # old: every alert critical
], ids=["bad_weight", "weights_not_a_map", "bad_window", "missing"])
def test_a_bad_idea_flow_costs_only_the_flow_control(tmp_path, mutate):
    cfg = _config(tmp_path, mutate)
    assert cfg["idea_flow"] is None and cfg["critical_events"]
    assert alert_budget.public_policy(cfg, NOW)["idea_flow"] is None      # the browser then rings every idea
    fact = facts.from_inbox(_row("IDEA"), cfg, NOW)
    assert fact.severity == "action" and fact.detail["fired"] == {"tier": "action"}   # old: critical, or no config at all


def test_a_broken_tier_block_still_invalidates_the_config(tmp_path):
    with pytest.raises(alert_budget.AlertConfigError):
        _config(tmp_path, lambda raw: raw.pop("tiers"))
