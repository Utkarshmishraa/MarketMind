"""T-4026 (owner 17 Nov 2026 14:10: Home "Next session's list (built in session) / No list yet today. Built shortly before
the close for the next session." all session). Old behaviour: the read served no build time, so the card could only say a
vague sentence. Now the watchlist read serves when today's in-session list is built, from the jobs loop's own trigger
(config/batches.yaml loop.provisional_watchlist.build_ist) resolved for the day by shared.session. Fixed clock."""
from __future__ import annotations

from datetime import datetime

from ideas import tomorrow_watchlist_read as twr
from ideas.session import IST
import shared.session


def test_a_trading_day_names_the_build_time_from_the_jobs_trigger():
    now = datetime(2026, 11, 17, 14, 10, tzinfo=IST)
    spec = twr._build_spec(twr.BATCHES_FILE)
    expected = shared.session.resolve_time(spec, now.date()).strftime("%H:%M")
    got = twr.provisional_build(now)
    assert got == {"at": expected, "state": "DUE", "text": f"Built at {expected} today"}
    assert expected == "15:10"   # CM_CAS close 15:15 minus 5 minutes on a regular day (the config's anchor)


def test_after_the_build_time_without_a_list_it_says_it_is_late():
    got = twr.provisional_build(datetime(2026, 11, 17, 15, 20, tzinfo=IST))
    assert got["state"] == "LATE" and got["text"] == "Due at 15:10 today, not built yet"


def test_a_weekend_is_not_built_today_and_an_unknown_trigger_claims_no_time(tmp_path):
    assert twr.provisional_build(datetime(2026, 11, 21, 11, 0, tzinfo=IST))["state"] == "NOT_TODAY"
    empty = tmp_path / "batches.yaml"
    empty.write_text("loop: {}\n", encoding="utf-8")
    got = twr.provisional_build(datetime(2026, 11, 17, 14, 10, tzinfo=IST), empty)
    assert got == {"at": None, "state": "UNKNOWN", "text": "Built before the close"}


def test_the_watchlist_read_serves_it_while_no_in_session_list_exists():
    out = twr.view(None, None, None, datetime(2026, 11, 17, 14, 10, tzinfo=IST))
    assert out["provisional_build"]["text"] == "Built at 15:10 today"
