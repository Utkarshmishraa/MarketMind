"""T-3468 (live 13 Nov 10:16, /api/shell/health; still live 14 Nov: '54 of 54 jobs done'): the header's Nightly jobs
item said 'A job failed' while its words said '51 of 51 jobs done'. Root cause: the jobs card turns WARN for any failed
job run in the last 24 h (batch_failures_24h) even when every job's latest run then succeeded, but its words were only
the latest-run count. The card's words now name the failed run, and the glance says a run failed, not a job.
Simulated job rows and probe counts; no network."""
from __future__ import annotations

from datetime import datetime, timezone

from ideas import header_facts as hf, ops_board

NOW = datetime(2026, 11, 13, 4, 46, tzinfo=timezone.utc)
ROWS = [{"job": f"job{i}", "session": "2026-11-12", "status": "SUCCESS"} for i in range(51)]
STATUS = {"sources": {}}
HIST = {"baseline": {}, "sparklines": {}, "restarts": {}, "stack_restarts": {}}


def _card(rows, failures_24h):
    jobs = ops_board.jobs_view(rows, NOW, None, trading_day=False)
    probe = {"services": {}, "batch_failures_24h": failures_24h}
    return ops_board.build_card("jobs", "Jobs", "BATCH_SCHEDULER", None, status=STATUS, summary={}, probe=probe,
                                hist=HIST, jobs=jobs)


def test_an_earlier_failed_run_is_in_the_words_and_the_glance_says_a_run():
    card = _card(ROWS, 1)
    assert card["health"] == "WARN"
    assert card["message"].startswith("1 failed job run(s) in the last 24 h; 51 of 51 jobs done")   # old: no failure
    item = hf.jobs_item([card])
    assert item["level"] == "watch" and item["glance"] == "A run failed"                          # old: A job failed


def test_a_latest_run_failure_still_says_a_job_failed():
    rows = [*ROWS[:50], {"job": "warm_option_history", "session": "2026-11-12", "status": "FAILED"}]
    card = _card(rows, 1)
    assert card["message"].startswith("1 job(s) failed (warm_option_history)")
    assert hf.jobs_item([card])["glance"] == "A job failed"


def test_no_failure_is_fine():
    card = _card(ROWS, 0)
    assert card["health"] == "OK" and card["message"].startswith("51 of 51 jobs done")
    assert hf.jobs_item([card])["glance"] == "Fine"
