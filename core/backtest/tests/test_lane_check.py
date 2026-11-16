"""The options alert lane's replay check (owner 8 Nov 2026): EXPECTED triggers from the recorded tape against what the
lane decided and what reached the Desk, judged at the lane's first decision, with the pass rule. Fixture rows only
(SIMULATED shapes of lane.jsonl), a fixed clock. Before this change backtest.sandbox.lane_check / lane_expected did not
exist, so every test here failed."""
from __future__ import annotations

import json
from collections import namedtuple
from datetime import date, datetime, timedelta

from backtest.sandbox import lane_check as lc
from backtest.sandbox import lane_expected as lx
from ideas.clock import IST

DAY = date(2026, 11, 6)
Minute = namedtuple("Minute", "open_time close")


def ist(hm: str, day: date = DAY) -> datetime:
    h, m = (int(x) for x in hm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


WIN = lx.Window(ist("09:15"), ist("09:20"), ist("15:15"), ist("15:30"))


def minutes(start: str, closes: list[float], day: date = DAY) -> list[Minute]:
    return [Minute(ist(start, day) + timedelta(minutes=i), c) for i, c in enumerate(closes)]


# ----------------------------------------------------------------------------- expected from the tape

def test_first_crossing_is_the_first_candle_closed_beyond_the_level_not_a_minute_inside_it():
    # 09:15-09:19: a minute goes above 100 but the candle closes at 99 -> no trigger; 09:20-09:24 closes at 101
    bars = minutes("09:15", [99, 100.5, 99, 99, 99, 99, 99, 99, 99, 101])
    assert lx.first_crossing(bars, 100.0, "CE", WIN, 5) == (ist("09:25"), 101.0)
    assert lx.first_crossing(bars, 98.5, "PE", WIN, 5) is None


def test_candles_anchor_on_a_special_sessions_own_open():
    day = date(2026, 11, 8)
    opened = ist("14:20", day)
    win = lx.Window(opened, opened + timedelta(minutes=5), ist("15:10", day), ist("15:25", day))
    bars = minutes("14:20", [10, 10, 10, 10, 12], day)    # the 14:20 candle closes at 14:25 on 12
    assert lx.candles(bars, opened, 5) == [(ist("14:25", day), 12.0)]
    assert lx.first_crossing(bars, 11.0, "CE", win, 5) == (ist("14:25", day), 12.0)


def test_a_first_crossing_after_the_window_never_becomes_a_later_trigger():
    late = lx.Window(ist("09:15"), ist("09:20"), ist("09:20"), ist("15:30"))
    bars = minutes("09:15", [99] * 5 + [101] * 5)
    assert lx.first_crossing(bars, 100.0, "CE", late, 5) is None


def test_window_comes_from_the_session_owner():
    normal = lx.window(DAY, 5, 15)
    assert normal.opened == ist("09:15") and normal.first_close == ist("09:20")
    assert normal.last_close == normal.fo_close - timedelta(minutes=15)
    muhurat = lx.window(date(2026, 11, 8), 5, 15)
    assert muhurat is not None and muhurat.opened.astimezone(IST).hour >= 13   # the evening session, not 09:15


def test_list_rows_are_the_lists_option_levels_for_its_own_session_only():
    body = {"target_session": DAY.isoformat(), "picks": [
        {"symbol": "TITAN", "daily_key": "TITAN", "types": [
            {"kind": "EQUITY", "side": "BUY", "family": "X", "level": 1.0},
            {"kind": "OPTION", "family": "INTRADAY_BREAKOUT", "level": 3300.0}]},
        {"symbol": "PNB", "daily_key": "PNB", "types": [{"kind": "OPTION", "family": "INTRADAY_BREAKDOWN", "level": 99.5}]}]}
    rows = lx.list_rows(body, DAY)
    assert {(r["root"], r["side"], r["level"]) for r in rows} == {("TITAN", "CE", 3300.0), ("PNB", "PE", 99.5)}
    assert lx.list_rows({**body, "target_session": "2026-11-05"}, DAY) == []


# ----------------------------------------------------------------------------- one trigger, at the first decision

def row(state: str, at: str, *, failed=None, words="", tape="TAPE", quote=None, event_id=None) -> dict:
    return {"source": "watchlist", "symbol": "TITAN", "side": "CE", "family": "INTRADAY_BREAKOUT",
            "bar_close_at": ist("09:25").isoformat(), "fired_at": ist(at).replace(second=5).isoformat(),
            "delay_s": (ist(at).replace(second=5) - ist("09:25")).total_seconds(), "work_s": 0.2, "state": state,
            "check": {"passed": state == "ALERTED", "failed_check": failed, "words": words}, "tape": tape,
            "quote": quote or {}, "contract": "TITAN26NOV3300CE", "event_id": event_id}


EXPECTED = {"source": "watchlist", "root": "TITAN", "side": "CE", "family": "INTRADAY_BREAKOUT", "level": 3300.0,
            "bar_close_at": ist("09:25")}
FRESH = {"bid": 10.0, "ask": 10.1, "half_spread_pct": 0.5, "oi_lots": 400, "quote_age_s": 3}


def test_reached_needs_a_desk_row_and_a_fired_alert():
    first = [row("ALERTED", "09:25", words="Alert sent", quote=FRESH, event_id="e1")]
    got = lc.judge_trigger(EXPECTED, first, {"e1": "PENDING_APPROVAL"}, {"e1"}, 15)
    assert got["status"] == "REACHED" and got["delay_s"] == 5.0
    assert lc.judge_trigger(EXPECTED, first, {"e1": "PENDING_APPROVAL"}, set(), 15)["status"] == "NOT_ON_DESK"
    assert lc.judge_trigger(EXPECTED, first, {}, {"e1"}, 15)["status"] == "NOT_ON_DESK"


def test_no_tape_at_the_first_decision_is_its_own_category_and_the_later_alert_is_shown():
    rows = [row("RETRY", "09:25", failed="price", words="Price could not be read: no recorded quote", tape="NO_TAPE"),
            row("ALERTED", "09:40", words="Alert sent", quote=FRESH, event_id="e1")]
    got = lc.judge_trigger(EXPECTED, rows, {"e1": "PENDING_APPROVAL"}, {"e1"}, 15)
    assert got["status"] == "NO_TAPE" and got["delay_s"] == 5.0 and got["later"].startswith("ALERTED at 09:40:05")


def test_a_stale_tape_quote_is_no_tape_but_a_fresh_unreadable_one_is_refused_by_the_price_check():
    stale = [row("RETRY", "09:25", failed="price", words="quote 28 s old", quote={**FRESH, "quote_age_s": 28})]
    assert lc.judge_trigger(EXPECTED, stale, {}, set(), 15)["status"] == "NO_TAPE"
    feed = [row("RETRY", "09:25", failed="price", words="not a live feed", quote={**FRESH, "quote_age_s": 2})]
    got = lc.judge_trigger(EXPECTED, feed, {}, set(), 15)
    assert got["status"] == "REFUSED" and got["failed_check"] == "price"


def test_a_refusal_by_a_check_keeps_its_quote():
    rows = [row("REFUSED", "09:25", failed="spread", words="Not alerted: spread 1.58% (max 1.5%)",
                quote={**FRESH, "half_spread_pct": 1.58})]
    got = lc.judge_trigger(EXPECTED, rows, {}, set(), 15)
    assert got["status"] == "REFUSED" and got["failed_check"] == "spread" and got["quote"]["half_spread_pct"] == 1.58


def test_no_eligible_contract_is_counted_apart_never_a_silent_miss():
    rows = [row("NO_CONTRACT", "09:25", words="Not alerted: no listed contract")]
    got = lc.judge_trigger(EXPECTED, rows, {}, set(), 15)
    assert got["status"] == "NO_CONTRACT" and got["why"] == "Not alerted: no listed contract"
    day = lc.verdict([got], [], [], 0, False, 10, 20)
    assert day["result"] == "PASS" and day["no_contract"] == 1 and day["missed"] == 0


# ----------------------------------------------------------------------------- the day

def test_an_expected_trigger_the_lane_never_decided_fails_the_day():
    found = lc.compare([EXPECTED], [], {}, set(), WIN, ist("15:45"), 15)
    assert [t["status"] for t in found["table"]] == ["MISSED"]
    assert lc.verdict(found["table"], [], [], 0, False, 10, 20)["result"] == "FAIL"


def test_an_alert_the_tape_does_not_show_or_outside_the_window_fails_the_day():
    stray = row("ALERTED", "15:20", words="Alert sent", quote=FRESH, event_id="e9")
    stray["bar_close_at"] = ist("15:20").isoformat()
    found = lc.compare([], [stray], {"e9": "PENDING_APPROVAL"}, {"e9"}, WIN, ist("15:45"), 15)
    assert found["unexpected"] and found["outside"]
    reasons = lc.verdict(found["table"], found["unexpected"], found["outside"], 0, False, 10, 20)["fail_reasons"]
    assert any("tape does not show" in r for r in reasons) and any("outside the session window" in r for r in reasons)


def test_delay_limits_apply_to_the_reached_alerts():
    fast = [{"status": "REACHED", "delay_s": 5.0}] * 19
    assert lc.verdict(fast + [{"status": "REACHED", "delay_s": 9.0}], [], [], 0, False, 10, 20)["result"] == "PASS"
    late = lc.verdict(fast + [{"status": "REACHED", "delay_s": 21.0}], [], [], 0, False, 10, 20)
    assert late["result"] == "FAIL" and "delay max 21.0 s over 20 s" in late["fail_reasons"]


def test_no_tape_is_neither_a_pass_nor_a_fail_but_a_priced_special_session_needs_an_alert():
    no_tape = [{"status": "NO_TAPE"}] * 3
    assert lc.verdict(no_tape, [], [], 0, True, 10, 20)["result"] == "PASS"
    refused = [{"status": "REFUSED", "failed_check": "spread"}]
    assert lc.verdict(refused, [], [], 0, True, 10, 20)["result"] == "FAIL"
    assert lc.verdict(refused, [], [], 0, False, 10, 20)["result"] == "PASS"


def test_a_partial_run_judges_only_the_candles_it_had_a_close_after():
    found = lc.compare([EXPECTED], [], {}, set(), WIN, ist("09:25"), 15)
    assert found["table"] == []


def test_a_no_tape_contracts_price_comes_from_the_bars_fetched_after_the_session(tmp_path):
    folder = tmp_path / "universe" / "options_minute"
    folder.mkdir(parents=True)
    candles = [[(ist("09:24") + timedelta(minutes=i)).isoformat(), 10, 11, 9, 10 + i, 100, 0] for i in range(3)]
    (folder / "TITAN26NOV3300CE.json").write_text(json.dumps({"candles": candles}), encoding="utf-8")
    got = lc.after_session_price(tmp_path, "TITAN26NOV3300CE", ist("09:25").isoformat())
    assert got["price"] == 11.0 and "no recorded spread or open interest" in got["label"]
    assert lc.after_session_price(tmp_path, "OTHER", ist("09:25").isoformat()) is None


def test_a_retried_setup_that_signals_again_on_later_candles_stays_one_trigger():
    def mine(state, close, tape="NO_TAPE"):
        r = row(state, close, failed="price" if state == "RETRY" else None, tape=tape, event_id="e3",
                words="Alert sent" if state == "ALERTED" else "Price could not be read")
        return {**r, "source": "my_strategy", "symbol": "NIFTY", "family": "MY_STRONG_RUNNING_TREND",
                "bar_close_at": ist(close).isoformat()}
    lane = [{**mine("RETRY", "10:00"), "trigger_id": "t1"}, {**mine("RETRY", "10:45"), "trigger_id": "t1"},
            {**mine("ALERTED", "13:00", "TAPE"), "trigger_id": "t1"}]
    expected = {"source": "my_strategy", "root": "NIFTY", "side": "CE", "family": "MY_STRONG_RUNNING_TREND",
                "level": None, "bar_close_at": ist("10:00")}
    found = lc.compare([expected], lane, {"e3": "PENDING_APPROVAL"}, {"e3"}, WIN, ist("15:45"), 15)
    assert found["unexpected"] == [] and len(found["table"]) == 1
    got = found["table"][0]
    assert got["status"] == "NO_TAPE" and got["attempts"] == 3 and got["later"].startswith("ALERTED at 13:00:05")
    # another cross of the same setup is another trigger, never folded into the first
    other = [{**mine("RETRY", "10:00"), "trigger_id": "t1"}, {**mine("RETRY", "11:30"), "trigger_id": "t2"}]
    assert len(lc.chains(other)) == 2


def test_a_late_sighting_is_counted_apart_and_fails_the_day_unless_the_replay_started_late():
    late = [row("MISSED", "09:40", words="Missed: seen 15 min after the 09:25 candle")]
    found = lc.compare([EXPECTED], late, {}, set(), WIN, ist("15:45"), 15, ist("09:15"))
    assert [t["status"] for t in found["table"]] == ["SEEN_LATE"]
    day = lc.verdict(found["table"], [], [], 0, False, 10, 20)
    assert day["result"] == "FAIL" and day["seen_late"] == 1 and day["missed"] == 0
    resumed = lc.compare([EXPECTED], late, {}, set(), WIN, ist("15:45"), 15, ist("09:30"))
    assert [t["status"] for t in resumed["table"]] == ["SEEN_LATE_RUN_START"]
    assert lc.verdict(resumed["table"], [], [], 0, False, 10, 20)["result"] == "PASS"


def test_the_expected_side_reads_the_day_candles_the_store_held_at_the_open(tmp_path):
    """4 Nov: the lane's BANKNIFTY day-and-week-trend setups read the store's day candles; the expected side read only
    recorded day files (none for the index), had no trend and so expected no signal. Both read the store now."""
    from backtest.sandbox.run_day import _repository
    db = tmp_path / "orchestrator.sqlite3"
    with _repository(db).connect() as conn:
        conn.execute("CREATE TABLE idea_daily_bars (symbol TEXT, session TEXT, open REAL, high REAL, low REAL,"
                     " close REAL, volume REAL)")
        conn.executemany("INSERT INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)", [
            ("BANKNIFTY", "2026-11-03", 1, 55600.0, 55100.0, 55540.05, 0),
            ("BANKNIFTY", "2026-11-04", 1, 1.0, 1.0, 1.0, 0)])   # the day itself: never read
    stored = lx.StoredDays(db)
    assert stored.of("BANKNIFTY", date(2026, 11, 4)) == [(date(2026, 11, 3), 55600.0, 55100.0, 55540.05)]

    class NoRecord:
        def day(self, name):
            return []

        def minute(self, name):
            return []
    assert lx.previous_high_low(NoRecord(), "NIFTY BANK", date(2026, 11, 4),
                                stored.of("BANKNIFTY", date(2026, 11, 4))) == (55600.0, 55100.0)
    assert lx.previous_high_low(NoRecord(), "NIFTY BANK", date(2026, 11, 4)) is None


def test_an_index_retry_or_a_scenario_alert_is_listed_never_a_fail():
    """T-3658 (owner 16 Nov 2026): a refused index level is tried again on a later candle, and the put scenarios are on;
    neither has a row in the expected table, so each is listed as unexpected but never fails the day (was: FAIL '2
    alert(s) the tape does not show'). An unexpected baseline alert still fails it."""
    retry = {"source": "index", "root": "FINNIFTY", "side": "CE", "state": "ALERTED", "retry": True}
    scenario = {"source": "scenario", "root": "NIFTY", "side": "PE", "state": "ALERTED", "retry": False}
    stray = {"source": "watchlist", "root": "RELIANCE", "side": "CE", "state": "ALERTED", "retry": False}
    assert lc.verdict([], [retry, scenario], [], 0, False, 10, 20)["result"] == "PASS"
    assert lc.verdict([], [retry, scenario, stray], [], 0, False, 10, 20)["fail_reasons"] == [
        "1 alert(s) the tape does not show"]


def test_a_shock_alert_on_any_fno_stock_is_listed_never_a_fail():
    """T-3704 (owner 16 Nov 2026): a shock alert (option_lane.shock: a breakdown or breakout in any F&O stock, judged by
    its own rule) has no row in the expected table: listed as unexpected, never a FAIL (was: FAIL '1 alert(s) the tape
    does not show' on 12 Nov, PAGEIND PE 14:35)."""
    shocked = {"source": "shock", "root": "PAGEIND", "side": "PE", "state": "ALERTED", "retry": False}
    assert lc.verdict([], [shocked], [], 0, False, 10, 20)["result"] == "PASS"


def test_an_index_expansion_alert_is_listed_never_a_fail():
    """Owner 16 Nov 2026: an index expansion alert (option_lane.index_expansion: an intraday breakout or breakdown on
    an index's own rule) has no row in the expected table: listed as unexpected, never a FAIL."""
    expanded = {"source": "index_expansion", "root": "NIFTY", "side": "PE", "state": "ALERTED", "retry": False}
    assert lc.verdict([], [expanded], [], 0, False, 10, 20)["result"] == "PASS"
