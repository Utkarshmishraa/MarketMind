"""T-4018 part 1 (Logs page 17 Nov 2026 12:45: about 90 lines "Option lane decision · ZYDUSLIFE" at WARN in 45 minutes,
no reason shown): the lane wrote one line per decision, a WARN for every decision over hard_delay_s (late refusals
too), its reason only in fields the Logs page does not show. Now one counted INFO line per close says the outcomes
with their reasons in the message itself, and a WARN is left only for a late alert, with how late and why. Fixed
instants, no store; SIMULATED. Fails on the code before T-4018 (no log_close; every late refusal was a WARN)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ideas.clock import IST
from ideas.ideas.option_lane import check, lane_log, qualify, record
from ideas.ideas.option_lane.types import LaneResult
from shared.observability.console_text import sentence

CLOSE = datetime(2026, 11, 6, 12, 15, tzinfo=IST)
HARD_S = 20.0


def _result(state: str, failed: str | None = None, delay_s: float = 5.0, work_s: float = 0.5,
            symbol: str = "ZYDUSLIFE") -> LaneResult:
    return LaneResult(symbol=symbol, side="CE", family="STAGED_BREAKOUT", source="watchlist", level=1000.0,
                      bar_close_at=CLOSE, contract=None, quote={},
                      check={"passed": state == record.ALERTED, "failed_check": failed, "words": "Not alerted: why"},
                      state=state, fired_at=CLOSE + timedelta(seconds=delay_s), delay_s=delay_s, work_s=work_s)


def _close(caplog, results) -> tuple[list[logging.LogRecord], list[logging.LogRecord]]:
    with caplog.at_level(logging.DEBUG, logger="ideas.ideas.option_lane.lane_log"):
        for r in results:
            lane_log.log_result(r, HARD_S)
        lane_log.log_close(CLOSE + timedelta(seconds=5), results, HARD_S)
    infos = [r for r in caplog.records if r.levelno == logging.INFO]
    warns = [r for r in caplog.records if r.levelno >= logging.WARNING]
    return infos, warns


def test_one_counted_info_line_per_close_with_every_reason_in_its_words(caplog):
    results = ([_result(record.ALERTED)] * 3 + [_result(record.REFUSED, check.SPREAD)] * 9
               + [_result(record.REFUSED, check.OI)] * 4 + [_result(record.REFUSED, check.PRICE)] * 2)
    infos, warns = _close(caplog, results)
    assert warns == []
    assert [r.getMessage() for r in infos] == [
        "option_lane 12:15 close: 18 decided, 3 sent, 15 not sent (9 spread, 4 OI, 2 quote too old or missing)"]
    assert getattr(infos[0], "log_event") == "option_lane"   # stored for the Logs page (an event, not a plain line)
    # the console / Logs page line reads as a sentence, the reasons in it
    assert sentence(infos[0].getMessage(), "option_lane") == (
        "Option lane 12:15 close: 18 decided, 3 sent, 15 not sent (9 spread, 4 OI, 2 quote too old or missing)")


def test_late_refusals_are_counted_not_warned_and_states_without_a_check_have_words(caplog):
    results = [_result(record.REFUSED, qualify.QUALIFICATION, delay_s=142.0, work_s=17.0),
               _result(record.REFUSED, check.OPEN_CAP, delay_s=24.0, work_s=19.0),
               _result(record.MISSED), _result(record.NO_CONTRACT), _result(record.RETRY)]
    infos, warns = _close(caplog, results)
    assert warns == []   # old code: two WARN "option_lane_decision" lines, no reason shown on the Logs page
    assert [r.getMessage() for r in infos] == [
        "option_lane 12:15 close: 4 decided, 0 sent, 4 not sent (1 no contract, 1 not qualified, 1 open alerts cap, "
        "1 seen too late), 1 waiting on a price read; 1 decided late (slowest 24 s), 1 decided after a retried read "
        "(slowest 142 s)"]   # T-4012: a decision after a retried price read is not this close's late work (old: 2 late)


def test_a_late_alert_is_one_warning_saying_how_late_and_why(caplog):
    infos, warns = _close(caplog, [_result(record.ALERTED, delay_s=26.0, work_s=21.0, symbol="SENSEX"),
                                   _result(record.ALERTED, delay_s=95.0, work_s=3.0, symbol="TCS")])
    assert [w.getMessage() for w in warns] == [
        "Option lane alert SENSEX CE came late: decided 26 s after its 12:15 candle (target 20 s); this close's reads "
        "and checks took 21 s",
        "Option lane alert TCS CE came late: decided 95 s after its 12:15 candle (target 20 s); first decided on a "
        "later close (1 min after its candle: a read was retried)"]
    assert "option_lane_decision" not in " ".join(w.getMessage() for w in warns)


def test_a_close_that_decided_nothing_says_nothing(caplog):
    infos, warns = _close(caplog, [])
    assert infos == [] and warns == []
