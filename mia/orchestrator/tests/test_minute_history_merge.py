"""Archiving one new day must never shrink the stored minute history (SIMULATED candles)."""
from replay_lab.tools.fetch_minute_history import merge_candles


def test_merge_keeps_history_and_updates_overlaps():
    old = [["2026-07-01T09:15:00+0530", 1, 2, 1, 2, 10], ["2026-10-01T09:15:00+0530", 5, 6, 5, 6, 10]]
    new = [["2026-10-01T09:15:00+0530", 5, 7, 5, 7, 12], ["2026-10-05T09:15:00+0530", 8, 9, 8, 9, 20]]
    merged = merge_candles(old, new)
    assert [c[0][:10] for c in merged] == ["2026-07-01", "2026-10-01", "2026-10-05"]
    assert merged[1][2] == 7  # re-fetched candle wins
