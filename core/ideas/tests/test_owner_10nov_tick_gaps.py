"""Owner 10 Nov 2026 (System fixes): "Ticks: 10 gaps" (19 Oct to 2 Nov, before the current collector; Kite keeps no tick
history) needed you. Old, unrecoverable gaps are now information with the count only; a gap in the latest sessions still
needs a look. Fails on the old code ("10 gaps", check). Fixed windows; no network."""
from __future__ import annotations

from ideas import data_collection

WINDOW = ["2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27",
          "2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05",
          "2026-11-06", "2026-11-09"]
OLD_GAPS = {"2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28",
            "2026-10-29", "2026-10-30", "2026-11-02"}


def _ticks(missing: set[str]) -> dict:
    held = {d: 200 for d in WINDOW if d not in missing}
    held["2026-10-16"] = 200   # the tape starts before the window
    return {"held": held}


def test_old_tick_gaps_are_information_with_the_count_only():
    row = data_collection.live_row("ticks", _ticks(OLD_GAPS), WINDOW, "closed", None)
    assert row["tone"] == "ok" and row["word"] == "10 old gaps"
    assert len(row["gaps"]) == 10


def test_a_tick_gap_in_the_latest_sessions_still_needs_a_look():
    row = data_collection.live_row("ticks", _ticks(OLD_GAPS | {"2026-11-06"}), WINDOW, "closed", None)
    assert row["tone"] == "check" and row["word"] == "11 gaps"


def test_recoverable_bars_keep_their_gap_check():
    row = data_collection.live_row("bars_1m", _ticks(OLD_GAPS), WINDOW, "closed", None)
    assert row["tone"] == "check"
