"""T-1811: the server has ONE "bars are final now" answer, market_schedule.settled_since on the server's calendar.

Root cause: market_state_service.settled_at re-implemented settled_since (bars_final_at + its own "has it passed" check),
a second copy of the rule that could drift. Now it is a pass-through and every caller uses it. Fixed instants over the
real session schedule + 2026 calendar (Fri 23 Oct 2026 = OPEN; Sat 24 Oct = WEEKEND)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.services import market_state_service as ms

SCHED = ms._schedule_module()
IST = SCHED.IST
SRC = Path(__file__).resolve().parents[1] / "src"


def test_the_server_answer_is_market_schedules_answer_around_the_close():
    start = datetime(2026, 10, 23, 15, 0, tzinfo=IST)
    for minutes in range(0, 24 * 60, 7):          # every 7 min from 15:00 Fri to 15:00 Sat, both bar kinds
        now = start + timedelta(minutes=minutes)
        for day_bars in (False, True):
            want = SCHED.settled_since(now, SCHED.load(), day_bars=day_bars)
            assert ms.settled_since(now, day_bars=day_bars) == want, (now, day_bars)
            assert ms.settled_since(now.astimezone(timezone.utc), day_bars=day_bars) == want, (now, day_bars)
    assert ms.settled_since(datetime(2026, 10, 23, 11, 0, tzinfo=IST)) is None          # in session: prices can move
    assert ms.settled_since(datetime(2026, 10, 24, 11, 0, tzinfo=IST)) is not None      # Saturday: final


def test_no_second_copy_of_the_rule():
    assert not hasattr(ms, "settled_at")
    offenders = [p.name for p in SRC.rglob("*.py") if "settled_at(" in p.read_text(encoding="utf-8")]
    assert offenders == []
