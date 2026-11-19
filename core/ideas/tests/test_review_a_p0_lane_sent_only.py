"""Review A F-1 (P0, 17 Nov 2026; live 16 Nov: all 13 options lane alerts of the session were held for the confirmation
step, never sent, and lapsed as "Ended"): a lane decision ALERTED is only HELD (alerts/service._hold_for_confirmation).
Only an alert that was sent, or is still confirming, counts against the once-a-day rules, the budgets and the caps; one
whose track ended NOT_CONFIRMED with nothing sent frees its level, its same-side slot, its scenario budget and its cap
slot, and the Desk says "Decided at 15:15, not sent: <reason>", never "Alert sent". Fixed instants, a real ideas store,
SIMULATED quotes and contracts. Each test fails on the code before the fix (every ALERTED row counted as an alert)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas.alerts import service
from ideas.clock import IST
from ideas.ideas import desk_why_none
from ideas.ideas.option_lane import check, fire, record, shock, watch
from ideas.ideas.store import IdeaStore
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 9)
CLOSE = datetime(2026, 11, 9, 15, 15, tzinfo=IST)
TATA = Contract("TATAPOWER26NOV360CE", 4242, "TATAPOWER", date(2026, 11, 24), 360.0, "CE", 1350, 0.05, "NFO")
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "spread_exit_passes": 2,
       "spread_ready_margin": 0.1, "error": None}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _trigger(family: str, source: str = fire.MY_STRATEGY, at: datetime = CLOSE, tid: str | None = None):
    return fire.Trigger(tid or f"t-{family}-{at:%H%M}", "TATAPOWER", "CE", family, source, None, at, 365.0, 325.0,
                        "No edge")


def _alerted(trigger, contract: Contract = TATA) -> record.Decision:
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 9.6, "oi_lots": 2300, "half_spread_pct": 0.26})
    return record.Decision(trigger, record.ALERTED, "Alert sent", trigger.bar_close_at + timedelta(seconds=10), 0.1,
                           contract=contract, verdict=verdict, entry=9.6, stop=7.9, targets=(11.3,))


def _strike(strike: float) -> Contract:
    return Contract(f"TATAPOWER26NOV{strike:g}CE", 4242 + int(strike), "TATAPOWER", date(2026, 11, 24), strike, "CE", 1350,
                    0.05, "NFO")


def _end_unsent(store, idea_id: str, at: datetime = CLOSE + timedelta(minutes=30)) -> None:
    """The held alert's idea ended before its re-check ever held: its track ends NOT_CONFIRMED, nothing sent."""
    with store.connect() as conn:
        service.close_track(conn, idea_id, DAY.isoformat(), at, "the premium fell through the stop")
        track = service.tracks(conn, DAY.isoformat(), [idea_id])[idea_id]
    assert track["state"] == "NOT_CONFIRMED" and not track["sent_at"]


def _mark_sent(store, idea_id: str) -> None:
    with store.connect() as conn:
        conn.execute("UPDATE alert_lifecycle SET state='READY', sent_at=? WHERE idea_id=?",
                     ((CLOSE + timedelta(seconds=25)).isoformat(), idea_id))


def test_a_held_my_strategy_alert_never_sent_frees_the_same_side_join(store):
    first = record.record(store, _alerted(_trigger("MY_EMA_9_20_30_BREAKOUT", at=CLOSE - timedelta(minutes=90))))
    assert first["state"] == record.ALERTED
    with store.connect() as conn:
        assert service.tracks(conn, DAY.isoformat(), [first["idea_id"]])[first["idea_id"]]["state"] == "CONFIRMING"
    # still confirming: a later signal on the same stock and side joins it (no second alert in flight)
    joined = record.record(store, _alerted(_trigger("MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS", at=CLOSE - timedelta(minutes=45))))
    assert joined["state"] == record.SAME_SIDE and joined["idea_id"] == first["idea_id"]
    _end_unsent(store, first["idea_id"])
    later = record.record(store, _alerted(_trigger("MY_STOCK_EMA_9_20_45_HOLD_3_SESSIONS")))
    assert later["state"] == record.ALERTED, "old code: SAME_SIDE, joined to an alert that was never sent"


def test_a_held_alert_that_ended_unsent_is_not_sent_and_its_level_is_tried_again(store):
    from ideas.tests.test_t3658_index_lane_owner_16_nov import DAY as LDAY, OPENED, _bars, _row, _win
    row, win = _row(), _win()
    first = fire.row_trigger(row, _bars(5), OPENED + timedelta(minutes=5, seconds=2), win, 5, LDAY)
    later = OPENED + timedelta(minutes=15, seconds=2)
    assert fire.row_trigger(row, _bars(15), later, win, 5, LDAY, {first.trigger_id: record.ALERTED}) is None
    retry = fire.row_trigger(row, _bars(15), later, win, 5, LDAY, {first.trigger_id: record.NOT_SENT})
    assert retry is not None and retry.trigger_id != first.trigger_id, "old code: an unsent alert ended the level"
    # the store names it so once its track ended never sent
    t = _trigger("INDEX_BREAKDOWN", source=watch.INDEX, tid="lvl-1")
    written = record.record(store, _alerted(t))
    assert record.decided_ids(store, DAY.isoformat())["lvl-1"] == record.ALERTED   # still confirming: the level waits
    _end_unsent(store, written["idea_id"])
    assert record.decided_ids(store, DAY.isoformat())["lvl-1"] == record.NOT_SENT


def test_budgets_and_caps_count_only_alerts_sent_or_confirming(store):
    # T-4054: one alert per contract, so each decision here is on its own strike (a second on one contract joins it)
    sent = record.record(store, _alerted(_trigger("SCENARIO_S3", source=record.SCENARIO, tid="s-1",
                                                  at=CLOSE - timedelta(minutes=60))))
    unsent = record.record(store, _alerted(_trigger("SCENARIO_S3", source=record.SCENARIO, tid="s-2",
                                                    at=CLOSE - timedelta(minutes=30)), contract=_strike(370.0)))
    confirming = record.record(store, _alerted(_trigger("SCENARIO_S3", source=record.SCENARIO, tid="s-3"),
                                               contract=_strike(380.0)))
    assert {sent["state"], unsent["state"], confirming["state"]} == {record.ALERTED}
    _mark_sent(store, sent["idea_id"])
    _end_unsent(store, unsent["idea_id"])
    session = DAY.isoformat()
    assert record.alerted_count(store, session) == 2, "old code: 3 (the unsent one too)"
    assert record.alerted_family_count(store, session, "SCENARIO_S3", "TATAPOWER", "CE") == 2
    assert [a["trigger_id"] for a in record.alerts_of(store, session)] == ["s-1", "s-3"]
    assert record.alert_counts(store, session) == {"decided": 3, "sent": 1, "confirming": 1, "not_sent": 1}
    # the shock cap reads decided_ids: an unsent shock is not one of the session's shocks
    decided = record.decided_ids(store, session)
    assert decided["s-2"] == record.NOT_SENT and decided["s-1"] == decided["s-3"] == record.ALERTED
    assert record.NOT_SENT in shock.RETRY_AFTER


def test_the_desk_row_of_an_unsent_decision_says_not_sent_never_alert_sent(store):
    written = record.record(store, _alerted(_trigger("MY_EMA_9_20_30_BREAKOUT")))
    (row,) = [r for r, _ in desk_why_none.lane_setups(record.session_setups(store, DAY.isoformat()), [])]
    assert row[desk_why_none.LANE_ROW_KEY]["status"] == "Confirming"
    assert "Alert sent" not in row[desk_why_none.LANE_ROW_KEY]["words"]
    _end_unsent(store, written["idea_id"])
    ((row, group),) = desk_why_none.lane_setups(record.session_setups(store, DAY.isoformat()), [])
    lane = row[desk_why_none.LANE_ROW_KEY]
    assert lane["status"] == "Not alerted", "old code: Ended"
    assert lane["words"] == "Decided at 15:15, not sent: the premium fell through the stop"
    assert group == desk_why_none.NOT_SENT_GROUP and group in desk_why_none.NOT_READY_WORDS
    _mark_sent(store, written["idea_id"])   # a sent one keeps its words
    (row,) = [r for r, _ in desk_why_none.lane_setups(record.session_setups(store, DAY.isoformat()), [])]
    assert row[desk_why_none.LANE_ROW_KEY]["status"] == "Ended"
    assert row[desk_why_none.LANE_ROW_KEY]["words"].startswith("Alerted; the idea has ended.")
