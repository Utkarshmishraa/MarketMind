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


def test_t4143_six_failed_tries_of_one_job_read_as_one_fact():
    """Live 17 Nov 2026: the Jobs drawer said 'Failed jobs (24 h) 6' while the page said '1 failed': six failed tries of
    one job (mood_history). Old code: the card carried only the count 6, and its words named no job for it."""
    rows = [*ROWS[:50], {"job": "mood_history", "session": "2026-11-12", "status": "FAILED"}]
    jobs = ops_board.jobs_view(rows, NOW, None, trading_day=False)
    probe = {"services": {}, "batch_failures_24h": 6, "batch_failed_jobs_24h": ["mood_history"]}
    card = ops_board.build_card("jobs", "Jobs", "BATCH_SCHEDULER", None, status=STATUS, summary={}, probe=probe,
                                hist=HIST, jobs=jobs)
    assert card["message"].startswith("1 job(s) failed (mood_history)")
    assert "; 6 failed run(s) in the last 24 h of 1 job(s) (mood_history), every try counted" in card["message"]
    assert card["batch_failed_jobs_24h"] == ["mood_history"] and card["jobs_failed_now"] == 1
    # every latest run fine again: the earlier failed tries still name their job
    fine = ops_board.build_card("jobs", "Jobs", "BATCH_SCHEDULER", None, status=STATUS, summary={}, probe=probe,
                                hist=HIST, jobs=ops_board.jobs_view(ROWS, NOW, None, trading_day=False))
    assert fine["message"].startswith("6 failed job run(s) in the last 24 h of 1 job(s) (mood_history), every try counted; ")


def test_t4143_the_scheduler_note_is_in_plain_words():
    message = ops_board.jobs_view(ROWS, NOW, None, trading_day=False)["message"]
    assert message.endswith("(it runs jobs on a timetable and serves no pages, so it has no speed, CPU or memory figures)")
    assert "scheduler" not in message and "probe" not in message      # old: '(a scheduler, not a web service: ... probe)'


def test_t4143_the_failed_jobs_are_read_from_the_stored_failure_events(tmp_path):
    import json
    from datetime import timedelta
    from ideas import ops_board_history
    from ideas.operations import Operations
    from ideas.storage import Repository
    ops = Operations(Repository(tmp_path / "orchestrator.sqlite3"), {})
    with ops.store.connect() as conn:
        for n, (job, hours) in enumerate([("mood_history", 1), ("mood_history", 2), ("warm_option_history", 3),
                                           ("old_job", 30)]):
            at = (NOW - timedelta(hours=hours)).isoformat()
            payload = {"event_id": f"f{n}", "timestamp": at, "service": "BATCH_SCHEDULER", "event": "batch_job_failed",
                       "data": {"job": job, "status": "FAILED"}}
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"f{n}", at, "BATCH_SCHEDULER", "batch_job_failed", json.dumps(payload)))
    probe = ops_board_history.latest_probe(ops.store, NOW)
    assert probe["batch_failures_24h"] == 3 and probe["batch_failed_jobs_24h"] == ["mood_history", "warm_option_history"]
