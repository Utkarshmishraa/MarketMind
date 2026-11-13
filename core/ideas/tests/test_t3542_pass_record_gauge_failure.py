"""T-3542: a heap gauge that fails is logged (shared.observability) and marked on the pass line, never swallowed.

Old code: ``IdeaService._record_pass`` caught every exception of ``pass_record.heap_gauge`` and wrote only
``{"error": <type>}``; nothing was logged, so on 14 Nov 2026 an ImportError of a moved module left every pass line
without its gauge unseen. Synthetic service, no network; the clock is fixed."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime

from ideas.ideas import pass_record
from ideas.ideas.series import IST
from ideas.tests.test_t3013_slow_pass_growth import _service
from shared import memory_trim

SESSION = date(2026, 11, 13)


def _broken_gauge(_service):
    raise ImportError("No module named 'ideas.ideas.rvol'")


def test_a_failed_heap_gauge_is_logged_once_and_marked_on_the_pass_line(tmp_path, monkeypatch, caplog):
    service, _kite, _names = _service(tmp_path, monkeypatch)
    monkeypatch.setattr(pass_record, "heap_gauge", _broken_gauge)
    monkeypatch.setattr(memory_trim, "trim", lambda: {"trimmed_mb": 0.0})
    now = datetime(2026, 11, 13, 10, 0, tzinfo=IST)
    with caplog.at_level(logging.WARNING):
        asyncio.run(service._record_pass("slow", now, SESSION, 1.25, {"bars": 0.5}, {"ideas": 3}))
    line = pass_record.read(service.pass_log_dir, SESSION)[0]
    assert line["heap"]["gauge_error"] == "ImportError" and line["lane"] == "slow"
    events = [r for r in caplog.records if getattr(r, "log_event", None) == "idea_pass_heap_gauge_failed"]
    assert len(events) == 1
    assert events[0].levelno == logging.WARNING and events[0].exc_info[0] is ImportError
    assert events[0].log_fields["error_type"] == "ImportError"


def test_a_working_gauge_carries_no_marker(tmp_path, monkeypatch):
    service, _kite, _names = _service(tmp_path, monkeypatch)
    heap = pass_record.heap_or_marker(service)
    assert "gauge_error" not in heap and "bars" in heap
