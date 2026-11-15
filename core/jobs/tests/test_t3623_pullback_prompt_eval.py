"""T-3623: the nightly test-set run of the pullback read's prompt versions asks shared.session first and runs only off-market.
Old code: no such job. Mocked ai/, fixed clock."""
from __future__ import annotations

import json
from datetime import datetime

import httpx
import yaml

from jobs import jobs, pullback_prompt_eval as job
from shared.contracts.session_date import IST

FREEZE = ("08:15", "15:45")
SCORES = {"v1": {"called": 70, "right": 40, "fails_right": 52, "edge": -0.17, "hallucination_rate": 0.05, "p50_seconds": 4.1, "brier": 0.3}}


def ai(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"label": "AI", "in_use_before": "v1", "in_use": "v1", "scores": SCORES})
    return httpx.MockTransport(handler)


def test_in_the_freeze_window_of_a_trading_day_nothing_runs(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    seen: list = []
    out = job.run(datetime(2026, 11, 9, 10, 0, tzinfo=IST), transport=ai(seen), anchors=FREEZE)   # a Monday session
    assert out["status"] == "HELD" and not seen


def test_after_the_close_it_runs_the_test_set_and_reports_each_version(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    seen: list = []
    out = job.run(datetime(2026, 11, 9, 16, 30, tzinfo=IST), transport=ai(seen), anchors=FREEZE)
    assert seen == [("/v1/pullback/eval", {"off_market": True})]
    assert out["status"] == "OK" and out["scores"]["v1"] == {k: SCORES["v1"][k] for k in ("called", "right", "fails_right", "edge",
                                                                                          "hallucination_rate", "p50_seconds")}


def test_ai_off_is_not_a_failure(monkeypatch):
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)
    monkeypatch.delenv("SCHEDULER_AIAD_TOKEN_FILE", raising=False)
    assert job.run(datetime(2026, 11, 15, 20, 0, tzinfo=IST), anchors=FREEZE)["status"] == "AI_OFF"


def test_the_job_runs_in_the_after_close_chain_before_the_summary():
    rows = {row["name"]: row for row in yaml.safe_load(jobs.CONFIG_PATH.read_text(encoding="utf-8"))["jobs"]}
    names = list(rows)
    assert names.index("pullback_outcomes") < names.index("pullback_prompt_eval") < names.index("chain_summary")
    assert rows["pullback_prompt_eval"]["kite_heavy"] is False and rows["pullback_prompt_eval"]["timeout_seconds"] > job.TIMEOUT_SECONDS
