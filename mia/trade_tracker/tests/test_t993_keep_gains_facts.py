"""T-993 slice 1 (owner 17 Oct, T-981 on his own trades: gains peak around 10:40 and are given back; quick re-entries
lose): server facts for the 'kept today' line, the 'just exited' card and the per-day gave-back record. Facts about
his own trades only, never advice or a block (D-006). Before, the day summary had the peak and the give-back but not
the trades opened since the peak, no re-entry record and no per-day history. SIMULATED legs, no Kite."""
from __future__ import annotations

from trade_tracker.personal_trades import (REENTRY_WINDOW_MINUTES, gave_back_days, peak_give_back, reentry_record)


def leg(opened: str, closed: str | None, realised: float | None, costs: float | None = 20.0, day="2026-10-06",
        **extra) -> dict:
    iso = lambda hm: f"{day}T{hm}:00+05:30"   # noqa: E731
    return {"status": "CLOSED" if closed else "OPEN", "opened_at": iso(opened),
            "closed_at": iso(closed) if closed else None, "realised": realised, "costs": costs if closed else None,
            **extra}


def test_entries_since_the_day_peak_are_counted():
    legs = [leg("09:30", "10:00", 520.0), leg("10:20", "10:40", 1020.0),       # peak 1500 net at 10:40
            leg("10:45", "11:00", -820.0), leg("11:10", None, None),           # two opened after the peak
            leg("10:41", None, None, carried=True)]                            # carried in: not an entry of today
    fact = peak_give_back(legs)
    assert (fact["peak_realised_net"], fact["given_back_from_peak"], fact["entries_since_peak"]) == (1500.0, 840.0, 2)


def test_entries_since_peak_is_none_without_a_peak():
    assert peak_give_back([leg("09:30", "10:00", -100.0)])["entries_since_peak"] is None


def test_reentry_record_counts_closed_legs_opened_within_the_window_of_an_exit():
    assert REENTRY_WINDOW_MINUTES == 5
    days = {"2026-10-06": [leg("09:30", "10:00", 100.0),
                           leg("10:03", "10:20", -200.0),        # 3 min after an exit: a re-entry, lost
                           leg("10:24", "10:50", 300.0),         # 4 min after 10:20: a re-entry, won
                           leg("11:30", "11:40", 50.0)],         # 40 min later: not a re-entry
            "2026-10-07": [leg("09:30", "09:40", 10.0, day="2026-10-07"),
                           leg("09:42", "09:50", None, day="2026-10-07"),   # unknown P&L: left out, counted
                           leg("09:51", None, None, day="2026-10-07")]}     # still open: not counted
    rec = reentry_record(days)
    assert (rec["reentries"], rec["won"], rec["unknown"], rec["days"]) == (2, 1, 1, ["2026-10-06"])
    assert rec["text"] == "re-entries within 5 min of an exit: 1 of 2 won (1 with unknown P&L left out)"
    assert reentry_record({"2026-10-06": [leg("09:30", "10:00", 100.0)]}) is None   # nothing to say: omitted


def test_gave_back_days_newest_first_with_reasons():
    days = {"2026-10-06": [leg("09:30", "10:00", 520.0), leg("10:20", "10:40", -220.0)],
            "2026-10-07": [leg("09:30", "10:00", None, day="2026-10-07")]}
    rows = gave_back_days(days)
    assert [r["day"] for r in rows] == ["2026-10-07", "2026-10-06"]
    assert rows[0]["given_back"] is None and "no fills" in rows[0]["reason"]
    assert (rows[1]["peak"], rows[1]["end"], rows[1]["given_back"]) == (500.0, 260.0, 240.0)
    assert len(gave_back_days({f"2026-09-{d:02d}": [] for d in range(1, 30)}, limit=3)) == 3
