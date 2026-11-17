"""T-3549 (owner 14 Nov 2026): the user is never alerted and then has the alert removed. Fixed instants, SIMULATED
contracts and quotes, a real ideas store (migrations included). Each test fails on the code before T-3549:

* an options lane alert sounded at the candle close on one quote; the Desk's next pass (T-3489) turned its row to Watch
  with no record of when or why, and the alert's words changed in place ("No longer ready: ...");
* a READY_TO_TAKE sounded on the first Desk pass that said TAKE (no confirmation step);
* a closing fact of an idea moved its entry alerts to history at once (SUPERSEDED), even when the close itself was silent;
* there was no lifecycle state, no update history and no replay of it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas.alerts import lifecycle, service
from ideas.clock import IST
from ideas.ideas import desk_action
from ideas.ideas.option_lane import check, fire, record
from shared.contracts.option_contract import Contract
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 16)
CLOSE = datetime(2026, 11, 16, 10, 1, tzinfo=IST)         # the trigger candle closes 10:01 IST
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}
SBIN = Contract("SBIN26NOV800CE", 7777, "SBIN", date(2026, 11, 24), 800.0, "CE", 750, 0.05, "NFO")
SESSION = DAY.isoformat()


def at(hhmmss: str) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 11, 16, h, m, s, tzinfo=IST)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture(autouse=True)
def lifecycle_cfg(monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    monkeypatch.setattr(lifecycle, "load", lambda path=None: CFG)


def _lane_alert(store) -> dict:
    trigger = fire.Trigger("t-sbin-ce-1001", "SBIN", "CE", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, None, CLOSE,
                           805.0, 790.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 10.0, "oi_lots": 2300, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=8), 0.1, contract=SBIN,
                        verdict=verdict, entry=10.0, stop=8.0, targets=(13.0,), window_end=at("11:00:00"))
    return record.record(store, d)


def _row(store, event_id: str, ltp: float) -> dict:
    """The Desk's queue row of the lane alert with this pass's judged quote (card annotation's fields)."""
    item = store.inbox.get(event_id)
    item.update(liquidity={"verdict": "OK", "bid": ltp - 0.1, "ask": ltp + 0.1, "ltp": ltp, "spread_pct": 2.0},
                risk_gate={"checks": [{"name": "premium_chase", "status": "PASS"}]})
    return item


def _pass(store, rows: list[dict], now: datetime) -> dict:
    """One Desk worker pass: the one rule stamps the rows (desk_action.stamp), then the lifecycle (monitor_cards._stamp_desk)."""
    seen: list = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ideas.clock.now", lambda tz=None: now)
        desk_action.stamp({"items": rows}, {}, seen=seen)
        with store.connect() as conn:
            return service.lifecycle_in(conn, seen, now)


def _alerts(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT alert_id, kind, state, fired_at, producer_ref FROM alerts")]


def test_a_lane_alert_waits_for_confirmation_then_a_later_failure_is_an_update_and_nothing_is_deleted(store):
    out = _lane_alert(store)
    assert out["state"] == record.ALERTED
    assert _alerts(store) == [], "old code: the alert sounded at the candle close, before any re-check"
    ev = out["event_id"]
    _pass(store, [_row(store, ev, 10.2)], at("10:02:00"))                 # first passing re-check
    assert _alerts(store) == [], "one pass is not a confirmation"
    moved = _pass(store, [_row(store, ev, 10.3)], at("10:02:12"))         # second, 12 s later: confirmed, sounds
    assert moved == {"READY": 1}
    sent = _alerts(store)
    assert [(a["kind"], a["state"]) for a in sent] == [("NEW_IDEA", "FIRING")]
    sent_at = sent[0]["fired_at"]
    moved = _pass(store, [_row(store, ev, 7.5)], at("10:08:00"))          # premium through the stop 8.0
    assert moved == {"NO_LONGER_TAKEABLE": 1}
    after = _alerts(store)
    assert after == sent and after[0]["fired_at"] == sent_at, "the 10:02 alert stays as it was: nothing deleted"
    with store.connect() as conn:
        said = service.updates(conn, SESSION, record.stable_id("option_lane", "idea", "t-sbin-ce-1001"))
        shown = service.read(conn, open_only=True, now=at("10:08:30"))
        events = [r[0] for r in conn.execute("SELECT action FROM alert_events ORDER BY id")]
    assert [u["state"] for u in said] == ["READY", "NO_LONGER_TAKEABLE"]
    assert said[1]["words"].startswith("Was ready at 10:02. No longer takeable since 10:08: Premium")
    assert "through the stop" in said[1]["words"]
    assert len(shown) == 1 and shown[0]["lifecycle"]["state"] == "NO_LONGER_TAKEABLE", "still in the open list, updated"
    assert events[-1] == "UPDATE_NO_LONGER_TAKEABLE"
    # the feed's words follow the update, never Ready again on a WATCH row
    alert = {"event_type": "NEW_IDEA", "idea_id": shown[0]["idea_id"], "lifecycle": shown[0]["lifecycle"],
             "alert_detail": shown[0]["detail"]}
    desk_action.stamp_alert_verification([alert], {"items": [{**_row(store, ev, 7.5), "desk_action": "WATCH"}]})
    assert alert["verification"]["ready"] is False
    assert alert["verification"]["text"] == ("My strategy · No edge. Was ready at 10:02. No longer takeable since 10:08:"
                                             " Premium 7.50 is through the stop 8.00")   # its plain lines first (T-3110)
    # back above the stop for two passes: T-3554, a new READY episode linked to the first; T-4054 (owner 17 Nov 2026,
    # one contract = one alert): an update on the 10:02 alert, no second alert or sound
    _pass(store, [_row(store, ev, 10.4)], at("10:09:00"))
    moved = _pass(store, [_row(store, ev, 10.5)], at("10:09:15"))
    assert moved == {"READY": 1, "JOINED_CONTRACT": 1} and len(_alerts(store)) == 1


def test_a_row_that_fails_confirmation_never_sounds(store):
    out = _lane_alert(store)
    ev = out["event_id"]
    _pass(store, [_row(store, ev, 10.2)], at("10:02:00"))
    _pass(store, [_row(store, ev, 7.9)], at("10:02:05"))                  # through the stop before it confirmed
    _pass(store, [_row(store, ev, 10.2)], at("10:02:30"))                 # the count restarts here
    assert _alerts(store) == []
    store.inbox.lapse(ev, "lapsed: entry window passed", by="test")       # the row leaves the queue
    moved = _pass(store, [], at("10:02:40"))
    assert moved == {"NOT_CONFIRMED": 1} and _alerts(store) == [], "never sent, so nothing to take back"
    with store.connect() as conn:
        track = service.tracks(conn, SESSION)[record.stable_id("option_lane", "idea", "t-sbin-ce-1001")]
    assert track["state"] == "NOT_CONFIRMED" and track["words"].startswith("Never became ready")


def test_ready_to_take_needs_the_confirmation_step():
    obs = lifecycle.Observation("I-1", True, "Risk checks pass", "take")
    t, moves = lifecycle.step(None, obs, at("10:02:00"), CFG, SESSION, "READY_TO_TAKE")
    assert t["state"] == "CONFIRMING" and moves == [], "old code: READY_TO_TAKE on the first TAKE pass"
    t, moves = lifecycle.step(t, obs, at("10:02:04"), CFG, SESSION, "READY_TO_TAKE")
    assert moves == [], "two passes, but only 4 s: not yet"
    t, moves = lifecycle.step(t, obs, at("10:02:11"), CFG, SESSION, "READY_TO_TAKE")
    assert [m["state"] for m in moves] == ["READY"] and moves[0]["send"] is True


def test_a_silent_close_keeps_the_entry_alert_with_its_ended_update(store):
    from ideas.alerts.model import Fact
    with store.connect() as conn:
        entry = service.report_in(conn, Fact(kind="NEW_IDEA", subject="idea:I-SIM", severity="action", producer="T",
                                             producer_ref="en1", at=at("10:00:00"), entry=True, idea_id="I-SIM",
                                             category="OPTION_IDEA"), at("10:00:00"))
        service.report_in(conn, Fact(kind="IDEA_EXPIRED", subject="idea:I-SIM", severity="info", producer="T",
                                     producer_ref="x1", at=at("10:30:00"), idea_id="I-SIM", category="OPTION_IDEA"),
                          at("10:30:00"))
        row = service.get(conn, entry["alert_id"])
        said = service.updates(conn, SESSION, "I-SIM")
    assert row["state"] == "FIRING", "old code: RESOLVED / SUPERSEDED, gone from the list without a word"
    assert [u["state"] for u in said] == ["CLOSED"] and said[0]["words"] == "Ended 10:30: the idea expired"


def test_updates_are_append_only(store):
    import sqlite3
    with store.connect() as conn:
        service.close_track(conn, "I-X", SESSION, at("10:00:00"), "the stop was hit")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        with store.connect() as conn:
            conn.execute("DELETE FROM alert_updates")


def test_replay_of_a_recorded_day_gives_the_same_lifecycle_as_the_live_passes(store):
    """The same rule over the recorded Ideas verdict log (one row per change) as the live passes wrote."""
    verdicts = [{"idea_id": "I-R", "at": at("10:02:00").isoformat(), "verdict": "TAKE", "failing_check": "take",
                 "reason": "Risk checks pass", "label": "SBIN 800 CE"},
                {"idea_id": "I-R", "at": at("10:08:00").isoformat(), "verdict": "WATCH", "failing_check": "stopped",
                 "reason": "Premium 7.5 is through the stop 8"},
                {"idea_id": "I-Q", "at": at("10:03:00").isoformat(), "verdict": "TAKE", "failing_check": "take",
                 "reason": "Risk checks pass"},
                {"idea_id": "I-Q", "at": at("10:03:05").isoformat(), "verdict": "WATCH", "failing_check": "stopped",
                 "reason": "Premium through the stop"}]
    got = lifecycle.replay(verdicts, CFG, SESSION, end=at("15:30:00"))
    assert [(m["state"], m["at"][11:19]) for m in got["I-R"]["transitions"]] == [
        ("READY", "10:02:10"), ("NO_LONGER_TAKEABLE", "10:08:00"), ("EXPIRED", "15:30:00")]
    assert [m["state"] for m in got["I-Q"]["transitions"]] == ["NOT_CONFIRMED"], "a 5 s flip never sounds"
    # the live passes at the same instants write the same transitions
    live, track = [], None
    for when, ok, why in ((at("10:02:00"), True, "Risk checks pass"), (at("10:02:10"), True, "Risk checks pass"),
                          (at("10:08:00"), False, "Premium 7.5 is through the stop 8")):
        track, moves = lifecycle.step(track, lifecycle.Observation("I-R", ok, why, "take" if ok else "stopped"), when,
                                      CFG, SESSION, "")
        live += moves
    assert [m["words"] for m in live] == [m["words"] for m in got["I-R"]["transitions"][:2]]
