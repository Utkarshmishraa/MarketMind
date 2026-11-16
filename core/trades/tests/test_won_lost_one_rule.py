"""Owner 16 Nov 2026: one won/lost rule. A closed trade is won or lost by its NET result after charges; today and the
week both count it with view_parts.tally() over the closed rows (only the window differs). Root cause of the bug: the
book's today.won/lost came from fills_basis.day_summary, which counts each leg's GROSS realised before charges, so a
small gross win eaten by charges read "won" today and "lost" in the week (16 Nov: 5/16 today vs 6/15 this week).
Fails on the old code: today read won 2 / lost 0 from the day summary. Pure, fixed data; no Kite."""
from __future__ import annotations

from trades import view_parts

DAY = "2026-11-16"


def _closed(i: int, net: float) -> dict:
    return view_parts.closed_row({"id": f"t{i}", "position_key": f"NFO|SYM{i}|NRML", "net_since_entry": net,
                                  "exit_at": f"{DAY}T10:{i:02d}:00+05:30"})


def test_today_and_week_count_won_and_lost_by_the_same_net_rule():
    # day summary (gross, before charges): both legs gross positive -> 2 wins, 0 losses
    positions = {"day": {"date": DAY, "trades": 2, "wins": 2, "losses": 0,
                         "day_net": {"value": 30.0, "tracked": []}}, "items": []}
    closed = [_closed(1, 50.0), _closed(2, -20.0)]   # leg 2: gross +15, charges 35 -> net -20, a loss
    out = view_parts.totals(positions, closed)
    today, week = out["today"], out["week"]
    assert (today["trades"], today["won"], today["lost"]) == (2, 1, 1)     # old code: (2, 2, 0)
    assert (week["trades"], week["won"], week["lost"]) == (today["trades"], today["won"], today["lost"])
    assert [r["word"] for r in closed] == ["won", "lost"]                  # the 30-day list: the same rule per row


def test_a_day_with_no_closed_trades_reads_zero_not_the_gross_summary():
    positions = {"day": {"date": DAY, "trades": 1, "wins": 1, "losses": 0,
                         "day_net": {"value": 0.0, "tracked": []}}, "items": []}
    today = view_parts.totals(positions, [])["today"]
    assert (today["trades"], today["won"], today["lost"]) == (0, 0, 0)
