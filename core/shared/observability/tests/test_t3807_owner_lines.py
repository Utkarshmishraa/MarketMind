"""T-3807 (owner 17 Nov 2026: "more informative logs all across services so its easy to see and read what is going on
inside servers (info, warn, alert) levels"): the owner line of every service.

The four faulty lines of 17 Nov (pasted from docker logs) are the fixtures: each must read as a plain sentence with no
id, no cut-off value and a word on what happens next; a repeat is said once and counted; three levels, mapped in one
place. Fixed clock, no sleeps, no network."""
import io
import json
import logging
import sys

import pytest

from shared.observability import client
from shared.observability.console_text import owner_line, sentence, shorten, text_line
from shared.observability.levels import ALERT, INFO, WARN, at_least, owner_level
from shared.observability.repeats import RepeatGate


@pytest.mark.parametrize("level, event, fields, want", [
    ("DEBUG", None, {}, INFO), ("INFO", None, {}, INFO), ("WARNING", None, {}, WARN),
    ("ERROR", None, {}, WARN),                                  # no owner action: degraded, carries on
    ("ERROR", None, {"owner_action": "log in to Kite"}, ALERT),
    ("WARNING", None, {"owner_action": "free disk space"}, ALERT),
    ("CRITICAL", None, {}, ALERT),
    ("INFO", "kite_session_invalid", {}, ALERT),                # the existing line that already asks the owner to act
    (logging.ERROR, None, {}, WARN), ("ALERT", None, {}, ALERT),
])
def test_three_owner_levels_from_one_map(level, event, fields, want):
    assert owner_level(level, event=event, fields=fields) == want


def test_at_least_orders_the_three_levels():
    assert at_least(ALERT, WARN) and at_least(WARN, WARN) and not at_least(INFO, WARN) and at_least(INFO, None)


def test_fault_2_alert_not_raised_has_its_whole_reason_and_no_ids():
    # live 17 Nov: 'Alert not raised: decision SUPPRESSED, reason dismissed:, kind TARGET_APPROACHING, subject
    # pos:254044909946, alert id 235e85c1d565f2e7ee8396cc, ref desk:235e85c1d565f2e7ee8396cc:29914713'
    msg = ("alert_not_raised kind=TARGET_APPROACHING on=NIFTY25NOV24500CE reason=dismissed: quiet until a new event "
           "alert_id=235e85c1d565f2e7ee8396cc ref=desk:235e85c1d565f2e7ee8396cc:29914713")
    line = text_line({"level": "INFO", "message": msg})
    assert line == ("INFO  Alert target approaching on NIFTY25NOV24500CE not raised again "
                    "(dismissed: quiet until a new event)")
    assert "235e85" not in line and "desk:" not in line and "pos:" not in line


def test_fault_3_a_value_with_spaces_is_never_cut_mid_word():
    # live 17 Nov: 'Personal tick stream resting: error ConnectError, detail [Errno, retry s 2.0, tries 1'
    msg = ("personal_tick_stream_resting why=collector resting (market closed) retry_s=2.0 tries=1 error=ConnectError "
           "detail=[Errno 111] Connection refused")
    line = text_line({"level": "INFO", "message": msg})
    assert line == ("INFO  Live prices of your positions paused: collector resting (market closed); trying again in "
                    "2.0 s (try 1) (error could not connect, detail Connection refused)")
    # the cause: a key=value value now runs to the next key, also for an event with no phrase
    assert sentence("x_failed detail=[Errno 2] No such file or directory retry_s=5") == \
        "X failed: detail No such file or directory, retry s 5"


def test_fault_4_news_check_says_what_it_means_and_what_happens_next():
    msg = "alert_news_context_fetch_failed error=ReadTimeout symbol=RELIANCE wait_s=2.0 retry_min=5"
    line = text_line({"level": "WARNING", "message": msg, "ref": "a1b2c3"})
    assert line == ('WARN  News check for an alert on RELIANCE: the AI service gave no answer within 2.0 s (no answer '
                    'in time); the alert shows "News not available" and is asked again within 5 min (ref a1b2c3)')


def test_fault_1_save_failure_line_says_nothing_is_lost():
    line = text_line({"level": "WARNING", "message": "quiet_quotes_not_saved error=FileNotFoundError"})
    assert line.startswith("WARN  Quotes held for the quiet market could not be saved to disk (file missing)")
    assert "still served from memory" in line and "Errno" not in line


def test_python_reprs_and_empty_values_stay_off_the_owner_line():
    line = text_line({"level": "INFO", "message": "startup_warm_done", "event": "startup_warm_done",
                      "fields": {"service": "trades", "seconds": 2.8, "not_warmed": [], "required_not_warmed": [],
                                 "version": None, "schemas": {"wealth": True, "rag": False},
                                 "dropped": "['BAJAJHLDNG', 'JPL']", "component": "STARTUP"}})
    for raw in ("[]", "None", "{'", "['", "STARTUP", "True"):
        assert raw not in line, line
    assert "schemas wealth yes, rag no" in line and "dropped BAJAJHLDNG, JPL" in line


def test_a_long_value_is_shortened_at_a_word_boundary():
    text = "the quick brown fox jumps over the lazy dog " * 5
    short = shorten(text, 40)
    assert len(short) <= 40 and short.endswith("…") and text.startswith(short[:-1])
    assert short[:-1].split(" ")[-1] in text.split(" ")   # the last word is whole


def test_uvicorn_start_lines_read_as_start_and_ready():
    def say(message):
        return owner_line({"level": "INFO", "logger": "uvicorn.error", "message": message})
    assert say("Started server process [1]") == (INFO, "Starting: server process started")
    assert say("Waiting for application startup.") is None
    assert say("Application startup complete.") == (INFO, "Ready: start-up finished")
    assert say("Uvicorn running on http://0.0.0.0:8002 (Press CTRL+C to quit)") == \
        (INFO, "Ready: answering requests on port 8002")


def test_an_alert_line_says_what_to_do():
    line = text_line({"level": "ERROR", "message": "disk_low", "event": "disk_low",
                      "fields": {"free_gb": 3, "owner_action": "free space on D:"}, "ref": "0f0f0f"})
    assert line == "ALERT Disk low (free gb 3). To do: free space on D: (ref 0f0f0f)"


# ── the say-once-then-count gate ──

def test_a_repeat_is_said_once_then_counted_with_one_summary():
    gate = RepeatGate(window_s=300)
    shows = [gate.admit("INFO", "Kite margins read: status OK", t)[0] for t in (0, 10, 20, 30)]
    assert shows == [True, False, False, False]
    assert gate.sweep(299) == []
    assert gate.sweep(300) == ["INFO  Kite margins read: status OK (3 more times in the last 5 min)"]
    assert gate.admit("INFO", "Kite margins read: status OK", 301) == (True, [])   # a new window prints again


def test_a_line_seen_once_needs_no_summary_and_different_lines_are_separate():
    gate = RepeatGate(window_s=60)
    assert gate.admit("WARN", "a", 0)[0] and gate.admit("WARN", "b", 1)[0] and gate.admit("INFO", "a", 2)[0]
    assert gate.sweep(100) == []


def test_slow_passes_are_grouped_and_the_worst_is_named():
    # fault 5: 'WARN Ideas refresh took 1.152 s (target under 1 s)' on every slightly slow pass
    gate = RepeatGate(window_s=300)
    assert gate.admit("WARN", "Ideas refresh took 1.152 s", 0, event="monitor_build_slow", value=1.152)[0]
    for t, v in ((10, 1.3), (20, 7.14), (30, 1.1)):
        assert gate.admit("WARN", f"Ideas refresh took {v} s", t, event="monitor_build_slow", value=v)[0] is False
    assert gate.sweep(300) == ["WARN  Ideas refresh was slow 3 more times in the last 5 min; the worst: "
                               "Ideas refresh took 7.14 s"]


# ── the console handler: gate, ref shared with the central row, heartbeat ──

class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def console(monkeypatch):
    monkeypatch.setenv("MIA_LOG_FORMAT", "text")
    handler = client.JsonLineHandler("ORCHESTRATOR")
    clock = _Clock()
    handler.clock = clock
    return handler, clock, monkeypatch


def _capture(monkeypatch) -> io.StringIO:
    """stderr as a buffer, set inside the test (pytest resets sys.stderr between a fixture and the test)."""
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buf)
    return buf


def _record(level, message, **extra):
    record = logging.LogRecord("ideas.alerts.service", level, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_the_handler_prints_a_repeat_once_and_its_count_at_the_window_end(console):
    handler, clock, mp = console
    buf = _capture(mp)
    msg = ("alert_not_raised kind=TARGET_APPROACHING on=a position reason=dismissed: quiet until a new event "
           "alert_id=235e85c1d565f2e7ee8396cc ref=desk:235e85c1d565f2e7ee8396cc:{}")
    for n in range(6):   # every pass a new ref: the owner line is the same
        clock.now += 30
        handler.emit(_record(logging.INFO, msg.format(29914713 + n)))
    assert buf.getvalue().splitlines() == [
        "INFO  Alert target approaching on a position not raised again (dismissed: quiet until a new event)"]
    clock.now += 300
    handler.sweep()
    assert buf.getvalue().splitlines()[-1] == ("INFO  Alert target approaching on a position not raised again "
                                               "(dismissed: quiet until a new event) (5 more times in the last 5 min)")


def test_a_warn_line_and_its_central_row_share_one_ref_and_the_stack_stays_central(console):
    handler, _, mp = console
    buf = _capture(mp)
    rows = []
    central = client.CentralHandler(type("C", (), {"emit": lambda self, event, **data: rows.append(data)})())
    try:
        raise FileNotFoundError(2, "No such file or directory")
    except FileNotFoundError as exc:
        record = _record(logging.WARNING, "quiet_quotes_not_saved error=FileNotFoundError",
                         exc_info=(type(exc), exc, exc.__traceback__))
    central.emit(record)
    handler.emit(record)
    line = buf.getvalue().strip()
    assert "Traceback" not in line and "\n" not in line
    assert rows[0]["ref"] and line.endswith(f"(ref {rows[0]['ref']})")
    assert rows[0]["owner_level"] == WARN and "Traceback" in rows[0]["traceback"]


def test_json_mode_is_unchanged(monkeypatch):
    monkeypatch.setenv("MIA_LOG_FORMAT", "json")
    handler = client.JsonLineHandler("TRACKER")
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buf)
    handler.emit(_record(logging.INFO, "a"))
    handler.emit(_record(logging.INFO, "a"))
    assert [json.loads(x)["message"] for x in buf.getvalue().splitlines()] == ["a", "a"]


def test_heartbeat_says_the_requests_answered_or_that_all_is_quiet(console):
    handler, clock, mp = console
    buf = _capture(mp)
    handler.sweep()                      # starts the period
    clock.now += handler.HEARTBEAT_S
    handler.sweep({"answered": 1234, "slow": 3, "failed": 0})
    clock.now += handler.HEARTBEAT_S
    handler.sweep(None)
    assert buf.getvalue().splitlines() == [
        "INFO  Working: answered 1,234 requests in the last 15 min (3 slow, 0 failed)",
        "INFO  Working: nothing to report in the last 15 min"]


def test_the_request_counts_are_taken_once_per_period():
    c = client.TelemetryClient("TEST", sink=lambda record: None)
    try:
        c.count_request(200, 5)
        c.count_request(503, 5)
        c.count_request(200, 99999)
        assert c.take_request_counts(3600) is None
        counts = c.take_request_counts(0)
        assert (counts["answered"], counts["failed"], counts["slow"]) == (3, 1, 1)
        assert c.take_request_counts(0)["answered"] == 0
    finally:
        c.close()
