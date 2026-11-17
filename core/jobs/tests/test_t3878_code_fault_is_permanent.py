"""T-3878: the nightly mood_history job failed on a fault in its own code (``KeyError: 'id'``) and was classed TRANSIENT,
so it ran three times a night (04:43, 04:58, 05:58 IST, 17 Nov 2026) for the same certain failure. A traceback that
ends in a programming error is PERMANENT: it stops at once with its reason in plain words. On the old code the
classifier returns TRANSIENT for every case below and the runner runs the job twice in the first pass."""
from __future__ import annotations

from jobs import retry_policy
from jobs.runner import FAILED
from jobs.tests.test_t930_batch_retry_cap import MON, PASSES, Exec, job, run, settings_for, state

# the job's own stderr of 17 Nov 05:58:48 (jobs log), shortened to the frames that matter
MOOD_HISTORY_TAIL = (
    "Traceback (most recent call last):\n"
    '  File "/opt/mia/ideas/mood/history_job.py", line 240, in main\n'
    "    run(args.max_days, cfg)\n"
    '  File "/opt/mia/ideas/mood/history_job.py", line 148, in <setcomp>\n'
    '    want = {h["id"] for g in picks.values() for h in g["points"].values()}\n'
    "             ~^^^^^^\n"
    "KeyError: 'id'\n")


def test_a_traceback_ending_in_a_key_error_is_a_permanent_code_fault():
    cls, why = retry_policy.classify(1, MOOD_HISTORY_TAIL)
    assert cls == retry_policy.PERMANENT
    assert why == "a fault in the job's code (KeyError)"


def test_other_code_faults_are_permanent_too():
    for line in ("TypeError: 'NoneType' object is not subscriptable", "AttributeError: 'dict' object has no attribute 'x'",
                 "NameError: name 'foo' is not defined", "IndexError: list index out of range"):
        assert retry_policy.classify(1, f"Traceback (most recent call last):\n{line}\n")[0] == retry_policy.PERMANENT


def test_a_code_fault_named_only_in_an_earlier_warning_does_not_relabel_the_failure():
    tail = "WARNING skipped a row (KeyError: 'x')\nTraceback (most recent call last):\nTimeoutError: read timed out\n"
    assert retry_policy.classify(1, tail) == (retry_policy.TRANSIENT, None)


def test_a_value_error_on_data_stays_transient():
    tail = "Traceback (most recent call last):\nValueError: No current NFO catalogue entry for NIFTY\n"
    assert retry_policy.classify(1, tail)[0] == retry_policy.TRANSIENT


def test_mood_history_code_fault_runs_once_per_session_with_its_reason(tmp_path):
    s = settings_for(tmp_path, [job("mood_history", catch_up="latest", max_retries=1)])
    ex = Exec((1, "exit code 1: KeyError: 'id'", MOOD_HISTORY_TAIL))
    for now in PASSES:
        run(s, ex, now)
    assert len(ex.calls) == 1                         # old code: 2 in the first pass, then back-off passes
    rec = state(tmp_path)["jobs"]["mood_history"][MON.isoformat()]
    assert rec["status"] == FAILED and rec["failure_class"] == "PERMANENT" and rec["next_attempt_at"] is None
    assert "KeyError: 'id'" in rec["reason"]
    assert ("stopped after 1 attempt(s): permanent failure (a fault in the job's code (KeyError)), a retry cannot fix"
            in rec["retry_status"])
