"""T-2151: AIAD's news story summaries run in the after-close chain (job news_summaries) before chain_summary, so before
the night rest stops Ollama. Old code: no job and no route were called, so every story's AI summary stayed NOT_RUN.
SIMULATED AIAD answers; no real model is called."""
from __future__ import annotations

import logging

import httpx

from batch_scheduler import aiad_intake
from batch_scheduler.jobs import load_settings
from batch_scheduler.tests.test_t1206_aiad_intake_loop import token  # noqa: F401 - the shared token fixture


def test_the_chain_summarises_news_before_the_summary_and_the_rest():
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    job = next(j for j in jobs if j.name == "news_summaries")
    assert job.module == "batch_scheduler.aiad_intake" and job.args == ("--news-summaries",)
    assert job.after_close_minutes == 30 and job.require_output is True and job.kite_heavy is False
    assert names.index("news_summaries") < names.index("chain_summary")


def test_the_job_posts_to_the_summaries_route_and_reports_provider_and_model(token):  # noqa: F811
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"status": "OK", "pending": 2, "summarised": 2, "failed": 0,
                                         "provider": "local", "model": "qwen3:8b", "reason": None})
    code, out = aiad_intake.run(httpx.MockTransport(handler), path=aiad_intake.NEWS)
    assert code == 0 and seen == ["http://ai:8766/v1/news/summaries"]
    assert out["summarised"] == 2 and out["provider"] == "local" and out["model"] == "qwen3:8b"


def test_a_model_failure_is_logged_and_retried_never_a_crash(token, caplog):  # noqa: F811
    def handler(_request):
        return httpx.Response(200, json={"status": "FAILED", "pending": 5, "summarised": 0, "failed": 1,
                                         "provider": "local", "model": None, "reason": "Ollama is not reachable"})
    with caplog.at_level(logging.WARNING, logger="batch_scheduler.aiad_intake"):
        code, out = aiad_intake.run(httpx.MockTransport(handler), path=aiad_intake.NEWS)
    assert code == 1 and out["reason"] == "Ollama is not reachable"
    record = next(r for r in caplog.records if r.getMessage() == "news_summaries_failed")
    assert record.log_fields["summarised"] == 0

    def partial(_request):
        return httpx.Response(200, json={"status": "PARTIAL", "pending": 5, "summarised": 3, "failed": 2,
                                         "provider": "local", "model": "qwen3:8b", "reason": "malformed chat response"})
    code, _ = aiad_intake.run(httpx.MockTransport(partial), path=aiad_intake.NEWS)
    assert code == 0   # some stories summarised: done; the rest stay "not summarised yet" for the next session
