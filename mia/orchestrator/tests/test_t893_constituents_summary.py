"""T-893: the event-download summary reported "nifty50_constituents: OK (0 fetched, 0 stored)" although 50 rows were
stored (the source keeps a list, not events). The line now says how many constituents were stored."""
from market_events.cli import summary_line


def test_constituents_line_reports_the_rows_not_zero_events():
    line = summary_line("nifty50_constituents", {"status": "OK", "fetched": 0, "stored": 0, "constituents": 50,
                                                 "fetched_on": "2026-10-17", "changed_symbols": []})
    assert line == "nifty50_constituents: OK (50 constituents, fetched 2026-10-17)"


def test_event_sources_and_errors_unchanged():
    assert summary_line("nse_event_calendar", {"status": "OK", "fetched": 93, "stored": 93}) == "nse_event_calendar: OK (93 fetched, 93 stored)"
    assert summary_line("x", {"status": "FAILED", "error": "timeout"}) == "x: FAILED (timeout)"
