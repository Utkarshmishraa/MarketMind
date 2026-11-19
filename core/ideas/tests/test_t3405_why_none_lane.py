"""T-3405 (live 12 Nov 2026: the Desk said 'No setups today yet' while 6 My strategy signals had fired): why_none counted
only the rows still in the queue. An options lane alert whose idea ended lapses out of it, and a trigger not alerted for
a trading check is an alert-only row that never enters it, so neither was a setup. The session's lane triggers
(option_lane.record.session_setups) with no queue row are now counted. Fixture store and rows, fixed clock; no Kite."""
from datetime import datetime

import pytest

from ideas.ideas import monitor_cards
from ideas.ideas import desk_why_none
from ideas.ideas.option_lane import record
from shared.session import IST
from ideas.ideas.store import IdeaStore

NOW = datetime(2026, 11, 12, 14, 30, tzinfo=IST)
SESSION = "2026-11-12"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _log(store, n, state, failed=None, symbol="SIMSTOCK", event_id=None, family="MY_SIM_SETUP", session=SESSION):
    at = f"{session}T10:{n:02d}:00+05:30"
    with store.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", session, f"t{n}", state, failed, "w", "my_strategy", family, symbol, "CE", None, at, at, 1.0,
                      event_id))


def test_lane_alerts_that_left_the_queue_and_refused_triggers_are_setups(store):
    """Old code: 'No setups today yet.' with these six triggers in the lane log and an empty queue."""
    for n in range(4):
        _log(store, n, "ALERTED", event_id=f"e{n}")          # alerted, the idea ended: its row lapsed
    _log(store, 4, "REFUSED", "spread", event_id="e4")       # not alerted: an alert-only row
    _log(store, 5, "MISSED", event_id="e5")
    _log(store, 6, "REFUSED", "qualification")               # did not qualify: the lane log's alone, no setup
    _log(store, 7, "REFUSED", "same_side")                   # joined an alert: no second setup
    _log(store, 8, "RETRY")                                  # not decided yet
    _log(store, 9, "ALERTED", event_id="e9", session="2026-11-11")   # another session
    triggers = record.session_setups(store, SESSION)
    assert sorted(t["trigger_id"] for t in triggers) == ["t0", "t1", "t2", "t3", "t4", "t5"]
    why = desk_why_none.why_none([], NOW, triggers)
    assert why["setups"] == 6 and why["ready"] == 0
    assert why["text"] == "6 setups today: 4 alerted and already ended, 1 failed liquidity, 1 missed (arrived late)"
    assert why["by_lane"]["STOCK_OPTION"]["setups"] == 6
    assert desk_why_none.why_none([], NOW)["text"] == "No setups today yet."   # the queue alone, as before


def test_a_lane_alert_still_in_the_queue_is_counted_once(store):
    _log(store, 0, "ALERTED", event_id="e0", symbol="NIFTY")
    row = {"event_id": "e0", "event_at": f"{SESSION}T10:00:00+05:30", "category": "OPTION_IDEA",
           "payload": {"kind": "OPTION", "symbol": "NIFTY"}}
    why = desk_why_none.why_none([(row, "take")], NOW, record.session_setups(store, SESSION))
    assert (why["setups"], why["ready"]) == (1, 1) and why["by_lane"]["INDEX_OPTION"]["ready"] == 1


def test_the_monitor_reads_the_lane_log_and_survives_a_store_without_it(store):
    _log(store, 0, "ALERTED", event_id="e0")
    assert [t["trigger_id"] for t in monitor_cards._lane_setups(store, SESSION)] == ["t0"]
    assert monitor_cards._lane_setups(object(), SESSION) == []    # unreadable: the queue rows are still counted


def test_t3472_todays_lane_setups_with_no_queue_row_are_desk_info_rows_under_their_option_button(store):
    """Owner 13 Nov 2026: "index and stock options shows 0 since long time": 35 stock-option setups had fired, but a
    missed, refused or ended one has no queue row, so the Desk had no option row at all. Old code: no lane_rows, no rows."""
    from ideas import desk_view
    _log(store, 1, "MISSED")
    _log(store, 2, "ALERTED", event_id="e2", symbol="NIFTY")
    _log(store, 3, "REFUSED", "spread", event_id="e3")
    why = desk_why_none.why_none([], NOW, record.session_setups(store, SESSION))
    assert [r["status"] for r in why["lane_rows"]] == ["Not alerted", "Ended", "Missed"]   # newest first
    result = {"queue": {"why_none": why}, "as_of": NOW.isoformat()}
    rows = {r["key"]: r for r in desk_view.build(result)["rows"]}
    assert rows["lane:t1"]["group"] == "stock_option" and rows["lane:t2"]["group"] == "index_option"
    assert rows["lane:t1"]["label"] == "Buy SIMSTOCK CE · no contract picked" and rows["lane:t1"]["band"] == "info"
    assert rows["lane:t2"]["why"].startswith("Alerted; the idea has ended")


def test_t4016_twin_triggers_of_one_contract_and_candle_are_one_setup(store):
    """Live 17 Nov 2026: 32 of 205 Info rows were exact pairs, and "N setups today" counted both. One rule triggered
    twice on one candle (two levels broken together), picked the same contract and was refused for the same reason: two
    lane log rows, one setup. Old code: both returned (the Desk hid the second row only in its view, T-3914)."""
    def log(trigger, minute, state="REFUSED", failed="spread", contract="SIMSTOCK26NOV100CE", words="spread 1.3% (max 1%)"):
        at = f"{SESSION}T10:{minute:02d}:00+05:30"
        with store.connect() as conn:
            conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                         " symbol, side, tradingsymbol, level, bar_close_at, fired_at, delay_s, event_id) VALUES"
                         " (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         ("LIVE", SESSION, trigger, state, failed, words, "watchlist", "LEVEL_BREAK", "SIMSTOCK", "CE",
                          contract, None, at, at, 1.0, f"e-{trigger}"))
    log("a", 5)
    log("b", 5)                                            # the twin: same contract, candle, outcome and words
    log("c", 10)                                           # a later candle: its own setup
    log("d", 5, contract="SIMSTOCK26NOV105CE")             # another contract: its own setup
    log("e", 5, state="ALERTED", failed=None, contract="SIMSTOCK26NOV110CE")   # alerts are never folded
    log("f", 5, state="ALERTED", failed=None, contract="SIMSTOCK26NOV110CE")
    setups = record.session_setups(store, SESSION)
    assert [t["trigger_id"] for t in setups] == ["a", "c", "d", "e", "f"]
    assert setups[0]["triggers"] == 2 and "triggers" not in setups[1]
    why = desk_why_none.why_none([], NOW, setups)
    assert why["setups"] == 5 and len(why["lane_rows"]) == 5       # old code: 6 and 6
    # the Desk's rows read the same list (T-3914's view-only twin drop is gone): one card per contract (T-4054), and the
    # first contract's card counts its two candles, never the twin
    from ideas import desk_view
    rows = {r["key"]: r for r in desk_view.build({"queue": {"why_none": why}, "as_of": NOW.isoformat()})["rows"]
            if r["key"].startswith("lane:")}
    card = next(r for r in rows.values() if r["label"].startswith("Buy SIMSTOCK") and "100" in r["label"]
                and r["status"] != "Ended")
    assert {"name": "Signals today", "value": "2"} in card["facts"]
