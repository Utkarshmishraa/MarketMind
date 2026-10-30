"""T-2451 items 1 and 5: one timeout chain. The caller's time budget (`constraints.budget_seconds`) bounds AIAD's whole
run: every model attempt's timeout is cut to the time left, no retry starts without time for it, and a caller that
waits for its whole budget gets "timed_out" (job stopped) instead of a 202 it never collects.

Old code: AIAD capped the wait at 120 s while the Orchestrator waited 150 s and dropped the 202, the GPU kept working;
attempts ran with fixed 180-300 s timeouts whatever the caller's wait. Fixed clock, mocked model; no Ollama, no orders.
"""
from __future__ import annotations

import threading
import time

from aiad.api import app as api_app
from aiad.api.jobs import MAX_ANSWER_WAIT_SECONDS, REPLY_MARGIN_SECONDS, answer_budget
from aiad.core import trials
from aiad.core.local_run import RunReport
from aiad.storage.db import connect, migrate
from tests.test_service_api import BODY, auth, fake_result, poll, svc  # noqa: F401 - svc is a fixture


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _fail_report(timeout: float, clock: Clock, spend: float) -> RunReport:
    from aiad.providers.ollama_provider import ChatResult
    clock.now += spend
    return RunReport(model_id="qwen3:8b", outcome="fail", result=ChatResult(
        model="qwen3:8b", content="bad answer", done_reason="stop", total_seconds=spend))


def _run(monkeypatch, tmp_path, clock, deadline, spend, max_attempts=3):
    calls: list[float] = []

    def fake_run_task(prompt, conn, *, timeout, **kw):
        calls.append(timeout)
        assert "deadline" not in kw and "clock" not in kw   # the budget is the trial's, never a model option
        kw["validator"]("bad answer")
        return _fail_report(timeout, clock, spend)

    monkeypatch.setattr(trials, "run_task", fake_run_task)
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    out = trials.run_trial(conn, "p", lambda text: ["wrong"], category="c", validator_name="v",
                           max_attempts=max_attempts, timeout=300.0, deadline=deadline, clock=clock)
    return out, calls


def test_each_attempt_timeout_is_cut_to_the_time_left(monkeypatch, tmp_path):
    clock = Clock()
    out, calls = _run(monkeypatch, tmp_path, clock, deadline=clock.now + 147.0, spend=50.0)
    assert calls == [147.0, 97.0, 47.0]          # never the fixed 300 s once the caller's budget is shorter
    assert not out.passed and out.final_errors == ["wrong"]


def test_no_retry_starts_without_time_for_it(monkeypatch, tmp_path):
    clock = Clock()
    out, calls = _run(monkeypatch, tmp_path, clock, deadline=clock.now + 100.0, spend=90.0)
    assert len(calls) == 1                        # 10 s left < MIN_ATTEMPT_SECONDS: no second attempt
    assert out.final_errors == [trials.TIMED_OUT] and "time budget" in (out.escalation_note or "")
    assert len(out.attempts) == 1


def test_without_a_budget_the_attempts_are_unchanged(monkeypatch, tmp_path):
    clock = Clock()
    out, calls = _run(monkeypatch, tmp_path, clock, deadline=None, spend=200.0, max_attempts=2)
    assert calls == [300.0, 300.0] and len(out.attempts) == 2


def test_the_budget_is_the_callers_less_a_reply_margin_not_a_hidden_cap():
    assert answer_budget({"budget_seconds": 150}) == 150 - REPLY_MARGIN_SECONDS   # was cut to 120 s
    assert answer_budget({"budget_seconds": 10_000}) == MAX_ANSWER_WAIT_SECONDS - REPLY_MARGIN_SECONDS
    assert MAX_ANSWER_WAIT_SECONDS >= 150
    for missing in ({}, {"budget_seconds": None}, {"budget_seconds": "x"}, {"budget_seconds": 0},
                    {"budget_seconds": float("nan")}):
        assert answer_budget(missing) is None


def test_the_run_receives_the_callers_deadline(svc, monkeypatch):  # noqa: F811
    client, token, _ = svc
    seen: dict = {}

    def capture(req, conn, **kw):
        seen.update(kw)
        return fake_result(req, conn)

    monkeypatch.setattr(api_app, "run_intelligence", capture)
    body = {**BODY, "constraints": {"budget_seconds": 150}}
    before = time.monotonic()
    r = client.post("/v1/intelligence/analyze?wait=150", json=body, headers=auth(token))
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert before + 140 < seen["deadline"] <= time.monotonic() + 147


def test_a_caller_waiting_its_whole_budget_gets_timed_out_and_the_job_stops(svc, monkeypatch):  # noqa: F811
    client, token, _ = svc
    gate = threading.Event()
    cancelled: dict = {}

    def slow(req, conn, **kw):
        gate.wait(timeout=10)
        cancelled["flag"] = kw["cancelled"]()
        return fake_result(req, conn)

    monkeypatch.setattr(api_app, "run_intelligence", slow)
    body = {**BODY, "constraints": {"budget_seconds": REPLY_MARGIN_SECONDS + 1.0}}
    started = time.monotonic()
    r = client.post(f"/v1/intelligence/analyze?wait={REPLY_MARGIN_SECONDS + 1.0}", json=body, headers=auth(token))
    took = time.monotonic() - started
    assert r.status_code == 200, r.text                      # old code: 202, which the caller dropped
    assert r.json()["status"] == "timed_out" and "time budget" in r.json()["error"]
    assert took < REPLY_MARGIN_SECONDS + 1.0                  # answered before the caller gives up
    gate.set()
    done = poll(client, token, r.json()["job_id"])
    assert done["status"] == "cancelled" and cancelled["flag"] is True


def test_a_polling_caller_without_a_budget_still_gets_202(svc, monkeypatch):  # noqa: F811
    client, token, _ = svc
    gate = threading.Event()

    def slow(req, conn, **kw):
        gate.wait(timeout=10)
        assert "deadline" not in kw
        return fake_result(req, conn)

    monkeypatch.setattr(api_app, "run_intelligence", slow)
    r = client.post("/v1/intelligence/analyze?wait=0.3", json=BODY, headers=auth(token))
    assert r.status_code == 202
    gate.set()
    assert poll(client, token, r.json()["job_id"])["status"] == "done"
