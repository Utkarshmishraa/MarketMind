"""The cache windows two route groups of the ideas router read (T-2146: moved out of ideas/router.py unchanged).

MONITOR_REUSE_SECONDS: the shared card annotation (card_annotation) and the /monitor snapshot (monitor_view).
kept_clock: the kept Ideas (idea_lists) and Inbox (inbox_reads) list bodies. Tests pin both here."""
from __future__ import annotations

import time

# T-262: concurrent GET /monitor calls share one computation, and a finished body is reused for this long. A technical
# cache window (no trading value): the dashboard polls every monitoring.poll_seconds (15 s), so this only coalesces
# bursts (several tabs and views polling together). Any write through this router ends the window at once.
# T-1267 (21 Oct session: 1,207 of 1,526 slow builds were separate full-view rebuilds of the same state): 2 -> 5 s, and
# the full, desk and alerts views of one (mode, segment) share ONE build; only the rendering differs per view.
MONITOR_REUSE_SECONDS = 5.0
kept_clock = time.monotonic   # the kept Ideas / Inbox list bodies' age (read_flights.KeptAnswers; a test pins it)
