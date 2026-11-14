"""T-3018 (live Fri 6 Nov 05:57 IST): System > Health 'Data collection' and the reliability 'capture' measure said "the
collector did not answer (ConnectTimeout)" while the night rest had stopped the collector on purpose. Root cause: the
capture measure's engine line (reliability_day.engine_minutes) and the data-collection ticks block
(data_collection.ticks_block) turned any unanswered read into an error without asking the session owner whether the
collector may rest. Now both ask ops_board.collector_resting (time only through shared.session, the rest cycle's
marker in the watchdog state): off-market it is resting (information) with what the session captured; in session a
timeout stays an error. Fixed clocks on the real calendar; a temporary watchdog folder. No network, no Kite."""
import json
from datetime import date, datetime

import shared.session
from ideas import data_collection as dc
from ideas import ops_board
from ideas import reliability_day as rd

IST = shared.session.IST
SCHEDULE = shared.session.load()
DAY = date(2026, 11, 5)                                     # Thu 5 Nov 2026, a trading day
NIGHT = datetime(2026, 11, 6, 5, 57, tzinfo=IST)            # Fri 6 Nov before the pre-open: the night rest holds
IN_SESSION = datetime(2026, 11, 5, 11, 0, tzinfo=IST)
DOWN = (None, "ConnectTimeout")


def folder(tmp_path, rest):
    (tmp_path / "state.json").write_text(json.dumps({"containers": {}, "rest": rest}), encoding="utf-8")
    return tmp_path


def status(minutes):
    return {"symbols": {"NIFTY": {"minutes": minutes}, "BANKNIFTY": {"minutes": minutes - 5}},
            "index_minutes": minutes, "gaps": []}


def test_the_calendar_days_used_here_are_what_the_tests_assume():
    assert SCHEDULE.day_state(DAY) == shared.session.OPEN
    assert SCHEDULE.day_state(NIGHT.date()) == shared.session.OPEN
    assert shared.session.session_of(NIGHT, SCHEDULE) == DAY
    assert shared.session.quiet_since(NIGHT, SCHEDULE) is not None
    assert shared.session.quiet_since(IN_SESSION, SCHEDULE) is None


def test_off_market_in_the_night_rest_the_capture_engine_line_is_resting_with_what_the_session_captured(tmp_path):
    d = folder(tmp_path, {"rested_session": "2026-11-05", "collector_rested_session": "2026-11-05", "collector_rest_confirmed": "2026-11-05"})
    expected, _ = rd.session_minutes(DAY, NIGHT, SCHEDULE)
    out = rd.capture(status(expected), None, DAY, NIGHT, SCHEDULE, DOWN, d)
    assert out["engine"]["status"] == "resting" and out["engine"]["level"] == "info"   # old: status "error"
    assert out["engine"]["why"] == (f"Collector resting until the morning start; last session captured "
                                    f"{expected - 5} of {expected} minutes")
    assert out["level"] == "info"


def test_off_market_without_the_rest_marker_it_is_still_not_an_error(tmp_path):
    out = rd.capture(status(300), None, DAY, NIGHT, SCHEDULE, DOWN, tmp_path / "missing")
    assert out["engine"]["status"] == "resting"
    assert out["engine"]["why"].startswith(ops_board.COLLECTOR_CLOSED_MESSAGE)


def test_an_older_day_read_off_market_names_that_session(tmp_path):
    d = folder(tmp_path, {"collector_rested_session": "2026-11-05", "collector_rest_confirmed": "2026-11-05"})
    older = date(2026, 11, 4)
    expected, _ = rd.session_minutes(older, NIGHT, SCHEDULE)
    out = rd.capture(status(expected), None, older, NIGHT, SCHEDULE, DOWN, d)
    assert f"the session of 2026-11-04 captured {expected - 5} of {expected} minutes" in out["engine"]["why"]


def test_in_session_a_collector_timeout_stays_an_error(tmp_path):
    d = folder(tmp_path, {"rested_session": "2026-11-04", "collector_rested_session": "2026-11-05", "collector_rest_confirmed": "2026-11-05"})
    out = rd.capture(status(100), None, DAY, IN_SESSION, SCHEDULE, DOWN, d)
    assert out["engine"] == {"status": "error", "why": "the collector did not answer (ConnectTimeout)"}
    assert ops_board.collector_resting(IN_SESSION, state_dir=d, schedule=SCHEDULE) is None


def test_market_data_down_off_market_still_rests_the_engine_line(tmp_path):
    d = folder(tmp_path, {"collector_rested_session": "2026-11-05", "collector_rest_confirmed": "2026-11-05"})
    out = rd.capture(None, "ConnectError", DAY, NIGHT, SCHEDULE, DOWN, d)
    assert out["status"] == "error" and out["engine"]["status"] == "resting"
    assert out["engine"]["why"] == "Collector resting until the morning start"


def test_data_collection_ticks_rest_off_market_and_stay_unavailable_in_session():
    resting = dc.ticks_block(None, "ConnectTimeout", "closed", "2026-11-06", "Collector resting until the morning start")
    assert resting == {"state": "resting", "text": "Collector resting until the morning start"}   # old: "unavailable"
    down = dc.ticks_block(None, "ConnectTimeout", "session", "2026-11-05", None)
    assert down["state"] == "unavailable" and "did not answer (ConnectTimeout)" in down["text"]
