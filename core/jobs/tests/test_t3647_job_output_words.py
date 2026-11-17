"""T-3647 (owner 15 Nov 2026: every log the owner reads is user-understandable, raw detail in a debug file). Old code:
the runner let a job's stdout through as printed, so the jobs log held raw JSON ({"status": "OK", "observed": 0,
"indexed": 0} 242 times on 17 Nov, 60-line pretty blocks from the paper replay). Now each JSON value is one plain line
and its raw text goes to the job's detail file. Fake process and fixed data: no sleeps, no real job."""
from __future__ import annotations

import io
import json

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
        "Job backtest verdicts reported: session 2026-11-18, files 20, symbols 761", "written 20 files",
        f"Job backtest verdicts: its raw output is kept in {tmp_path / 'backtest_verdicts.log'}"]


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
