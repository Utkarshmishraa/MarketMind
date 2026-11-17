"""T-1467: the shared IncidentLog (moved here from ideas.ideas.liquidity so the Tracker and Insight data use the
same one): one warning per incident with the retry state, repeats counted, one recovery line with count and length."""
from __future__ import annotations

import logging

from shared.observability.console_text import text_line
from shared.observability.incidents import IncidentLog


def test_t1467_incident_log_one_warning_then_recovery_with_count_and_length(caplog):
    clock = iter([10.0, 70.0])
    incident = IncidentLog(logging.getLogger("t1467"), "x_failed", monotonic=lambda: next(clock))
    with caplog.at_level(logging.DEBUG, logger="t1467"):
        assert incident.failed("", "ConnectError", next_try_s=3) is True
        assert incident.failed("", "ReadTimeout") is False
        assert incident.failed("", "ConnectError") is False
        assert incident.recovered("") is True and incident.recovered("") is False
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert warnings == ["x_failed error=ConnectError next_try_s=3 repeats=counted_until_recovered"]
    assert infos == ["x_failed_recovered failures=3 over_s=60"]
    # the console line keeps the error and the retry state (they are key=value pairs, not free text it drops)
    assert text_line({"level": "WARNING", "message": warnings[0], "fields": {}}) == \
        "WARN  X failed: error could not connect [ConnectError]; trying again in 3 s; said once until it works again"


def test_t1834_summary_every_s_logs_one_info_summary_per_period_while_open(caplog):
    """T-1834: a long incident (the ideas stop watch) gets a periodic info summary with the latest error, not a
    hand-made copy of this class; the times come from the caller's clock (``at``)."""
    incident = IncidentLog(logging.getLogger("t1834"), "w_degraded", summary_every_s=900)
    with caplog.at_level(logging.INFO, logger="t1834"):
        for k in range(21):   # passes 90 s apart: open at 0, summaries at 900 and 1800
            incident.failed("", f"stale={k % 3}", at=90.0 * k)
        assert incident.recovered("", at=1890.0) is True
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert infos == ["w_degraded_still_failing failures=11 over_s=900 error=stale=1",
                     "w_degraded_still_failing failures=21 over_s=1800 error=stale=2",
                     "w_degraded_recovered failures=21 over_s=1890"]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_t1834_worse_warns_again_only_on_the_change_to_worse():
    incident = IncidentLog(logging.getLogger("t1834w"), "w_degraded")
    opened = [incident.failed("", "e", worse=w, at=float(i)) for i, w in enumerate([False, False, True, True, False, True])]
    assert opened == [True, False, True, False, False, True]
    assert IncidentLog(logging.getLogger("t1834w"), "x").failed("", "e", worse=True) is True   # opening worse: one WARN
