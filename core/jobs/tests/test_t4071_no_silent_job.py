"""T-4071 (P0, owner 17 Nov 2026: "i have been asking constantly that no container runs without logs and it has not been
followed yet"; "logs should be printed as and when it arrives"). Live 17 Nov 19:56-21:00 IST: the night research run
worked an hour on 12 CPUs while the jobs log said only "Working: nothing to report in the last 15 min".
Fails on the old code: the runner waited silently for the whole job, the heartbeat had no idea work was running, and
the research night work printed nothing until every symbol of a step was done. Fixed clock, fake process: no sleeps."""
from __future__ import annotations

import io
import logging
import subprocess

from backtest.research import night_work
from jobs import loop, runner
from shared.observability import console_text
from shared.observability.client import heartbeat_line


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class SlowProcess:
    """Runs for ``runs_s`` of fake time; ``wait`` moves the clock by what it was given."""

    def __init__(self, clock: FakeClock, runs_s: float, lines: bytes = b""):
        self.clock, self.end = clock, clock.t + runs_s
        self.stderr = io.BytesIO(lines)
        self.pid = 0

    def wait(self, timeout=None):
        if timeout is not None and self.clock.t + timeout < self.end:
            self.clock.t += timeout
            raise subprocess.TimeoutExpired("job", timeout)
        self.clock.t = max(self.clock.t, self.end)
        return 0

    def kill(self):
        pass


def _job(name="research_rules"):
    return runner.Job(name=name, module="backtest.research_rules")


def test_a_long_job_says_it_is_still_running_every_five_minutes(caplog):
    clock = FakeClock()
    proc = SlowProcess(clock, runs_s=17 * 60, lines=b"research rules: start, session 2026-11-17\n")
    with caplog.at_level(logging.INFO):
        code, reason, _ = runner.subprocess_executor(
            _job(), ["night", "--session", "2026-11-17"], 7200, popen=lambda *a, **k: proc, clock=clock, every_s=300)
    progress = [r for r in caplog.records if getattr(r, "log_event", None) == "batch_job_progress"]
    assert code == 0 and reason is None
    assert len(progress) == 3   # at 5, 10 and 15 minutes; it ended at 17
    fields = progress[-1].log_fields
    assert fields["job"] == "research rules" and fields["session"] == "2026-11-17"
    assert fields["minutes"] == 15 and fields["limit_min"] == 120


def test_the_still_running_line_is_plain_words_with_the_newest_line():
    seen = {"line": "research rules: past-data step, 329 of 758 symbols done", "at": 100.0}
    fields = runner.progress_fields("research_rules", ["night", "--session", "2026-11-17"], 1800, 7200, seen, 400.0)
    text = console_text.sentence("batch_job_progress", "batch_job_progress", fields)
    assert "Job research rules for 2026-11-17 still running: 30 min so far of its 120 min limit" in text
    assert "its newest line, 5 min ago: research rules: past-data step, 329 of 758 symbols done" in text
    quiet = runner.progress_fields("mood_history", ["--session", "2026-11-17"], 600, 1800, {}, 0.0)
    assert quiet["last"] == "it has printed no line yet"


def test_the_heartbeat_names_the_running_work_instead_of_nothing_to_report():
    assert heartbeat_line({}, silent=True, minutes=15, busy="running: batch") == "INFO  Working: running: batch"
    assert heartbeat_line({}, silent=True, minutes=15) == "INFO  Working: nothing to report in the last 15 min"
    assert loop.busy_words({}) is None
    assert loop.busy_words({"batch": object(), "gift_nifty": object()}).startswith("running: batch, gift nifty")


def test_every_job_runs_through_the_runner_that_reports_progress():
    import inspect
    default = inspect.signature(runner.Runner.__init__).parameters["executor"].default
    assert default is runner.subprocess_executor


def test_the_research_night_work_prints_as_units_finish_not_only_at_the_end():
    clock, lines = FakeClock(), []
    said = night_work.Progress("development", 100, 12, clock=clock, write=lines.append)
    for i in range(100):
        clock.t += 1.0   # 100 units, one second apart
        said.done(f"SYM{i}")
    said.end()
    assert lines[0] == "research rules: past-data step started: 100 symbols on 12 workers"
    middle = [line for line in lines[1:-1]]
    assert 3 <= len(middle) <= 5   # one line at most every 30 s, and the last unit
    assert "30 of 100 symbols done (last SYM29)" in middle[0] and "min left" in middle[0]
    assert lines[-1].startswith("research rules: past-data step finished: 100 of 100 symbols")
