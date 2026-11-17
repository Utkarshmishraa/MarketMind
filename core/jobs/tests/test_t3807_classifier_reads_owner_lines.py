"""T-3807 (review 17 Nov 2026): a job's console line is now plain words ("could not connect"); the failure classifier
(jobs.retry_policy.classify) reads the job's stderr tail by class names and "[Errno N]". A job that logs its error in
the new words and exits non-zero must still be classed PERMANENT, not TRANSIENT: the owner line keeps the class name
beside the words ("no permission (PermissionError)") and keeps "[Errno 13]" in a detail."""
from jobs import retry_policy
from shared.observability.console_text import text_line


def _tail(error, detail=None):
    message = f"job_step_failed error={error}" + (f" detail={detail}" if detail else "")
    return text_line({"level": "ERROR", "message": message})


def test_a_permission_failure_logged_in_words_is_still_permanent():
    assert retry_policy.classify(1, _tail("PermissionError"))[0] == retry_policy.PERMANENT
    assert retry_policy.classify(1, _tail("OSError", "[Errno 13] Permission denied: '/x'"))[0] == retry_policy.PERMANENT


def test_a_connection_failure_logged_in_words_keeps_its_class_name():
    line = _tail("ConnectError")
    assert "could not connect" in line and retry_policy._CONNECT.search(line)
