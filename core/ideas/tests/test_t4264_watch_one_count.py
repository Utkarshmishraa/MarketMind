"""T-4264 (live review 20 Nov 2026, 04:05 IST): Home said "15 picks" for Fri 20 Nov; Ideas said "Watch 25" (9 index levels + 16
watch-list names) while its group head said "22 wait for Fri 20 Nov open". Root cause: the Watch band held two kinds of row
that watch nothing: the recorded indices the options lane does not watch ("Not watched", 2 of the 9 levels) and the one
"List changes" note on the after-close list (a 16th "name"). The top line's Watch figure counts the band row for row
(T-3825), so they were counted as Watch. They are Info rows now; Watch = the watched index levels + the list's names.
SIMULATED data, fixed instants. Fails on the old code: the Watch band held 7 levels + 2 not-watched + 3 names + 1 note."""
from __future__ import annotations

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import monitor_result

PICKS = {sym: {"call": "Bullish", "since": "since Thu close", "pct": 0.5, "price": 100.0, "word": "with the call", "note": "",
               "triggers": [{"level": 101.0, "state": "not reached"}]} for sym in ("AAA", "BBB", "CCC")}
LIVE = {"state": "WAITING", "session_today": False, "target_session": "2026-11-20", "picks": PICKS,
        "changes": {"added": ["CCC"], "dropped": ["ZZZ"], "provisional_at": "15:10", "text": "One name added, one dropped."}}
LEVELS = {root: (25000.0 + i, 24000.0 + i) for i, root in enumerate(("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"))}


def test_watch_counts_the_names_and_the_watched_levels_only_and_the_top_line_says_the_same_number():
    body = desk_view.build(monitor_result(), {"version": "m1"}, None, {"levels": LEVELS, "live": LIVE})
    watch = [r for r in body["rows"] if r["band"] == "watch"]
    assert [r["kind"] for r in watch].count("pick") == 3, "the names on the list: the figure Home gives"
    assert [r["kind"] for r in watch].count("level") == 7, "only the indices the lane watches"
    assert {r["status"] for r in watch if r["kind"] == "level"} == {"Waits for Fri 20 Nov open"}
    kpi = {k["key"]: k["value"] for k in body["kpis"]}
    assert kpi["watch"] == str(len(watch))
    info = {r["key"]: r for r in body["rows"] if r["band"] == "info"}
    assert "next:changes" in info, "the list's change note is still shown, as Info"
    assert any(r["status"] == desk_view.NOT_WATCHED for r in info.values()), "a not-watched index is still listed, as Info"
