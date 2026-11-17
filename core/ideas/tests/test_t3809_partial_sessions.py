"""T-3809 (System page 17 Nov 2026, readiness "Market data: Collection gap"): "Ticks 1 partial session" was Sun 8 Nov, the
one-hour Muhurat session (short by design); "1-minute bars 4 partial sessions" were 19-23 Oct, three weeks old. A special
session is never partial; an older partial session is information that says what can still be done (ticks: Kite keeps
no tick history; bars: only the off-market bar repair from Kite's 1-minute history). A partial session among the newest
sessions still needs a look. Fails on the old code (check, "1 partial session" / "4 partial sessions"). Fixed windows."""
from __future__ import annotations

from ideas import data_collection as dc

# the 20 sessions up to Mon 16 Nov 2026 (10 Nov a holiday, 8 Nov the Muhurat session)
WINDOW = ["2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29",
          "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06", "2026-11-08", "2026-11-09",
          "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16"]


def _row(key, low):
    held = {d: 220 for d in WINDOW}
    held.update({d: 20 for d in low})
    return dc.live_row(key, {"held": held, "error": None}, WINDOW, "closed", None)


def test_the_muhurat_session_is_short_by_design_not_partial():
    assert "2026-11-08" in dc._special_sessions()
    row = _row("ticks", ["2026-11-08"])
    assert row["tone"] == "ok" and row["partial"] == [] and row["word"] == "Healthy"
    assert "Sun 8 Nov: a short special session, fewer symbols by design" in row["text"]


def test_old_partial_bars_are_information_with_what_can_still_be_done():
    row = _row("bars_1m", ["2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23"])
    assert row["tone"] == "ok" and row["word"] == "4 old partial sessions"
    assert "only Kite's 1-minute history can fill them, by the off-market bar repair" in row["text"]
    ticks = _row("ticks", ["2026-10-21"])
    assert ticks["word"] == "1 old partial session" and "Kite keeps no tick history: not recoverable" in ticks["text"]


def test_a_partial_session_among_the_newest_still_needs_a_look():
    row = _row("bars_1m", ["2026-10-21", "2026-11-13"])
    assert row["tone"] == "check" and row["word"] == "2 partial sessions"
