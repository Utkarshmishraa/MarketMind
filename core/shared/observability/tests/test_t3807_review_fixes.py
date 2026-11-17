"""T-3807 review of 17 Nov 2026: each finding as a test that failed on the first version.

B1 the exception's type and message stay on the owner line; the stack tail prints for start-up / uvicorn / CRITICAL
S2 the heartbeat shows the requests of its own period
S3 counted repeats are said when the handler closes (process exit, configure() swapping handlers)
S4 a formatter failure never loses the line
S5 the id test is linear: a 2,000-char adversarial value is decided in milliseconds
S6 the repeat table is walked from its oldest window and stops at the first open one
S8 contract names, an id key's following words, `line=` and long reasons are kept (shortened)
Fixed clock, fake writers; no sleeps, no network."""
import io
import logging
import sys

import pytest

from shared.observability import client
from shared.observability.console_text import is_id, plain_value, safe_owner_line, sentence, text_line
from shared.observability.repeats import RepeatGate


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def handler(monkeypatch):
    monkeypatch.setenv("MIA_LOG_FORMAT", "text")
    h = client.JsonLineHandler("ORCHESTRATOR")
    h.clock = _Clock()
    return h, monkeypatch


def _capture(monkeypatch) -> io.StringIO:
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buf)
    return buf


def _exc_record(logger, level, message, exc):
    try:
        raise exc
    except Exception as caught:   # noqa: BLE001 - the record's exc_info
        info = (type(caught), caught, caught.__traceback__)
    return logging.LogRecord(logger, level, __file__, 1, message, None, info)


# ── B1 ──

def test_an_exception_keeps_its_type_and_message_on_the_owner_line(handler):
    h, mp = handler
    buf = _capture(mp)
    h.emit(_exc_record("ideas.desk", logging.WARNING, "desk_build_failed",
                       FileNotFoundError(2, "No such file or directory")))
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1   # a plain WARN: no stack in docker logs
    assert "(FileNotFoundError: [Errno 2] No such file or directory)" in lines[0]


def test_a_start_up_failure_prints_why_and_its_stack(handler):
    # was: "WARN  Exception in 'lifespan' protocol (ref ...)" with no type, no message
    h, mp = handler
    buf = _capture(mp)
    h.emit(_exc_record("uvicorn.error", logging.ERROR, "Exception in 'lifespan' protocol\n",
                       RuntimeError("database is locked access_token=abcdef1234567890")))
    out = buf.getvalue().splitlines()
    assert out[0].startswith("WARN  Exception in 'lifespan' protocol (RuntimeError: database is locked")
    assert "abcdef1234567890" not in buf.getvalue()                       # redacted
    assert any(line.startswith("    ") and "RuntimeError" in line for line in out[1:])
    assert any('File "' in line for line in out[1:])


def test_critical_prints_its_stack(handler):
    h, mp = handler
    buf = _capture(mp)
    h.emit(_exc_record("collector.service", logging.CRITICAL, "capture_stopped", OSError("disk full")))
    out = buf.getvalue().splitlines()
    assert out[0].startswith("ALERT Capture stopped (OSError: disk full)") and len(out) > 1


def test_queued_central_rows_are_sent_at_exit(monkeypatch):
    registered = []
    monkeypatch.setattr(client.atexit, "register", lambda fn, *a: registered.append(fn))
    root = logging.getLogger()
    saved = list(root.handlers)
    sent = []
    try:
        c = client.configure("T3807_EXIT", sink=sent.append)
        assert c.close in registered or any(getattr(f, "__self__", None) is c for f in registered)
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
        root.handlers[:] = saved
        c.close()


# ── S2 ──

def test_the_heartbeat_shows_the_requests_of_its_own_period(handler):
    h, mp = handler
    buf = _capture(mp)
    c = client.TelemetryClient("TEST", sink=lambda record: None)
    try:
        h.sweep(c.take_request_counts)      # the period starts
        for tick in range(1, 61):           # the sweeper every 30 s, a request every minute, for 30 minutes
            h.clock.now += 30
            if tick % 2:
                c.count_request(200, 5)
            h.sweep(c.take_request_counts)
        lines = [x for x in buf.getvalue().splitlines() if x.startswith("INFO  Working")]
        assert lines == ["INFO  Working: answered 15 requests in the last 15 min (0 slow, 0 failed)",
                         "INFO  Working: answered 15 requests in the last 15 min (0 slow, 0 failed)"]
    finally:
        c.close()


def test_a_quiet_service_says_it_is_working(handler):
    h, mp = handler
    buf = _capture(mp)
    h.sweep(lambda: {"answered": 0})
    h.clock.now += h.HEARTBEAT_S
    h.sweep(lambda: {"answered": 0})
    assert buf.getvalue().splitlines() == ["INFO  Working: nothing to report in the last 15 min"]


# ── S3 ──

def test_counted_repeats_are_said_when_the_handler_closes(handler):
    h, mp = handler
    buf = _capture(mp)
    for _ in range(40):
        h.emit(logging.LogRecord("jobs.x", logging.WARNING, __file__, 1, "upload_failed error=ReadTimeout", None, None))
    h.close()   # logging.shutdown() at exit, or configure() replacing the handler
    out = buf.getvalue().splitlines()
    assert len(out) == 2 and out[1].endswith("(39 more times in the last 1 min)")


# ── S4 ──

def test_a_formatter_failure_never_loses_the_line():
    assert plain_value("x", "{[1]: 2}") == "{[1]: 2}"            # literal_eval raised TypeError

    class Boom:
        def __str__(self):
            raise RuntimeError("no words")
    assert safe_owner_line({"level": "WARNING", "message": "x_failed", "fields": {"value": Boom()}}) == \
        ("WARN", "x_failed")


def test_the_handler_prints_a_record_whose_fields_cannot_be_read(handler):
    h, mp = handler
    buf = _capture(mp)

    class Boom:
        def __str__(self):
            raise RuntimeError("no words")
    record = logging.LogRecord("x", logging.WARNING, __file__, 1, "upload_failed", None, None)
    record.log_fields = {"bad": Boom()}
    h.emit(record)
    assert buf.getvalue().startswith("WARN  ")


# ── S5 / S6 ──

def test_a_long_value_is_never_matched_as_an_id(monkeypatch):
    # the timing bound itself is test_t3807_timing.py (timing-marked); here: no pattern runs on a long value at all
    from shared.observability import console_text

    class Never:
        def fullmatch(self, text):
            raise AssertionError("a pattern ran on a long value")
        search = fullmatch
    for name in ("_HEX", "_PREFIXED", "_SIX_DIGITS", "_OBJECT_REPR"):
        monkeypatch.setattr(console_text, name, Never())
    assert is_id("a:" + "12345" * 400 + "!") is False
    assert plain_value("detail", "a:" + "12345" * 400 + "!").startswith("a:12345")


def test_ids_are_still_recognised():
    assert is_id("235e85c1d565f2e7ee8396cc") and is_id("pos:254044909946") and is_id("desk:235e85:29914713")
    assert not is_id("eeeeeeeeeeeeeeee") and not is_id("NFO:NIFTY2611725000CE") and not is_id("x" * 300)


def test_the_repeat_table_is_walked_from_its_oldest_window():
    gate = RepeatGate(window_s=100, max_keys=3)
    for i, t in enumerate((0, 10, 20)):
        gate.admit("INFO", f"line {i}", t)
        gate.admit("INFO", f"line {i}", t + 1)
    assert gate.admit("INFO", "line 3", 30)[1] == ["INFO  line 0 (1 more time in the last 1 min)"]   # oldest evicted
    assert gate.sweep(115) == ["INFO  line 1 (1 more time in the last 2 min)"]   # stops at line 2 (still open)


def test_a_record_never_walks_the_whole_repeat_table():
    walked = []

    class Table(dict):   # counts every window a walk of the table touches
        def __iter__(self):
            for key in dict.__iter__(self):
                walked.append(key)
                yield key

        def items(self):
            for key in self:
                yield key, self[key]
    gate = RepeatGate(window_s=1e9, max_keys=2000)
    gate._open = Table()
    for i in range(2000):
        gate.admit("INFO", f"distinct {i}", i)
    walked.clear()
    for i in range(2000, 2100):   # a full table: each new line sweeps (nothing ended) and evicts the oldest
        gate.admit("INFO", f"distinct {i}", i)
    assert len(walked) <= 2 * 100   # the first window per sweep and per eviction, never all 2,000


# ── S8 ──

def test_useful_words_stay_on_the_owner_line():
    assert plain_value("symbol", "NFO:NIFTY2611725000CE") == "NFO:NIFTY2611725000CE"
    assert sentence("kite_bulk_spread key=acct2 answered HTTP 429: out of the bulk history rotation for 60 s") == \
        "Kite bulk spread: answered HTTP 429: out of the bulk history rotation for 60 s"
    assert text_line({"level": "INFO", "message": "replay_done", "event": "replay_done",
                      "fields": {"line": "12 of 40 done"}}) == "INFO  Replay done (line 12 of 40 done)"
    long_reason = "word " * 500
    line = text_line({"level": "INFO", "message": f"alert_not_raised kind=X on=NIFTY reason={long_reason}"})
    assert len(line) < 400 and line.rstrip(")").endswith("…")
