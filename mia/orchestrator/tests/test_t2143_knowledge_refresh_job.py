"""T-2143 (owner 29 Oct: "RAG is not visible and not used"): AIAD's knowledge index is refreshed once per session in
the after-close chain (never in the session), through the same AIAD client as the intake. Old code: no refresh route
was called and no chain job existed. SIMULATED AIAD answers."""
from __future__ import annotations

import json

import httpx

from batch_scheduler import aiad_intake
from batch_scheduler.jobs import load_settings
from batch_scheduler.tests.test_t1206_aiad_intake_loop import token  # noqa: F401 - the shared token fixture


def test_the_chain_refreshes_the_index_after_the_close_and_not_kite_heavy():
    jobs = load_settings().jobs
    names = [j.name for j in jobs]
    job = next(j for j in jobs if j.name == "knowledge_refresh")
    assert job.module == "batch_scheduler.aiad_intake" and job.args == ("--refresh",)
    assert job.after_close_minutes == 30 and job.require_output is True
    assert names.index("knowledge_refresh") < names.index("chain_summary")


def test_the_refresh_posts_to_the_refresh_route_and_reports_the_index(token, tmp_path, monkeypatch):  # noqa: F811
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"status": "OK", "documents": 25816, "chunks": 31008, "fts_added": 0,
                                         "fts_removed": 0, "seconds": 1.4})
    code, out = aiad_intake.run(httpx.MockTransport(handler), path=aiad_intake.REFRESH)
    assert code == 0 and seen == ["http://ai:8766/v1/knowledge/refresh"]
    assert out == {"status": "OK", "documents": 25816, "chunks": 31008, "fts_added": 0, "fts_removed": 0, "seconds": 1.4}


def test_main_reports_output_and_a_busy_store_is_retried_not_done(token, tmp_path, monkeypatch, capsys):  # noqa: F811
    result = tmp_path / "result.json"
    monkeypatch.setenv("BATCH_RESULT_FILE", str(result))
    monkeypatch.setattr(aiad_intake, "run", lambda **kw: (0, {"status": "OK", "documents": 3}))
    assert aiad_intake.main(["--refresh"]) == 0
    assert json.loads(result.read_text(encoding="utf-8"))["produced"] == 1
    monkeypatch.setattr(aiad_intake, "run", lambda **kw: (0, {"status": "ALREADY_RUNNING"}))
    assert aiad_intake.main(["--refresh"]) == 1
