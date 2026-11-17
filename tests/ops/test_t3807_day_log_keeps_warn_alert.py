"""T-3807 (review 17 Nov 2026): the services' console now says WARN / ALERT where it said ERROR / CRIT, so the whole-day
log copy (deploy/docker/log_copy.py) must keep those lines when the byte budget cuts an old hour to its error lines."""
from test_t3477_day_logs import lc


def test_warn_and_alert_lines_are_kept_and_info_is_not():
    keep = lc.ERROR_LINE.search
    assert keep("WARN  A read of the ideas service failed: /api/ideas/monitor answered 503 after 120 ms")
    assert keep("ALERT Job mood history for 2026-11-16: FAILED. To do: look at the job (ref 3f9a1c)")
    assert keep("2026-11-17T09:12:01.123Z WARN  Kite margins read (session invalid)")   # after a docker timestamp
    assert keep("ERROR old format line") and keep("Traceback (most recent call last):")
    assert not keep("INFO  Kite margins read (OK)")
    assert not keep("INFO  The warning light: warnings read")   # the words warn / alert inside a sentence are not a level
