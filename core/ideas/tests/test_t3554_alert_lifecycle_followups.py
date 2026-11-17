"""T-3554 (alert lifecycle follow-ups of T-3549, owner 14 Nov 2026). Fixed instants, SIMULATED contracts and quotes, a
real ideas store (migrations included). Each test fails on the code before T-3554:

1. a READY alert kept no record of what it said and what it rested on (checks, quote and its time, contract, rule,
   valid until): the alert row's words could be read, its evidence could not;
2. a failing re-check for want of data (no live quote) was worded "No longer takeable", as if the setup had failed;
3. a setup that qualified again after NO_LONGER_TAKEABLE was a silent STILL_VALID on the old alert (no sound, no link),
   and after CLOSED / EXPIRED nothing at all;
7. the nightly paper-ledger rebuild replaced a session's figures with no word about the old value.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from ideas import desk_view, paper_ledger as pl, paper_scores
from ideas.alerts import lifecycle, service
from ideas.clock import IST
from ideas.ideas import desk_action, monitor_cards
from ideas.ideas.option_lane import check, fire, record
from shared.contracts.option_contract import Contract
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 16)
SESSION = DAY.isoformat()
CLOSE = datetime(2026, 11, 16, 10, 1, tzinfo=IST)
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}
SBIN = Contract("SBIN26NOV800CE", 7777, "SBIN", date(2026, 11, 24), 800.0, "CE", 750, 0.05, "NFO")
IDEA = record.stable_id("option_lane", "idea", "t-sbin-ce-1001")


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


def _lane_alert(store) -> str:
    trigger = fire.Trigger("t-sbin-ce-1001", "SBIN", "CE", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, None, CLOSE,
                           805.0, 790.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 10.0, "oi_lots": 2300, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=8), 0.1, contract=SBIN,
                        verdict=verdict, entry=10.0, stop=8.0, targets=(13.0,), window_end=at("11:00:00"))
    return record.record(store, d)["event_id"]


def _row(store, event_id: str, ltp: float | None, now: datetime) -> dict:
    """The Desk's queue row with this pass's judged quote; ``ltp`` None = no live quote this pass (NO_QUOTE)."""
    item = store.inbox.get(event_id)
    if ltp is None:
        item.update(liquidity={"verdict": "NO_QUOTE", "reasons": ["no quote from the feed"], "as_of": None},
                    risk_gate={"checks": [{"name": "premium_chase", "status": "SKIP", "reason": "no quote"}]})
    else:
        item.update(liquidity={"verdict": "OK", "bid": ltp - 0.1, "ask": ltp + 0.1, "ltp": ltp, "spread_pct": 2.0,
                               "as_of": (now - timedelta(seconds=1)).isoformat(), "source": "KITE"},
                    risk_gate={"checks": [{"name": "premium_chase", "status": "PASS", "reason": "within 20 %"}]})
    return item


def _pass(store, event_id: str, ltp: float | None, now: datetime) -> dict:
    seen: list = []
    rows = [_row(store, event_id, ltp, now)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ideas.clock.now", lambda tz=None: now)
        desk_action.stamp({"items": rows}, {}, seen=seen)
        with store.connect() as conn:
            return service.lifecycle_in(conn, seen, now)


def _alerts(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT alert_id, kind, title, detail_json, first_fired_at FROM alerts"
                                              " ORDER BY first_fired_at")]


def _ready(store, ev):
    _pass(store, ev, 10.2, at("10:02:00"))
    assert _pass(store, ev, 10.3, at("10:02:12")) == {"READY": 1}


# ── (1) the full message as sent, stored with the alert, append-only ─────────────────────────────────────────────────

def test_each_ready_stores_its_message_and_evidence_as_sent_and_it_cannot_be_changed(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    [sent] = _alerts(store)
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
        shown = service.read(conn, open_only=False, ids=[sent["alert_id"]], now=at("10:03:00"))
    assert msg["alert_id"] == sent["alert_id"] and msg["episode"] == 1 and msg["prev_alert_id"] is None
    assert msg["title"] == sent["title"] and msg["message"]["detail"] == json.loads(sent["detail_json"])
    assert msg["message"]["words"].startswith("Ready, verified at 10:02")
    ev_ = msg["evidence"]
    assert ev_["quote"]["ltp"] == 10.3 and ev_["quote"]["verdict"] == "OK"
    assert ev_["quote"]["as_of"] == (at("10:02:11")).isoformat(), "the judged quote's own time"
    assert ev_["contract"]["tradingsymbol"] == "SBIN26NOV800CE" and ev_["contract"]["lot_size"] == 750
    assert [c["name"] for c in ev_["checks_passed"]] == ["premium_chase"]
    assert ev_["levels"]["stop"] == 8.0 and ev_["levels"]["t1"] == 13.0
    assert ev_["strategy"]["source"] == fire.MY_STRATEGY
    assert ev_["confirmation"] == {"passes": 2, "ok_since": at("10:02:00").isoformat(),
                                   "confirmed_at": at("10:02:12").isoformat(), "confirm_passes": 2,
                                   "confirm_seconds": 10.0}
    assert ev_["valid_until"] == at("11:00:00").isoformat() and ev_["valid_until_basis"] == "entry window"
    assert shown[0]["sent_message"]["evidence"] == ev_, "one alert's own view carries what it said"
    for sql in ("UPDATE alert_sent_messages SET title='x'", "DELETE FROM alert_sent_messages"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            with store.connect() as conn:
                conn.execute(sql)


# ── (2) DATA_UNAVAILABLE: a data failure never reads as the setup failing ────────────────────────────────────────────

def test_a_missing_quote_after_ready_is_data_unavailable_not_no_longer_takeable(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    assert _pass(store, ev, None, at("10:05:00")) == {"DATA_UNAVAILABLE": 1}, "old code: NO_LONGER_TAKEABLE"
    assert _pass(store, ev, None, at("10:05:05")) == {}, "said once"
    with store.connect() as conn:
        said = service.updates(conn, SESSION, IDEA)
        shown = service.read(conn, open_only=True, now=at("10:05:10"))
    words = said[-1]["words"]
    assert said[-1]["state"] == "DATA_UNAVAILABLE"
    assert words.startswith("Was ready at 10:02. Data unavailable since 10:05: No live quote")
    assert "No longer takeable" not in words and "not re-checked" in words
    alert = {"event_type": "NEW_IDEA", "idea_id": IDEA, "lifecycle": shown[0]["lifecycle"],
             "alert_detail": shown[0]["detail"]}
    desk_action.stamp_alert_verification([alert], {"items": [{**_row(store, ev, None, at("10:05:10")),
                                                              "desk_action": "WATCH"}]})
    assert alert["verification"]["ready"] is False and "Data unavailable since 10:05" in alert["verification"]["text"]
    # data back, held through the confirmation: still takeable on the same alert, no second sound
    _pass(store, ev, 10.4, at("10:06:00"))
    assert _pass(store, ev, 10.4, at("10:06:12")) == {"STILL_VALID": 1}
    assert len(_alerts(store)) == 1
    # the setup itself failing is still said as such
    assert _pass(store, ev, 7.5, at("10:07:00")) == {"NO_LONGER_TAKEABLE": 1}


def test_only_missing_data_is_a_data_fault():
    opt = {"category": "OPTION_IDEA", "payload": {"kind": "OPTION"}}
    assert desk_action.data_fault({**opt, "liquidity": {"verdict": "NO_QUOTE"}}, "liquidity") is True
    assert desk_action.data_fault({**opt, "liquidity": {"verdict": "THIN"}}, "liquidity") is False
    assert desk_action.data_fault(opt, "no_price") is True
    assert desk_action.data_fault(opt, "stopped") is False


def test_desk_row_says_data_unavailable_in_plain_words(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    _pass(store, ev, None, at("10:05:00"))
    item = _row(store, ev, None, at("10:05:10"))
    desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    row = desk_view.idea_row(item, "items")
    assert row["status"] == "Data unavailable" and "Data unavailable since 10:05" in row["why"]


# ── (3) a later qualifying setup: a NEW, linked READY episode that sounds ────────────────────────────────────────────

def test_ready_again_after_no_longer_takeable_is_a_new_linked_alert_that_sounds(store, monkeypatch):
    # T-3687: desk_action.stamp judges the entry window on ideas.clock; pin it to the pass time, never the wall clock
    monkeypatch.setattr(desk_action.clk, "now", lambda tz=None: at("10:30:05"))
    ev = _lane_alert(store)
    _ready(store, ev)
    [first] = _alerts(store)
    assert _pass(store, ev, 7.5, at("10:08:00")) == {"NO_LONGER_TAKEABLE": 1}
    assert _pass(store, ev, 10.4, at("10:30:00")) == {}, "one pass is not a confirmation"
    item = _row(store, ev, 10.4, at("10:30:05"))      # TAKE again, not yet confirmed: never shown Ready
    desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    row = desk_view.idea_row(item, "items")   # T-3687: a sent alert stays in Act while it confirms again
    assert (row["status"], row["band"]) == ("Confirming again", desk_view.ACT)
    assert _pass(store, ev, 10.5, at("10:30:12")) == {"READY": 1}, "old code: a silent STILL_VALID"
    alerts = _alerts(store)
    assert len(alerts) == 2 and alerts[0] == first, "the first alert is untouched"
    second = alerts[1]
    detail = json.loads(second["detail_json"])
    assert second["kind"] == "READY_TO_TAKE" and second["title"].startswith("Ready again: ")
    assert detail["episode"] == {"number": 2, "previous_alert_id": first["alert_id"],
                                 "first_at": at("10:02:12").isoformat(),
                                 "words": "Ready again: second time today, first at 10:02"}
    with store.connect() as conn:
        said = service.updates(conn, SESSION, IDEA)
        shown = {a["alert_id"]: a for a in service.read(conn, open_only=True, now=at("10:31:00"))}
        msgs = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
    assert [(u["state"], u["episode"], u["alert_id"]) for u in said] == [
        ("READY", 1, first["alert_id"]), ("NO_LONGER_TAKEABLE", 1, first["alert_id"]),
        ("READY", 2, second["alert_id"])]
    assert said[-1]["words"] == "Ready again, verified at 10:30: second time today, first at 10:02"
    assert shown[first["alert_id"]]["lifecycle"]["state"] == "NO_LONGER_TAKEABLE", "the first keeps its own update"
    assert shown[second["alert_id"]]["lifecycle"]["state"] == "READY"
    assert [(m["episode"], m["prev_alert_id"]) for m in msgs] == [(1, None), (2, first["alert_id"])]
    # the Desk shows the link
    item = _row(store, ev, 10.5, at("10:31:00"))
    desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    row = desk_view.idea_row(item, "items")
    assert row["status"] == "Ready again" and "second time today, first at 10:02" in row["why"]
    ended = monitor_cards._stamp_lifecycle(store, {}, SESSION)
    assert ended[0]["status"] == "Ready again"


def test_after_closed_or_expired_a_later_setup_opens_a_new_episode():
    track, _ = lifecycle.step(None, lifecycle.Observation("I-1", True, "ok", "take"), at("10:02:00"), CFG, SESSION, "R")
    track, moves = lifecycle.step(track, lifecycle.Observation("I-1", True, "ok", "take"), at("10:02:10"), CFG, SESSION, "R")
    track["alert_id"] = "A1"
    for ended in (lifecycle.Observation("I-1", False, ended="the idea was withdrawn"),
                  lifecycle.Observation("I-1", False, expired="its entry window passed")):
        t, moves = lifecycle.step(dict(track), ended, at("10:20:00"), CFG, SESSION, "R")
        assert t["state"] in lifecycle.TERMINAL
        t, moves = lifecycle.step(t, lifecycle.Observation("I-1", True, "ok", "take"), at("10:40:00"), CFG, SESSION, "R")
        assert moves == [], "old code: terminal forever; now it re-confirms first"
        t, moves = lifecycle.step(t, lifecycle.Observation("I-1", True, "ok", "take"), at("10:40:10"), CFG, SESSION, "R")
        assert [m["state"] for m in moves] == ["READY"] and moves[0]["send"] is True
        assert t["episode"] == 2 and t["prev_alert_id"] == "A1" and t["alert_id"] is None
        assert moves[0]["words"] == "Ready again, verified at 10:40: second time today, first at 10:02"


# ── (7) the paper ledger rebuild labels revised figures with their old value ─────────────────────────────────────────

def _paper(idea_id: str, **over) -> dict:
    base = {"idea_id": idea_id, "session": SESSION, "provenance": "LIVE", "basis": "PAPER", "rule_version": "v1",
            "gate_verdict": "NONE", "targets_json": "[13.0]", "levels_valid": 1, "outcome": "T1_BEFORE_STOP",
            "status": "CLOSED", "exit_type": "TARGET_1_HIT", "entry_fill": 10.1, "exit_fill": 13.0, "gross_r": 1.45,
            "net_r": 1.2, "net_rupees_1_lot": 1800.0, "entry_at": at("10:02:00").isoformat()}
    return {**base, **over}


def test_a_rebuild_that_changes_a_figure_the_user_saw_labels_it_with_the_old_value(tmp_path, monkeypatch):
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    monkeypatch.setattr("ideas.clock.now", lambda tz=None: datetime(2026, 11, 16, 20, 0, tzinfo=IST))
    pl.write_session(ledger, SESSION, [_paper("I-1"), _paper("I-2", outcome="OPEN", status="OPEN", exit_type=None,
                                                               exit_fill=None, gross_r=None, net_r=None,
                                                               net_rupees_1_lot=None), _paper("I-3")], "c/3", "OK")
    monkeypatch.setattr("ideas.clock.now", lambda tz=None: datetime(2026, 11, 17, 20, 0, tzinfo=IST))
    out = pl.write_session(ledger, SESSION, [_paper("I-1", net_r=0.95, net_rupees_1_lot=1425.0), _paper("I-2")],
                           "c/4", "OK")
    assert out["revised"] == 3, "I-1 net R and net per lot; I-3 dropped. I-2 settling is not a revision"
    view = paper_scores.session_view(ledger, SESSION)
    rows = {r["idea_id"]: r for r in view["items"]}
    assert rows["I-1"]["revision_note"] == ("Revised 17 Nov: net R was +1.20 R, now +0.95 R; Revised 17 Nov: net per"
                                            " lot was ₹1,800, now ₹1,425")
    assert [(r["field"], r["old"], r["new"], r["costs_version"]) for r in rows["I-1"]["revisions"]] == [
        ("net_r", 1.2, 0.95, "c/4"), ("net_rupees_1_lot", 1800.0, 1425.0, "c/4")]
    assert "revision_note" not in rows["I-2"], "an OPEN row settling is the row finishing, not a revision"
    assert view["removed"][0]["idea_id"] == "I-3" and view["removed"][0]["revision_note"].startswith(
        "Removed 17 Nov: was t1 before stop, net +1.20 R")
    again = pl.write_session(ledger, SESSION, [_paper("I-1", net_r=0.95, net_rupees_1_lot=1425.0), _paper("I-2")],
                             "c/4", "OK")
    assert again["revised"] == 0, "a rerun on the same evidence revises nothing"
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        with ledger.connect() as conn:
            conn.execute("DELETE FROM paper_ledger_revisions")
