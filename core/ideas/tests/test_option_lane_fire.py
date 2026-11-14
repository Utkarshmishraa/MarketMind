"""T-3266: the options alert lane, stages 1-2 (watch, fire). Fixed instants, mocked bars; the session times come from
the one session owner (config/session_schedule.yaml). Every price is SIMULATED. Each test fails on the code before
T-3266 (there was no lane: the staged lane skipped every special session and fired on 1-minute bars)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from ideas.clock import IST
from ideas.ideas.option_lane import fire, watch
from shared.contracts.bar import Bar

CFG = {"pick_candle_minutes": 5, "min_minutes_left": 15}
MUHURAT, FRIDAY = date(2026, 11, 8), date(2026, 11, 6)


def _bars(start: datetime, closes: list[float]) -> list[Bar]:
    return [Bar(start + timedelta(minutes=i), c, c + 0.5, c - 0.5, c, 100) for i, c in enumerate(closes)]


def _row(level=100.0, side="CE") -> watch.Row:
    return watch.Row("RELIANCE", 1, side, "INTRADAY_BREAKOUT" if side == "CE" else "INTRADAY_BREAKDOWN", level,
                     "Not tested yet", watch.WATCHLIST)


def test_special_session_candles_anchor_on_its_own_open():
    opened = shared.session.session_open_at(MUHURAT)
    assert opened.astimezone(IST).strftime("%H:%M") == "14:20"   # the Muhurat open, not 09:15
    win = fire.window(MUHURAT, CFG)
    assert win is not None and win.opened == opened and win.start == opened + timedelta(minutes=5)
    bars = _bars(opened, [99, 99, 99, 99, 101, 101, 101, 101, 101, 101])   # closes beyond 100 from 14:24
    trigger = fire.row_trigger(_row(), bars, opened + timedelta(minutes=10, seconds=2), win, 5, MUHURAT)
    assert trigger is not None
    assert trigger.bar_close_at.astimezone(IST).strftime("%H:%M") == "14:25"   # the 14:20-14:25 candle closed at 101


def test_no_fire_on_a_forming_candle():
    opened = shared.session.session_open_at(FRIDAY)
    win = fire.window(FRIDAY, CFG)
    bars = _bars(opened, [99, 99, 99, 99, 99, 99, 101, 101])   # the 09:20 candle forms 09:20-09:25; 2 minutes held
    at = opened + timedelta(minutes=8, seconds=2)
    assert fire.row_trigger(_row(), bars, at, win, 5, FRIDAY) is None
    later = _bars(opened, [99] * 6 + [101] * 4)   # its last minute (09:24) held: final at 09:25 + settle
    assert fire.row_trigger(_row(), later, opened + timedelta(minutes=10, seconds=2), win, 5, FRIDAY) is not None


def test_a_scanner_candle_missing_its_last_minute_waits_a_minute_then_counts():
    """A scanner row (not a liquid list / index underlying) keeps the old rule; T-3491 changed it for the others."""
    opened = shared.session.session_open_at(FRIDAY)
    win = fire.window(FRIDAY, CFG)
    bars = _bars(opened, [101, 101, 101, 101])   # 09:15-09:18 traded, 09:19 did not
    scanner = watch.Row("RELIANCE", 1, "CE", "INTRADAY_BREAKOUT", 100.0, "Not tested yet", watch.SCANNER)
    assert fire.row_trigger(scanner, bars, opened + timedelta(minutes=5, seconds=2), win, 5, FRIDAY) is None
    assert fire.row_trigger(scanner, bars, opened + timedelta(minutes=6, seconds=2), win, 5, FRIDAY) is not None


def test_t3491_a_list_or_index_candle_with_missing_minutes_never_fires_and_is_recorded(caplog):
    """T-3491: 1-minute bars 09:20-09:22 only (09:23 and 09:24 missing): at 09:26:05 the 09:20-09:25 candle is not a
    candle (the collector drops it), so no trigger, and 'candle incomplete' is recorded once."""
    opened = shared.session.session_open_at(FRIDAY)
    win = fire.window(FRIDAY, CFG)
    bars = _bars(opened, [99] * 5) + _bars(opened + timedelta(minutes=5), [101, 101, 101])
    at = opened + timedelta(minutes=11, seconds=5)   # 09:26:05
    fire._INCOMPLETE_SEEN.clear()
    with caplog.at_level("WARNING", logger=fire.__name__):
        for row in (_row(), watch.Row("NIFTY", 2, "CE", "STAGED_BREAKOUT", 100.0, "Not graded", watch.INDEX)):
            assert fire.row_trigger(row, bars, at, win, 5, FRIDAY) is None
            assert fire.row_trigger(row, bars, at + timedelta(minutes=1), win, 5, FRIDAY) is None
    noted = [r.getMessage() for r in caplog.records if "option_lane_candle_incomplete" in r.getMessage()]
    assert len(noted) == 2 and "minutes_held=3 of 5" in noted[0]
    whole = bars + _bars(opened + timedelta(minutes=8), [101, 101])   # the same candle with every minute
    assert fire.row_trigger(_row(), whole, at, win, 5, FRIDAY) is not None


def test_the_window_comes_from_the_schedule_and_a_late_first_crossing_never_fires():
    win = fire.window(FRIDAY, CFG)
    close = datetime.combine(FRIDAY, shared.session.load().close_time(FRIDAY, "FO"), IST)
    assert win.close == close and win.end == close - timedelta(minutes=15)
    start = win.end - timedelta(minutes=5)   # a candle closing after the window end
    bars = _bars(start, [99] * 5 + [101] * 5)
    assert fire.row_trigger(_row(), bars, start + timedelta(minutes=11), win, 5, FRIDAY) is None
    assert fire.window(date(2026, 11, 7), CFG) is None   # a Saturday: no session, nothing fires


def test_only_the_first_crossing_fires_and_its_id_is_stable():
    opened = shared.session.session_open_at(FRIDAY)
    win = fire.window(FRIDAY, CFG)
    bars = _bars(opened, [99] * 5 + [101] * 5 + [99] * 5 + [102] * 5)
    first = fire.row_trigger(_row(), bars, opened + timedelta(minutes=10, seconds=2), win, 5, FRIDAY)
    again = fire.row_trigger(_row(), bars, opened + timedelta(minutes=20, seconds=2), win, 5, FRIDAY)
    assert first.trigger_id == again.trigger_id and first.bar_close_at == again.bar_close_at
    down = fire.row_trigger(_row(100.0, "PE"), _bars(opened, [101] * 5 + [99] * 5), opened + timedelta(minutes=10, seconds=2),
                            win, 5, FRIDAY)
    assert down is not None and down.side == "PE" and down.spot == 99


def test_watch_rows_from_the_list_and_the_index_roots():
    body = {"target_session": "2026-11-06", "picks": [
        {"symbol": "RELIANCE", "daily_key": "RELIANCE", "types": [
            {"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1500.0,
             "evidence": {"label": "Not tested yet"}}]},
        {"symbol": "NIFTY 50", "daily_key": "NIFTY_50", "segment": "INDEX", "types": [
            {"family": "STAGED_BREAKDOWN", "side": "BUY", "kind": "OPTION", "level": 25000.0}]}]}
    rows = watch.build(body, "2026-11-06", {"RELIANCE": 7}, {"NIFTY": 256265, "BANKNIFTY": 260105},
                       {"NIFTY": (25200.0, 25000.0), "BANKNIFTY": (56000.0, 55500.0)}, ("NIFTY", "BANKNIFTY"))
    got = {(r.root, r.side, r.level, r.source) for r in rows}
    assert ("RELIANCE", "CE", 1500.0, "watchlist") in got
    assert ("NIFTY", "PE", 25000.0, "watchlist") in got and ("NIFTY", "CE", 25200.0, "index") in got
    assert ("BANKNIFTY", "CE", 56000.0, "index") in got and ("BANKNIFTY", "PE", 55500.0, "index") in got
    assert len(rows) == 5
    assert watch.build(body, "2026-11-09", {"RELIANCE": 7}, {}, {}, ()) == []   # another session's list: nothing


def test_a_my_strategy_signal_fires_only_inside_its_own_window():
    opened = shared.session.session_open_at(FRIDAY)
    signal = {"signal_id": "s1", "session": "2026-11-06", "family": "MY_X", "symbol": "NIFTY", "side": "CE",
              "trigger_bar": {"tf": "15m", "ts_open": opened.isoformat()}, "trigger_close": 25100.0,
              "invalidation": 25000.0, "target_level": 25300.0}
    inside = fire.strategy_triggers([signal], {"MY_X": "Small edge"}, {"MY_X": (opened, opened + timedelta(hours=5))})
    assert len(inside) == 1 and inside[0].bar_close_at == opened + timedelta(minutes=15) and inside[0].grade == "Small edge"
    assert fire.strategy_triggers([signal], {}, {"MY_X": (opened + timedelta(hours=1), opened + timedelta(hours=5))}) == []
    assert fire.strategy_triggers([signal], {}, {"MY_X": None}) == []


def test_t3494_a_naive_signal_time_is_skipped_and_logged_never_aborting_the_close(caplog):
    """T-3494: one signal with a naive ts_open raised TypeError at the window comparison, outside the try, and every
    lane alert of that close was lost; now that signal alone is skipped (logged) and the others still fire."""
    opened = shared.session.session_open_at(FRIDAY)
    good = {"signal_id": "s1", "session": "2026-11-06", "family": "MY_X", "symbol": "NIFTY", "side": "CE",
            "trigger_bar": {"tf": "15m", "ts_open": opened.isoformat()}, "trigger_close": 25100.0,
            "invalidation": 25000.0}
    naive = {**good, "signal_id": "s2", "trigger_bar": {"tf": "15m", "ts_open": opened.replace(tzinfo=None).isoformat()}}
    with caplog.at_level("WARNING", logger=fire.__name__):
        got = fire.strategy_triggers([naive, good], {}, {"MY_X": (opened, opened + timedelta(hours=5))})
    assert [t.signal["signal_id"] for t in got] == ["s1"]
    assert any("option_lane_signal_naive_time" in r.getMessage() for r in caplog.records)
