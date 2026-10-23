"""T-1467: the shared IncidentLog (moved here from orchestrator.ideas.liquidity so the Tracker and Insight data use the
same one): one warning per incident with the retry state, repeats counted, one recovery line with count and length."""
from __future__ import annotations

import logging

from market_observability.console_text import text_line
from market_observability.incidents import IncidentLog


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
        "WARN  X failed: error ConnectError, next try s 3, repeats counted_until_recovered"
