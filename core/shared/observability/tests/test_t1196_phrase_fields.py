"""T-1196: every console phrase renders from the record's structured fields alone (never prints {braces}), and a field a
phrase already shows is not repeated in the trailing list."""
import re

import pytest

from shared.observability.console_text import PHRASES, sentence, text_line


@pytest.mark.parametrize("event", sorted(PHRASES))
def test_every_phrase_renders_from_fields_only(event):
    names = re.findall(r"{(\w+)}", PHRASES[event])
    fields = {n: f"v{i}" for i, n in enumerate(names)}
    line = text_line({"level": "INFO", "message": event, "event": event, "fields": fields})
    assert "{" not in line and "}" not in line, line
    for value in fields.values():
        assert line.count(value) == 1, line   # in the phrase, not again in the trailing list


def test_field_carried_feed_events_old_bug():
    # was: 'Kite live feed reconnected after {gap_seconds} s (gap seconds 4.2, minutes 1, symbols 30)'
    assert (text_line({"level": "INFO", "message": "ws_reconnected", "event": "ws_reconnected",
                       "fields": {"gap_seconds": 4.2, "minutes": 1, "symbols": 30}})
            == "INFO  Kite live feed reconnected after 4.2 s (minutes 1, symbols 30)")
    assert (text_line({"level": "INFO", "message": "gap_detected", "event": "gap_detected",
                       "fields": {"symbols": 3, "minutes": 5, "cause": "queue_overflow"}})
            == "INFO  Market data gap found: 3 symbols, 5 minutes (refilling) (cause queue overflow)")


def test_a_missing_value_drops_the_placeholder_part_never_prints_braces():
    assert sentence("ws_reconnected", "ws_reconnected") == "Kite live feed reconnected after"
    assert "{" not in sentence("gap_detected", "gap_detected")


def test_supervisor_degradation_and_recovery_lines_read_from_extra_fields():
    assert (text_line({"level": "ERROR", "message": "worker_failing", "event": "worker_failing",
                       "fields": {"worker": "early_exit_worker", "consecutive_failures": 3, "error_class": "OSError"}})
            == "WARN  Service degraded: early exit worker is failing (consecutive failures 3, error class OSError)")


def test_t2137_queue_spilled_reads_as_a_sentence_not_the_event_name():
    # was: 'Queue spilled (spilled 120)'
    assert (text_line({"level": "WARNING", "message": "queue_spilled", "event": "queue_spilled",
                       "fields": {"spilled": 120}})
            == "WARN  Market data queue full: 120 ticks saved to disk instead (none lost)")
