"""T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable, raw detail in a debug file). Old code:
the runner let a job's stdout through as printed, so the jobs log held raw JSON ({"status": "OK", "observed": 0,
"indexed": 0} 242 times on 17 Nov, 60-line pretty blocks from the paper replay). Now each JSON value is one plain line
and its raw text goes to the job's detail file. Fake process and fixed data: no sleeps, no real job."""
from __future__ import annotations

import io
import json
from pathlib import Path

from jobs import plain_output, runner

BLOCK = json.dumps({"written": [{"rule_version_id": "current", "rows": 68, "fingerprint": "9278366c1582ff0e"}] * 3,
                    "session": "2026-11-17", "skipped": 0}, indent=1)


def test_a_one_line_json_result_is_one_plain_line(tmp_path):
    relay = plain_output.Relay("pullback_outcomes", tmp_path / "pullback_outcomes.log")
    assert relay.feed('{"status": "OK", "scored": 126, "due": 126}\n') == [
        "Job pullback outcomes reported: status OK, scored 126, due 126"]
    assert relay.feed('{"status": "AI_OFF"}\n') == ["Job pullback outcomes reported: status ai off"]
    assert relay.feed("alert confidence 2026-11-16: 22 sessions, 139 buckets\n") == [
        "alert confidence 2026-11-16: 22 sessions, 139 buckets"]   # a plain line passes as printed
    assert relay.close() == [f"Job pullback outcomes: its raw output is kept in {tmp_path / 'pullback_outcomes.log'}"]
    assert (tmp_path / "pullback_outcomes.log").read_text(encoding="utf-8").splitlines() == [
        '{"status": "OK", "scored": 126, "due": 126}', '{"status": "AI_OFF"}']


def test_a_pretty_printed_block_is_one_line_and_nested_parts_are_counted(tmp_path):
    relay = plain_output.Relay("paper_replay", tmp_path / "paper_replay.log")
    shown = [line for raw in (BLOCK + "\n").splitlines(keepends=True) for line in relay.feed(raw)]
    assert shown == ["Job paper replay reported: written 3 items, session 2026-11-17, skipped 0"]
    assert json.loads((tmp_path / "paper_replay.log").read_text(encoding="utf-8")) == json.loads(BLOCK)
    nested = plain_output.value_words({"status": "OK", "in_use": "v1", "scores": {"v1": {}, "v2": {}}, "note": None})
    assert nested == "status OK, in use v1, scores (2 parts)"


def test_text_that_only_looks_like_json_passes_as_printed():
    relay = plain_output.Relay("x", None)
    assert relay.feed("[T-001] Live recorder started for 2026-11-17.\n") == ["[T-001] Live recorder started for 2026-11-17."]
    assert relay.feed("{\n") == [] and relay.feed("not json\n") == [] and relay.feed("}\n") == ["{", "not json", "}"]
    assert relay.close() == []


class Process:
    def __init__(self, out: bytes, err: bytes = b""):
        self.stdout, self.stderr, self.pid = io.BytesIO(out), io.BytesIO(err), 0

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def test_the_runner_relays_a_jobs_stdout_in_words(tmp_path, monkeypatch):
    out = io.BytesIO()
    monkeypatch.setattr(runner.sys, "stdout", type("S", (), {"buffer": out})())
    proc = Process(b'{"session": "2026-11-18", "files": 20, "symbols": 761}\nwritten 20 files\n')
    code, reason, _ = runner.subprocess_executor(runner.Job(name="backtest_verdicts", module="m"), [], 60,
                                                 popen=lambda *a, **k: proc, output_dir=tmp_path)
    assert (code, reason) == (0, None)
    assert out.getvalue().decode("utf-8").splitlines() == [
        "INFO  Job backtest verdicts reported: session 2026-11-18, files 20, symbols 761", "INFO  written 20 files",
        f"INFO  Job backtest verdicts: its raw output is kept in {tmp_path / 'backtest_verdicts.log'}"]   # T-3807: every line has a level


def test_the_runner_keeps_job_output_beside_its_state(tmp_path):
    from jobs.jobs import parse_config
    (tmp_path / "cal.json").write_text(json.dumps({"schema_version": 1, "exchange": "NSE", "year": 2026,
                                                   "sources": ["test"], "holidays": [],
                                                   "special_sessions_pending_times": []}))
    settings = parse_config({"settings": {"state_file": str(tmp_path / "state" / "state.json"),
                                          "calendar_file": str(tmp_path / "cal.json")}, "jobs": []})
    r = runner.Runner(settings)
    assert r.executor.func is runner.subprocess_executor
    assert r.executor.keywords == {"output_dir": tmp_path / "state" / "job-output"}
    fake = runner.Runner(settings, executor=print)   # a test's own executor is left as given
    assert fake.executor is print


def test_t3872_the_loops_own_actions_print_their_data_in_words(tmp_path):
    """T-3872 (jobs log 19 Nov 06:26-08:13 IST: '{"status": "OK", "observed": 0, "indexed": 0}' every 30 minutes, the
    GIFT NIFTY and settled-close answers as raw JSON): only jobs started through the runner passed the relay; the
    loop's own actions were started with their stdout inherited. Old code: jobs.loop had no start_action and the raw
    line went to the container's log as printed."""
    import subprocess

    from jobs import loop
    out, calls = io.BytesIO(), []

    def popen(command, **kw):
        calls.append((command, kw))
        return Process(b'{"status": "OK", "observed": 0, "indexed": 0}\nNews read: nothing new\n')

    proc = loop.start_action("aiad_intake", ["python", "-m", "jobs.ai_intake"], output_dir=tmp_path, popen=popen,
                             out=type("S", (), {"buffer": out})())
    proc.relay_reader.join(10)
    assert out.getvalue().decode("utf-8").splitlines() == [
        "INFO  Job ai news intake reported: status OK, observed 0, indexed 0", "INFO  News read: nothing new"]   # no closing line every 30 min
    assert (tmp_path / "ai_news_intake.log").read_text(encoding="utf-8").splitlines() == [
        '{"status": "OK", "observed": 0, "indexed": 0}']                       # the raw answer is kept
    kw = calls[0][1]
    assert kw["stdout"] == subprocess.PIPE and "stderr" not in kw            # stderr stays the container's own
    assert kw["env"]["MM_STDERR_RELAYED"] == "1"                             # the action mirrors nothing itself: no line twice
    # the batch pass and the rebuild are `jobs.cli run`: the runner relays each of its jobs, the loop pipes nothing
    for name in loop.RUNNER_ACTIONS:
        calls.clear()
        loop.start_action(name, ["python", "-m", "jobs.cli", "run"], output_dir=tmp_path, popen=popen)
        assert calls == [(["python", "-m", "jobs.cli", "run"], {})]
    calls.clear()
    loop.start_action("stale_rebuild", ["x"], {"MIA_BACKTEST_WORKERS": "4"}, popen=popen)
    assert calls == [(["x"], {"env": {"MIA_BACKTEST_WORKERS": "4"}})]        # its pool setting still reaches it


def test_t3872_the_session_recorder_lines_carry_no_ticket_code():
    source = (Path(__file__).resolve().parents[2] / "backtest" / "tools" / "live_session_recorder.py").read_text(encoding="utf-8")
    assert "[T-001]" not in source and source.count('print(f"Session recorder: ') >= 5   # old: every line began '[T-001]'


def test_t3807_a_printed_line_without_an_owner_level_says_info_and_one_with_a_level_is_left_alone():
    """Old code: the jobs container's printed lines ('Job ai news intake reported: ...', 'tomorrow's watchlist, morning
    rebuild: BUILT') carried no level among lines that all start INFO / WARN / ALERT."""
    assert plain_output.with_level("tomorrow's watchlist, morning rebuild: BUILT") == "INFO  tomorrow's watchlist, morning rebuild: BUILT"
    for line in ("INFO  already said", "WARN  degraded, carries on", "ALERT the owner must act"):
        assert plain_output.with_level(line) == line
    assert plain_output.with_level("INFORMATION about a job") == "INFO  INFORMATION about a job"   # a word that only starts like a level
