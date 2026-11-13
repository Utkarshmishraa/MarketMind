"""T-3004 (audit F15, 6 Nov 2026): the ideas service's paper-ledger jobs write the batch runner's result file without
importing the jobs package in-process. The file contract (writer, reader, verdict) lives in shared.contracts.batch_result
and the jobs runner judges with the very same functions. Old code: ideas.paper_ledger.report_job imported jobs.result, so
with the jobs package unavailable the paper ledger's result raised ImportError."""
from __future__ import annotations

import sys

from ideas import paper_ledger
from shared.contracts import batch_result


def test_the_paper_ledger_result_needs_no_jobs_package(monkeypatch, tmp_path):
    for name in [n for n in sys.modules if n == "jobs" or n.startswith("jobs.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "jobs", None)   # any import of it now raises ImportError
    out = tmp_path / "result.json"
    monkeypatch.setenv(batch_result.ENV, str(out))
    paper_ledger.report_job(3, 3, 3, detail="paper ledger 2026-11-12: 3 entered ideas")
    data = batch_result.read(out)
    assert data["produced"] == 3 and data["present"] == 3 and data["detail"].startswith("paper ledger")
    assert batch_result.judge(data, require_output=True) == ("OK", "paper ledger 2026-11-12: 3 entered ideas")


def test_the_jobs_runner_judges_with_the_same_contract():
    from jobs import runner
    assert runner.job_result is batch_result
