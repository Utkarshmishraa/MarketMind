"""T-3417: the backtest rebuild says how far it is, in plain words, on every heartbeat (docker logs and the Logs page
through shared.observability), plus a start, finish and stop line."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

from backtest.core import stale_check
from shared.observability.console_text import text_line

T0 = datetime(2026, 11, 12, 18, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.at = T0

    def __call__(self):
        return self.at


def test_the_heartbeat_line_from_a_fixed_heartbeat():
    progress = {"fo": {"done": 172, "total": 224}, "equity": None}
    fields = {"symbols_per_minute": 5.8, "memory_mb": 6554, "memory_limit_mb": 12288}
    assert stale_check.heartbeat_line(progress, fields, 6) == (
        "Backtest rebuild: 172 of 224 F&O symbols, 5.8 a minute, 6 workers, memory 6.4 of 12 GB, about 9 min left")


def test_the_heartbeat_line_before_the_first_symbol_and_in_the_equity_phase():
    assert stale_check.heartbeat_line({"fo": None, "equity": None}, {"symbols_per_minute": 0}, 1) == (
        "Backtest rebuild: starting (no symbol finished yet), 0.0 a minute, 1 worker")
    progress = {"fo": {"done": 224, "total": 224}, "equity": {"done": 50, "total": 400}}
    assert stale_check.heartbeat_line(progress, {"symbols_per_minute": 10}, None) == (
        "Backtest rebuild: 50 of 400 equity symbols, 10.0 a minute, about 35 min left")


def test_each_beat_logs_the_line_as_a_named_event_and_the_console_shows_only_the_sentence(tmp_path):
    clock, events = Clock(), []
    writer = stale_check.ProgressWriter(io.StringIO(), tmp_path, "v-new", "v-old", clock=clock)
    watch = stale_check.RebuildWatch(writer, lambda: None, memory=lambda: (6554.0, 12288.0), clock=clock,
                                     log=lambda e, **f: events.append((e, f)), workers=6)
    for i in range(1, 11):
        print(f"{i}/224 SYM{i}: 3 trades", file=writer)
    clock.at += timedelta(minutes=2)
    watch.beat()
    event, fields = events[-1]
    assert event == "backtest_rebuild_heartbeat"
    assert fields["line"] == ("Backtest rebuild: 10 of 224 F&O symbols, 5.0 a minute, 6 workers, memory 6.4 of 12 GB, "
                              "about 43 min left")
    console = text_line({"level": "INFO", "message": event, "event": event, "fields": fields})
    assert console == "INFO  " + fields["line"]


def test_the_finish_line_says_symbols_and_minutes(tmp_path):
    clock = Clock()
    writer = stale_check.ProgressWriter(io.StringIO(), tmp_path, "v-new", "v-old", clock=clock)
    for i in range(1, 4):
        print(f"{i}/224 SYM{i}: 3 trades", file=writer)
    clock.at += timedelta(minutes=38)
    done = stale_check.finished_fields(writer, 0)
    assert done["line"] == "Backtest rebuild finished: 3 symbols in 38 min" and done["state"] == "FINISHED"
    failed = stale_check.finished_fields(writer, 1)
    assert failed["line"] == "Backtest rebuild failed (exit code 1) after 38 min, 3 symbols done"
    assert failed["level"] == "WARNING"
