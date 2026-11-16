"""T-3287 (owner 9 Nov 2026): the Desk shows only ideas still to take: a Watch band with the NIFTY / BANKNIFTY levels and
today's picks before they fire (the watchlist-live answer the Dashboard watchlist reads), Act now for fired ideas, Info
for the quiet lifecycle rows. Open positions are on Trades except the one Act now line of a held position at its stop.
Still ONE prepared read. SIMULATED data, fixed instants. Fails on the old code: no Watch band, no watch part, the router
took no watch inputs."""
from __future__ import annotations

import asyncio
import json

from ideas import desk_view, desk_view_router
from ideas.tests.test_t3266_desk_view import monitor_result

LIVE = {"state": "LIVE", "session_today": True, "as_of": "2026-11-09T04:30:00+00:00", "picks": {
    "TATAPOWER": {"call": "Bullish", "since": "since Fri close", "pct": 0.8, "price": 365.2, "word": "with the call", "note": "",
                  "triggers": [{"level": 368.0, "state": "not reached"}]},
    "INFY": {"call": "Bearish", "since": "since Fri close", "pct": -1.1, "price": 1172.0, "word": "with the call", "note": "",
             "triggers": [{"level": 1175.0, "state": "crossed, 10:05"}]}}}
WATCH = {"levels": {"NIFTY": (25120.5, 24890.0), "BANKNIFTY": (58990.0, 58500.25)}, "live": LIVE}


def test_the_watch_band_has_the_index_levels_then_todays_picks_before_they_fire():
    body = desk_view.build(monitor_result(), {"version": "m1"}, None, WATCH)
    watch = [r for r in body["rows"] if r["band"] == "watch"]
    keys = [r["key"] for r in watch]
    assert keys[:2] == ["level:NIFTY", "level:BANKNIFTY"] or keys.index("level:NIFTY") < keys.index("pick:TATAPOWER")
    rows = {r["key"]: r for r in body["rows"]}
    assert rows["level:NIFTY"]["numbers"] == [{"name": "CE above", "value": "25,120.50"}, {"name": "PE below", "value": "24,890.00"}]
    tata = rows["pick:TATAPOWER"]
    assert tata["band"] == "watch" and tata["status"] == "Watch"
    assert {n["name"]: n["value"] for n in tata["numbers"]} == {"Level": "368.00", "Now": "365.20", "Move": "+0.8% since Fri close"}
    assert rows["pick:INFY"]["band"] == "info" and rows["pick:INFY"]["status"] == "Crossed", "a fired pick leaves Watch"
    assert body["parts"]["watch"] == {"state": "ok"}


def test_a_list_for_another_session_shows_only_the_levels_and_an_unread_list_says_why():
    other = desk_view.build(monitor_result(), None, None, {**WATCH, "live": {**LIVE, "session_today": False}})
    assert not [r for r in other["rows"] if r["key"].startswith("pick:")]
    levels = [r["key"] for r in other["rows"] if r["key"].startswith("level:")]
    assert levels[:2] == ["level:NIFTY", "level:BANKNIFTY"]   # T-3660: then every other recorded index, "Not recorded"
    assert all(r["status"] == "Not recorded" for r in other["rows"] if r["key"] in levels[2:])
    failed = desk_view.build(monitor_result(), None, None, {"error": "the watch list could not be read (OSError)"})
    assert failed["parts"]["watch"] == {"state": "error", "reason": "the watch list could not be read (OSError)"}


def test_t3494_an_index_with_no_stored_day_bar_says_levels_missing(tmp_path):
    """T-3494: an index root with no stored previous-session bar was dropped silently (no lane row, no Desk row); now
    watch_inputs names it and the Desk shows 'Levels missing'. Fixed day, SIMULATED bars."""
    from datetime import date, datetime
    import shared.session
    from ideas.clock import IST
    from ideas.ideas.option_lane import live
    from shared.contracts.bar import Bar
    from ideas.ideas.store import IdeaStore
    from shared.contracts.kite_names import INDEX_DAILY_KEYS
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    day = date(2026, 11, 13)
    prev = shared.session.previous_session(day)
    store.upsert_daily_bars(INDEX_DAILY_KEYS["NIFTY"], [Bar(datetime.combine(prev, datetime.min.time(), IST),
                                                            25000.0, 25120.5, 24890.0, 25050.0, 0)])
    levels = live.previous_levels(store, day, ("NIFTY", "BANKNIFTY"))
    assert levels == {"NIFTY": (25120.5, 24890.0)}
    assert live.missing_levels(levels, ("NIFTY", "BANKNIFTY")) == ["BANKNIFTY"]
    body = desk_view.build(monitor_result(), None, None, {"levels": levels, "levels_missing": ["BANKNIFTY"], "live": LIVE})
    rows = {r["key"]: r for r in body["rows"]}
    assert rows["level:BANKNIFTY"]["status"] == "Levels missing" and rows["level:BANKNIFTY"]["band"] == "watch"
    assert rows["level:NIFTY"]["status"] == "Watch"


def test_open_positions_leave_the_desk_even_the_one_at_its_stop():
    # owner 12 Nov 2026: the Desk shows ideas, not open trades; P1 is through its stop and its home is Trades
    body = desk_view.build(monitor_result(), None, None, WATCH)
    assert not [r for r in body["rows"] if r["kind"] == "position" or r["key"].startswith("position:")]
    assert not [r for r in body["rows"] if r.get("source") == "PERSONAL" and r["kind"] == "alert"]


def test_the_desk_is_still_one_read_and_its_watch_inputs_change_the_view():
    seen = []

    async def latest(_key, wait=True):
        return monitor_result(), {"version": "m1"}

    async def watch():
        seen.append(1)
        return WATCH if len(seen) == 1 else {**WATCH, "levels": {"NIFTY": (25200.0, 24890.0)}}

    async def run():
        view = desk_view_router.DeskView(latest, None, None, watch)
        first = json.loads((await view.serve())["body"])
        again = json.loads((await view.serve())["body"])
        return first, again
    first, again = asyncio.run(run())
    assert any(r["key"] == "pick:TATAPOWER" for r in first["rows"])
    levels = {r["key"]: r["numbers"][0]["value"] for r in again["rows"] if r["key"].startswith("level:") and r["numbers"]}
    assert levels == {"level:NIFTY": "25,200.00"}, "new watch inputs make a new view"
    assert first["version"] != again["version"]


def test_a_failing_watch_read_never_fails_the_desk():
    async def latest(_key, wait=True):
        return monitor_result(), {"version": "m1"}

    async def watch():
        raise OSError("ledger locked")

    body = json.loads(asyncio.run(desk_view_router.DeskView(latest, None, None, watch).serve())["body"])
    assert body["parts"]["watch"]["state"] == "error" and any(r["band"] == "act" for r in body["rows"])
