"""Owner 11 Nov 2026 ("get a new list by 3:15, so he can buy a few in the market's end hours"): a PROVISIONAL next-session
watchlist built in session, about 15:10, with the same ranking on the day's bars to the last closed 5-minute candle; shown
in Ideas' Watch band and the Dashboard as "Provisional · for tomorrow · built 15:10"; replaced by the after-close list,
which then says what was added and dropped. Old code: no provisional list, no loop slot, no changes (imports fail).

Fixed SIMULATED bars, fixed clocks, the real session schedule (Thu 12 Nov 2026 -> Fri 13 Nov 2026). No Kite, no network."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

import shared.session
from ideas import desk_view, tomorrow_watchlist as tw, tomorrow_watchlist_provisional as prov, tomorrow_watchlist_read as twr
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import PaperLedger, ledger_path

IST = shared.session.IST
PREV, SESSION, TARGET = date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13)
AT_1510 = datetime(2026, 11, 12, 15, 10, 20, tzinfo=IST)
CFG = tw.Settings(top_n=2)
PCFG = prov.ProvisionalSettings(bar_minutes=5, min_read_share=0.5,
                                hold_rule=prov.HoldRule(monthly_sessions=(2, 3), weekly_max_sessions=2, weekly_roots=("NIFTY",)))
PARAMS = load_params()


def _days(n: int, last: date) -> list[date]:
    out, day = [], last
    while len(out) < n:
        if shared.session.is_holiday(day) is False and day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def _daily(close: float, n: int = 30, spread: float = 1.0) -> list[Bar]:
    return [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), close - 0.2, close + spread, close - spread, close, 1_000_000.0)
            for d in _days(n, PREV)]


def _today(o, h, l, c, v) -> Bar:
    return Bar(datetime(2026, 11, 12, tzinfo=IST), o, h, l, c, v)


# MOVER: 3 % up to 15:10 on 3x volume at its high; QUIET: nothing to say; NIFTY flat
PARTIAL = {"MOVER": _today(103.0, 104.0, 102.5, 104.0, 3_000_000.0), "QUIET": _today(100.0, 101.0, 99.0, 100.0, 1_000_000.0),
           "SQUEEZE": _today(100.0, 100.2, 99.9, 100.2, 1_000_000.0), "NIFTY_50": _today(24000.0, 24050.0, 23950.0, 24000.0, 0.0)}


def _stores(tmp_path):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    for key in ("MOVER", "QUIET", "SQUEEZE"):
        store.upsert_daily_bars(key, _daily(100.0))
    store.upsert_daily_bars("NIFTY_50", _daily(24000.0, spread=50.0))
    return store, PaperLedger(ledger_path(tmp_path / "orchestrator.sqlite3"))


def _run(store, ledger, now=AT_1510, partial=PARTIAL):
    seen = {}

    def read(keys, session, cut):
        seen.update(keys=keys, session=session, cut=cut)
        missing = [k for k in keys if k not in partial]
        return prov.DayRead({k: partial[k] for k in keys if k in partial}, missing,
                            {"no_answer": missing} if missing else {}, {})
    state, body = prov.run(store, ledger, now, cfg=CFG, pcfg=PCFG, params=PARAMS, fno=None, events=({}, None),
                           evidence_inputs=(None, None, None), read=read)
    return state, body, seen


def test_the_cut_is_the_last_closed_5_minute_candle_of_the_session_from_the_session_owner():
    assert prov.cut_at(AT_1510, 5) == datetime(2026, 11, 12, 15, 10, tzinfo=IST)
    assert prov.cut_at(datetime(2026, 11, 12, 15, 14, 59, tzinfo=IST), 5) == datetime(2026, 11, 12, 15, 10, tzinfo=IST)
    assert prov.cut_at(datetime(2026, 11, 12, 9, 17, tzinfo=IST), 5) is None, "no candle has closed yet"
    assert prov.cut_at(datetime(2026, 11, 12, 15, 15, tzinfo=IST), 5) is None, \
        "from the F&O stocks' continuous close (the closing auction) it is the after-close list's time"
    assert prov.cut_at(datetime(2026, 11, 14, 15, 10, tzinfo=IST), 5) is None, "a Saturday has no session"
    # the build time comes from the loop's anchor (5 minutes before CM_CAS's continuous close), never a clock literal
    assert prov.build_time(SESSION, "CM_CAS.close-5m") == datetime(2026, 11, 12, 15, 10, tzinfo=IST)


def test_the_day_so_far_counts_only_the_closed_bars_of_the_session():
    opens = datetime(2026, 11, 12, 9, 15, tzinfo=IST)
    rows = [(opens - timedelta(days=1), 1, 99, 1, 1, 5)]   # yesterday's bar is never today's
    rows += [(opens + timedelta(minutes=i), 100 + i * 0.01, 100.5 + i * 0.01, 99.5, 100 + i * 0.01, 10) for i in range(360)]
    bar = prov.day_so_far(rows, SESSION, datetime(2026, 11, 12, 15, 10, tzinfo=IST), 1)
    assert bar.session == SESSION and bar.open == 100 and bar.low == 99.5
    assert bar.close == pytest.approx(100 + 354 * 0.01), "the 15:09 bar is the last one closed by 15:10"
    assert bar.volume == 355 * 10
    five = [(opens + timedelta(minutes=5 * i), 1, 2, 0.5, 1.5, 1) for i in range(72)]
    assert prov.day_so_far(five, SESSION, datetime(2026, 11, 12, 15, 10, tzinfo=IST), 5).volume == 71, "15:05 closes at 15:10"
    assert prov.day_so_far(rows[:1], SESSION, AT_1510, 1) is None


def test_the_same_ranking_on_the_day_so_far_is_stored_for_the_next_session_and_kept(tmp_path):
    store, ledger = _stores(tmp_path)
    state, body, seen = _run(store, ledger)
    assert state == "BUILT" and seen["cut"] == datetime(2026, 11, 12, 15, 10, tzinfo=IST) and seen["session"] == SESSION
    assert body["provisional"] is True and body["target_session"] == TARGET.isoformat() and body["built_from"] == SESSION.isoformat()
    assert body["data_to"] == "2026-11-12T15:10+05:30"
    same = tw.rank({k: [b for b in store.daily_bars(k)] + [PARTIAL[k]] for k in PARTIAL}, SESSION,
                   events_by_name={}, params=PARAMS, cfg=CFG)
    assert [p["symbol"] for p in body["picks"]] == [p["symbol"] for p in same["picks"]] == ["MOVER", "SQUEEZE"]
    assert body["picks"][0]["hold"] == "Your hold rule: monthly option 2-3 days."
    assert "gap" in body["overnight"] and "either way" in body["overnight"]
    assert twr.read_provisional(ledger)["body"]["target_session"] == TARGET.isoformat()
    assert twr.read(ledger) is None, "the after-close list's table is untouched (its night build still runs)"
    again, kept, _ = _run(store, ledger, partial={})
    assert again == "KEPT" and kept["picks"] == body["picks"]


def test_too_few_names_read_is_no_list_and_outside_the_session_is_nothing(tmp_path):
    store, ledger = _stores(tmp_path)
    state, why, _ = _run(store, ledger, partial={"MOVER": PARTIAL["MOVER"]})
    assert state == "UNREAD" and why["read"]["read"] == 1 and twr.read_provisional(ledger) is None
    assert _run(store, ledger, now=datetime(2026, 11, 12, 16, 0, tzinfo=IST))[0] == "OUTSIDE"


def test_the_reader_takes_the_collectors_stored_bars_only_when_whole_from_the_open_to_the_cut():
    import asyncio
    from ideas.candles import Candle
    opens = datetime(2026, 11, 12, 9, 15, tzinfo=IST)
    cut = datetime(2026, 11, 12, 15, 10, tzinfo=IST)
    candles = [Candle(opens + timedelta(minutes=i), opens + timedelta(minutes=i + 1), 10, 11, 9, 10 + i / 100, 5, True, "1m")
               for i in range(357)]

    class Engine:   # the collector's GET /bars answer as bar_source parses it: (candles, covers_from, complete_through)
        async def minute_bars(self, client, token, since):
            assert since == opens
            return {1: (candles, opens, cut + timedelta(minutes=2)), 2: (candles, opens + timedelta(minutes=30), cut),
                    3: (candles, opens, cut - timedelta(minutes=1))}.get(token)
    day = asyncio.run(prov.read_day(Engine(), None, ["WHOLE", "GAP", "BEHIND", "OFF", "NOTOKEN"],
                                    {"WHOLE": 1, "GAP": 2, "BEHIND": 3, "OFF": 4}, SESSION, cut))
    got, missing = day.got, day.missing
    # T-4041: GAP's bars start at the open and reach the cut; only its proof starts later: read, said as unproven
    assert list(got) == ["WHOLE", "GAP"] and missing == ["BEHIND", "OFF", "NOTOKEN"]
    assert day.unproven == {"GAP": opens + timedelta(minutes=30)}
    assert day.why == {"behind": ["BEHIND"], "no_answer": ["OFF"], "no_token": ["NOTOKEN"]}
    assert got["WHOLE"].close == pytest.approx(10 + 354 / 100) and got["WHOLE"].volume == 355 * 5


def test_hold_rule_words_for_nifty_weekly_and_a_stock():
    rule = PCFG.hold_rule
    assert prov.hold_words({"daily_key": "NIFTY_50"}, rule) == "Your hold rule: NIFTY weekly at most 2 days, monthly option 2-3 days."
    assert prov.hold_words({"daily_key": "INFY"}, rule) == "Your hold rule: monthly option 2-3 days."
    loaded = prov.load_provisional()
    assert loaded.bar_minutes == 5 and loaded.hold_rule.monthly_sessions == (2, 3) and loaded.hold_rule.weekly_roots == ("NIFTY",)


def _final(symbols):
    return {"target_session": TARGET.isoformat(), "built_from": SESSION.isoformat(), "built_at": "2026-11-12T16:05:00+05:30",
            "picks": [{"symbol": s, "daily_key": s, "reasons": ["r"], "change_pct": 1.0,
                       "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 10.0,
                                  "words": "option buy (CE) on a break above 10.00"}]} for s in symbols]}


def test_the_screens_show_the_provisional_list_then_the_final_one_with_what_changed(tmp_path):
    store, ledger = _stores(tmp_path)
    body = _run(store, ledger)[1]
    today = {"body": {**_final(["OLD"]), "target_session": SESSION.isoformat(), "built_from": PREV.isoformat()}, "fired": None}
    at = datetime(2026, 11, 12, 15, 11, tzinfo=IST)
    shown = twr.view(today, None, None, at, recent=[], bars={}, provisional={"body": body})
    assert shown["provisional"] is True and shown["desk_visible"] is True and shown["state"] == "UPCOMING"
    assert shown["title"] == "Provisional · for tomorrow · built 15:10"
    assert shown["heading"] == "Provisional · for tomorrow · built 15:10: 2 picks"
    mover = shown["picks"][0]
    assert mover["plain"]["day_move"] == "Up 4.0 % today so far" and mover["plain"]["hold"].startswith("Your hold rule")
    assert mover["live"]["grade"] and [t["side"] for t in mover["live"]["triggers"]] == ["CE"]
    assert shown["overnight"] == prov.OVERNIGHT_NOTE and shown["changes"] is None
    final = {"body": _final(["MOVER", "NEW"]), "fired": None}
    after = twr.view(final, None, None, datetime(2026, 11, 12, 16, 10, tzinfo=IST), recent=[], bars={}, provisional={"body": body})
    assert after["provisional"] is False and after["title"] == "Tomorrow's watchlist"
    assert after["changes"] == {"added": ["NEW"], "dropped": ["SQUEEZE"], "kept": 1, "provisional_at": "15:10",
                                "text": "Since the 15:10 list: added NEW. dropped SQUEEZE."}


def test_the_desk_watch_band_lists_the_provisional_picks_and_then_the_changes(tmp_path):
    store, ledger = _stores(tmp_path)
    body = _run(store, ledger)[1]
    today = {"body": {**_final(["OLD"]), "target_session": SESSION.isoformat(), "built_from": PREV.isoformat()}, "fired": None}
    live = twr.live_view({"row": today, "bars": {}, "provisional": {"body": body}}, None, {}, datetime(2026, 11, 12, 15, 11, tzinfo=IST))
    assert live["session_today"] is True and live["next"]["title"] == "Provisional · for tomorrow · built 15:10"
    rows = desk_view._watch({"levels": {}, "live": live})
    # T-3660 (owner 16 Nov 2026): every recorded index has its row first, in kite_names order, "not recorded" with no levels
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    levels = [r for r in rows if r.get("kind") == "level"]
    assert [r["key"] for r in levels] == [f"level:{root}" for root in INDEX_SPOT_NAMES] == [r["key"] for r in rows[:len(levels)]]
    assert all(r["status"] == desk_view.NOT_WATCHED and r["numbers"] == [] for r in levels)
    rows = rows[len(levels):]
    assert [r["key"] for r in rows] == ["pick:OLD", "next:MOVER", "next:SQUEEZE"], "today's pick keeps its row"
    mover = rows[1]
    assert mover["status"] == "Provisional · for tomorrow · built 15:10" and mover["band"] == "watch"
    numbers = {n["name"]: n["value"] for n in mover["numbers"]}
    assert numbers["CE above"] == "104.00" and numbers["Day"] == "Up 4.0 % today so far" and numbers["Grade"]
    assert "hold rule" in mover["why"] and "gap" in mover["why"]
    final = {"body": _final(["MOVER", "NEW"]), "fired": None}
    evening = twr.live_view({"row": final, "bars": {}, "provisional": {"body": body}}, None, {},
                            datetime(2026, 11, 12, 16, 10, tzinfo=IST))
    assert "next" not in evening and evening["changes"]["added"] == ["NEW"]
    rows = desk_view._watch({"levels": {}, "live": evening})
    change = next(r for r in rows if r["key"] == "next:changes")
    assert {n["name"]: n["value"] for n in change["numbers"]} == {"Added": "NEW", "Dropped": "SQUEEZE"}
    assert change["status"] == "Since 15:10"


def test_the_jobs_loop_starts_it_at_the_close_minus_20_minutes_until_ready_by(monkeypatch):
    from jobs import loop
    from jobs.jobs import ConfigError, _provisional_schedule
    assert loop.SCHEDULE.provisional_on(SESSION) == (time(15, 10), time(15, 15))
    state = loop.LoopState()
    assert not loop.provisional_due(datetime(2026, 11, 12, 15, 9, tzinfo=IST), state)
    assert loop.provisional_due(datetime(2026, 11, 12, 15, 10, 5, tzinfo=IST), state)
    assert not loop.provisional_due(datetime(2026, 11, 12, 15, 10, 35, tzinfo=IST), state), "retried a minute later"
    loop.provisional_finished(state, 1)
    assert loop.provisional_due(datetime(2026, 11, 12, 15, 11, 10, tzinfo=IST), state)
    loop.provisional_finished(state, 0)
    assert not loop.provisional_due(datetime(2026, 11, 12, 15, 12, 30, tzinfo=IST), state), "built: once a day"
    assert not loop.provisional_due(datetime(2026, 11, 12, 15, 16, tzinfo=IST), loop.LoopState()), "after ready-by"
    assert not loop.provisional_due(datetime(2026, 11, 14, 15, 10, 5, tzinfo=IST), loop.LoopState()), "no session"
    with pytest.raises(ConfigError):
        _provisional_schedule({"build_ist": "15:10", "ready_by_ist": "15:15", "retry_minutes": 1})
    with pytest.raises(ConfigError):
        _provisional_schedule({"build_ist": "CM_CAS.close", "ready_by_ist": "CM_CAS.close-5m", "retry_minutes": 1})
