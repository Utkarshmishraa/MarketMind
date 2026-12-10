"""T-3119: the after-close chain no longer writes uncited news summaries; its job asks ai for the day's meaning vectors
(T-3109), still before chain_summary, because the night rest stops the local model after the chain."""
from __future__ import annotations

import httpx

from jobs import ai_intake
from jobs.jobs import load_settings
from jobs.tests.test_t1206_ai_intake_loop import token  # noqa: F401 - the shared token fixture


def test_the_chain_asks_for_vectors_before_the_summary_and_the_rest():
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    assert "news_summaries" not in names
    job = next(j for j in jobs if j.name == "news_vectors")
    assert job.module == "jobs.ai_intake" and job.args == ("--news-vectors",)
    assert job.after_close_minutes == 30 and job.require_output is True and job.kite_heavy is False
    assert names.index("news_vectors") < names.index("chain_summary")


def test_the_job_posts_to_the_embed_route(token):  # noqa: F811
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"status": "OK", "queued": True})
    code, out = ai_intake.run(httpx.MockTransport(handler), path=ai_intake.NEWS)
    assert code == 0 and seen == ["http://ai:8766/v1/news/embed"]
    assert out == {"status": "OK", "queued": True}


def test_a_refused_run_fails_so_the_chain_can_try_again(token):  # noqa: F811
    code, out = ai_intake.run(httpx.MockTransport(lambda _r: httpx.Response(500)), path=ai_intake.NEWS)
    assert code == 1 and out["status"] == "FAILED"


def test_with_ai_off_the_night_jobs_are_done_not_failed(monkeypatch, capsys):
    from jobs import ai_intake
    monkeypatch.setattr(ai_intake, "run", lambda **kw: (ai_intake.AI_OFF, {"status": "AI_OFF"}))
    assert ai_intake.main(["--refresh"]) == 0 and ai_intake.main(["--news-vectors"]) == 0
    assert "AI is off" in capsys.readouterr().out
    assert ai_intake.main([]) == ai_intake.AI_OFF   # the loop's intake logs it once itself

