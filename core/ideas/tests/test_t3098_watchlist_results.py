"""T-3098 (owner 6 Nov 2026): Tomorrow's watchlist shows how each share did at the end of the day it was picked for, and
its long text in plain words. Old code: the list showed only which picks became ideas, nothing about the day itself, and
each pick carried the whole stage reason (several long clauses with internal terms).

SIMULATED day candles, fixed clocks, the real session schedule (the list for Thu 5 Nov 2026, the next one for Fri 6 Nov)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr, tomorrow_watchlist_result as res
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.paper_ledger import PaperLedger, ledger_path

IST = shared.session.IST
THU, FRI = "2026-11-05", "2026-11-06"
LONG_STAGE = ("Watch: 139 paper ideas, +0.01 R, +₹461 avg, but one trading day holds 33 of the 139 ideas (24%; at most "
              "20% allowed), it is not yet sure to make money: the low end of its 90% range is −₹303 per idea after costs "
              "(needs above ₹0) and the backtest does not support it yet (recent sessions only: 366 modelled trades over "
              "15 sessions, needs 200 trades over 40 sessions). Modelled option prices: an upper bound (recorded prices "
              "lost ₹180 more per trade, likely ₹94 to ₹261)")


def _at(iso: str, h: int = 0, m: int = 0) -> datetime:
    d = date.fromisoformat(iso)
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def _history(last: str = THU, closes: float = 100.0, volume: float = 1_000_000.0, n: int = 25) -> list[Bar]:
    """``n`` weekday candles up to the day before ``last``."""
    out, day = [], date.fromisoformat(last) - timedelta(days=1)
    while len(out) < n:
        if day.weekday() < 5:
            out.append(Bar(datetime(day.year, day.month, day.day, tzinfo=IST), closes, closes + 1, closes - 1, closes, volume))
        day -= timedelta(days=1)
    return out[::-1]


def _day(ohlcv, iso: str = THU) -> Bar:
    d = date.fromisoformat(iso)
    return Bar(datetime(d.year, d.month, d.day, tzinfo=IST), *ohlcv)


def _type(family="INTRADAY_BREAKOUT", side="BUY", kind="OPTION", level=102.0, **more) -> dict:
    return {"family": family, "side": side, "kind": kind, "level": level, "words": "x", **more}


def _pick(symbol="UP", types=None, close=100.0, **more) -> dict:
    return {"symbol": symbol, "daily_key": symbol, "rank": 1, "close": close, "reasons": ["r"],
            "types": [_type()] if types is None else types, **more}


def _row(target=THU, picks=None, fired=None) -> dict:
    return {"body": {"target_session": target, "built_from": "2026-11-04", "built_at": "2026-11-04T16:20:00+05:30",
                     "picks": [_pick()] if picks is None else picks}, "fired": fired}


# ── one share's day ────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_share_that_went_past_its_level_and_held_worked_with_every_day_figure():
    out = res.pick_result(_pick(), _history() + [_day((101.0, 104.0, 100.5, 103.0, 3_000_000.0))], THU)
    assert out["verdict"] == res.WORKED and out["verdict_word"] == "Worked"
    assert out["verdict_text"] == "Went above 102.00 and closed above it."
    assert (out["change_pct"], out["open_to_close_pct"], out["volume_x"]) == (3.0, 1.98, 3.0)
    assert {m["label"]: m["value"] for m in out["metrics"]} == {
        "Day's change": "+3.00% from 100.00", "Open to close": "+1.98% (101.00 to 103.00)",
        "High and low": "104.00 and 100.50", "Volume": "3.0 times its usual",
        "Close against the level": "0.98% above 102.00"}


def test_a_share_that_went_past_but_closed_back_did_not_hold_and_one_that_never_got_there_is_said():
    faded = res.pick_result(_pick(), _history() + [_day((101.0, 103.0, 99.0, 99.5, 1e6))], THU)
    assert faded["verdict"] == res.FADED and faded["verdict_text"] == "Went above 102.00 but closed back below it."
    assert faded["change_pct"] == -0.5 and faded["with_pick_pct"] == -0.5
    missed = res.pick_result(_pick(), _history() + [_day((101.0, 101.5, 99.0, 101.0, 1e6))], THU)
    assert missed["verdict"] == res.NOT_REACHED and missed["verdict_text"] == "Never went above 102.00. The high was 101.50."


@pytest.mark.parametrize("pick_type", [_type("INTRADAY_BREAKDOWN", level=98.0), _type("STAGED_BREAKDOWN", level=98.0),
                                       _type("BREAKOUT", "SELL", "EQUITY", 98.0)])
def test_a_put_or_a_stock_sell_works_on_the_way_down_though_an_option_type_is_always_a_buy(pick_type):
    out = res.pick_result(_pick(types=[pick_type]), _history() + [_day((99.0, 99.5, 96.0, 97.0, 1e6))], THU)
    assert out["verdict"] == res.WORKED and out["verdict_text"] == "Went below 98.00 and closed below it."
    assert out["change_pct"] == -3.0 and out["with_pick_pct"] == 3.0   # the fall is a gain the way the pick pointed


def test_an_open_past_the_level_is_said_and_a_second_level_is_reported_apart():
    types = [_type(), _type("BREAKOUT", "BUY", "EQUITY", 110.0)]
    out = res.pick_result(_pick(types=types), _history() + [_day((103.0, 105.0, 102.5, 104.0, 1e6))], THU)
    assert out["verdict"] == res.WORKED and out["verdict_text"].endswith("It opened past the level.")
    assert out["also"] == ["Also watched 110.00: not reached."]


def test_a_split_after_the_list_moves_the_whole_candle_and_its_level_is_not_compared():
    """The list saw 200 / 202 / 198; the stored candle now reads 100 / 101 / 99: every price halved."""
    out = res.pick_result(_pick(close=200.0, day_high=202.0, day_low=198.0), _history() + [_day((101.0, 104.0, 100.0, 103.0, 1e6))], THU)
    assert out["verdict"] == res.UNKNOWN and "cannot be compared" in out["verdict_text"]
    assert out["level_adjusted"] is True
    assert out["change_pct"] == 3.0 and not any(m["label"] == "Close against the level" for m in out["metrics"])


def test_a_corrected_close_is_not_a_split_and_the_pick_is_judged_against_its_level():
    """CUMMINSIND, list for Fri 6 Nov: it fell about 14% on Thu 5 Nov, the list read the evening's close 4,135.00 and Kite
    later corrected that close to 4,058.90 with the same high and low. Old code: "a split or bonus", no result."""
    thu = _day((4270.0, 4283.5, 4031.2, 4058.9, 5.8e6), THU)
    fri = _day((4050.9, 4059.0, 3902.1, 4048.8, 2.9e6), FRI)
    pick = _pick("CUMMINSIND", close=4135.0, day_high=4283.5, day_low=4031.2, previous_close=4725.7,
                 types=[_type("INTRADAY_BREAKDOWN", level=4031.2)])
    out = res.pick_result(pick, _history(THU, closes=4700.0) + [thu, fri], FRI, built_from=THU)
    assert out["measured"] and out["verdict"] == res.FADED and not out["level_adjusted"]
    assert out["verdict_text"] == "Went below 4,031.20 but closed back above it."
    assert out["also"] == ["The close the list saw, 4,135.00, was corrected to 4,058.90 after the list was made. "
                           "The level stands as listed."]


def test_a_stored_high_and_low_that_match_with_no_close_difference_say_nothing_of_a_correction():
    out = res.pick_result(_pick(day_high=101.0, day_low=99.0), _history() + [_day((101.0, 104.0, 100.0, 103.0, 1e6))], THU)
    assert out["verdict"] == res.WORKED and out["also"] == []


def test_a_closed_day_says_its_move_against_the_call_with_the_session_named():
    bars = _history() + [_day((101.0, 104.0, 100.0, 103.0, 1e6))]
    assert res.pick_result(_pick(), bars, THU)["move"] == {"call": "CE, bullish", "pct": 3.0, "word": res.WITH_CALL,
                                                           "since": "since Wed close", "at": "Thu 5 Nov close"}
    down = res.pick_result(_pick(types=[_type("INTRADAY_BREAKDOWN", level=98.0)]), bars, THU)["move"]
    assert down["call"] == "PE, bearish" and down["word"] == res.AGAINST_CALL
    assert res.pick_result(_pick(types=[]), bars, THU)["move"]["word"] == res.NO_CALL


def test_an_index_has_no_volume_figure_and_a_share_without_a_candle_is_said_not_counted():
    out = res.pick_result(_pick(segment="INDEX"), _history(volume=0.0) + [_day((101.0, 104.0, 100.0, 103.0, 0.0))], THU)
    assert {m["label"]: m["value"] for m in out["metrics"]}["Volume"] == "No volume for an index"
    gone = res.pick_result(_pick(), _history(), THU)
    assert gone["measured"] is False and gone["verdict_text"] == "No day candle is recorded for this share."


def test_the_usual_volume_needs_its_20_sessions_before_the_day():
    short = res.pick_result(_pick(), _history(n=10) + [_day((101.0, 104.0, 100.0, 103.0, 5e6))], THU)
    assert short["volume_x"] is None
    assert {m["label"]: m["value"] for m in short["metrics"]}["Volume"] == "Usual volume not known"


def test_target_and_stop_come_from_the_ideas_the_share_became():
    ideas = [{"state": "TARGET_HIT"}, {"state": "STOP_HIT"}, {"state": None, "net_rupees_1_lot": -5.0}]
    assert res.idea_text({"ideas": ideas}) == ("It became 3 ideas on paper: 1 reached its target, 1 hit its stop, "
                                               "1 ended in a loss.")
    assert res.idea_text({"ideas": []}) == "It did not become an idea."
    assert res.idea_text(None) == ""


# ── the list: summary, order, time of day ──────────────────────────────────────────────────────────────────────────
def _three():
    picks = [_pick("MISS"), _pick("HOLD"), _pick("FADE"), _pick("NONE")]
    bars = {"MISS": _history() + [_day((100.0, 101.0, 99.0, 100.0, 1e6))],
            "HOLD": _history() + [_day((101.0, 104.0, 100.5, 103.0, 1e6))],
            "FADE": _history() + [_day((101.0, 103.0, 99.0, 99.0, 1e6))]}
    return _row(picks=picks), bars


def test_the_list_summary_counts_what_worked_and_the_average_move_best_first():
    row, bars = _three()
    results, summary = res.measure_list(row, bars)
    assert [r["symbol"] for r in results] == ["HOLD", "FADE", "MISS", "NONE"]
    assert (summary["worked"], summary["reached"], summary["judged"], summary["measured"]) == (1, 2, 3, 3)
    assert summary["avg_change_pct"] == 0.67 and summary["avg_with_pick_pct"] == 0.67
    assert summary["text"] == ("Thu 5 Nov list: 1 of 3 worked (reached their level and closed beyond it). 1 more reached "
                               "their level but closed back. The average share moved +0.67% on the day. The average move the way the "
                               "pick pointed was +0.67%. 1 could not be judged.")


def test_before_the_session_the_new_list_says_no_result_and_the_last_list_shows_its_results():
    row, bars = _three()
    new = _row(FRI, picks=[_pick("NEW")])
    out = twr.view(new, None, None, _at(THU, 18), recent=[new, row], bars=bars)
    assert out["state"] == "UPCOMING"
    results = out["results"]
    assert results["note"] == "No result yet: this list is for Fri 6 Nov, and that session has not opened."
    assert results["state"] == "READY" and results["session"] == THU and results["title"] == "How Thu 5 Nov's list did"
    assert results["as_of"] == "At the close of Thu 5 Nov" and "market data (Kite)" in results["source"]
    assert "not a target or a stop" in results["plan_note"]
    assert results["over_time"]["text"] == "Last 1 list: 1 of 3 worked."


def test_a_list_with_no_earlier_list_says_no_result_plainly():
    row = _row()
    out = twr.view(row, None, None, _at("2026-11-04", 18), recent=[row], bars={})
    assert out["results"]["state"] == "NONE"
    assert out["results"]["note"] == "No result yet: this list is for Thu 5 Nov, and that session has not opened."


@pytest.mark.parametrize("hour,minute", [(10, 0), (15, 29), (15, 35)])
def test_in_session_and_before_the_day_candle_settles_a_stored_candle_is_not_a_result(hour, minute):
    """Any candle stored for today is not final yet (shared.session.settled_since with day_bars)."""
    row, bars = _three()
    out = twr.view(row, None, None, _at(THU, hour, minute), recent=[row], bars=bars)
    assert out["results"]["state"] == "NONE"
    assert out["results"]["note"] == "No result yet: Thu 5 Nov is not over. The result comes after the close."


def test_after_the_close_with_no_candle_stored_says_so_and_with_one_shows_it_with_no_note():
    row, bars = _three()
    waiting = twr.view(row, None, None, _at(THU, 18), recent=[row], bars={})
    assert waiting["results"]["note"] == "No result yet: the close of Thu 5 Nov is not recorded yet."
    done = twr.view(row, None, None, _at(THU, 18), recent=[row], bars=bars)
    assert done["results"]["state"] == "READY" and done["results"]["note"] == ""


def test_off_market_serves_the_last_closed_list_on_a_sunday():
    row, bars = _three()
    new = _row("2026-11-09", picks=[_pick("NEW")])
    out = twr.view(new, None, None, _at("2026-11-08", 7), recent=[new, row], bars=bars)
    assert out["results"]["state"] == "READY" and out["results"]["session"] == THU


def test_an_unverified_day_fails_closed(monkeypatch):
    row, bars = _three()
    monkeypatch.setattr(shared.session, "session_of", lambda *a, **k: None)
    out = twr.view(row, None, None, _at(THU, 18), recent=[row], bars=bars)
    assert out["results"]["state"] == "NONE"
    assert res.day_is_final(date.fromisoformat(THU), _at(THU, 18)) is False


def test_the_record_over_time_covers_each_closed_list():
    row, bars = _three()
    older = _row("2026-11-04", picks=[_pick("OLD", close=100.0)])
    bars = {**bars, "OLD": _history("2026-11-04") + [_day((101.0, 103.0, 100.0, 102.5, 1e6), "2026-11-04")]}
    out = res.block([row, older], bars, None, _at(THU, 18))
    assert out["over_time"]["text"] == "Last 2 lists: 2 of 4 worked."
    assert out["over_time"]["rows"][1]["text"] == "Wed 4 Nov: 1 of 1 worked, +2.50% the way the pick pointed"


def test_candles_that_cannot_be_read_are_said_and_the_list_still_shows():
    row = _row()
    out = twr.view_of({"row": row, "previous": None, "recent": [row], "bars_error": "OperationalError"}, None, _at(THU, 7))
    assert out["state"] == "UPCOMING" and out["count"] == 1
    assert out["results"]["state"] == "UNAVAILABLE" and "could not be read" in out["results"]["note"]


def test_a_stored_list_that_cannot_be_measured_is_said_and_the_plan_survives():
    row = _row(picks=[_pick(types=[_type(level="not a number")])])
    out = twr.view(_row(FRI), None, None, _at(THU, 18), recent=[row], bars={"UP": _history() + [_day((1.0, 2.0, 1.0, 2.0, 1.0))]})
    assert out["state"] == "UPCOMING" and out["results"]["state"] == "UNAVAILABLE"


# ── the read: stored data only ────────────────────────────────────────────────────────────────────────────────────
def test_the_read_takes_the_lists_and_their_candles_from_the_stores(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    store.upsert_daily_bars("HOLD", _history() + [_day((101.0, 104.0, 100.5, 103.0, 2e6))])
    store.upsert_daily_bars("OTHER", _history())
    ledger = PaperLedger(ledger_path(db))
    tw.write(ledger, _row(picks=[_pick("HOLD")])["body"])
    tw.write(ledger, _row(FRI, picks=[_pick("NEXT")])["body"])
    rows = twr.read_rows(db, store.daily_bars_since)
    assert [r["body"]["target_session"] for r in rows["recent"]] == [FRI, THU]
    assert set(rows["bars"]) == {"HOLD"} and rows["bars"]["HOLD"][-1].close == 103.0
    assert len(rows["bars"]["HOLD"]) >= 21   # the 20 sessions before the day are in the window
    out = twr.view_of(rows, None, _at(THU, 18))
    assert out["results"]["picks"][0]["verdict"] == res.WORKED and out["results"]["picks"][0]["volume_x"] == 2.0


def test_the_read_says_when_the_candles_fail_and_keeps_the_list(tmp_path):
    db = tmp_path / "orchestrator.sqlite3"
    tw.write(PaperLedger(ledger_path(db)), _row()["body"])

    def broken(*_):
        raise OSError("no")
    rows = twr.read_rows(db, broken)
    assert rows["row"] and rows["bars_error"] == "OSError"


# ── plain words ────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("old,new", [
    ("volume 4.3x its usual today", "Traded 4.3 times its usual volume"),
    ("opened 3.0% lower today", "Opened 3.0% lower"),
    ("closed below the previous day's low", "Closed below the low of the day before"),
    ("4.1% weaker than NIFTY today", "Did 4.1% worse than NIFTY"),
    ("3.0% stronger than NIFTY today", "Did 3.0% better than NIFTY"),
    ("closed near the day's low 1,716.40 (tomorrow's previous-day level)", "Closed near its day low of 1,716.40"),
    ("narrowest day range in 7 sessions (a squeeze)", "Smallest high-to-low range in 7 sessions"),
    ("trend breakout setup (down)", "Broke below its recent low in a downtrend"),
    ("trend pullback setup (up)", "Dipped inside an uptrend"),
    ("results due next session", "Results due next session"),
])
def test_every_stored_reason_reads_as_a_short_sentence(old, new):
    assert twr.plain_reason(old) == new


def test_the_builders_reason_words_are_all_translated():
    """The ranking's own words, so a reworded reason there cannot slip past the plain words unnoticed."""
    bars = _history(closes=100.0, n=30)
    mover = bars[:-1] + [Bar(bars[-1].ts, 103.0, 104.0, 102.5, 104.0, 3_000_000.0)]
    from shared.contracts.ideas_params import load_params
    pick = tw.score_close("MOVER", mover, nifty_change=0.0, events=[], params=load_params(), cfg=tw.Settings())
    assert pick["reasons"] and all(twr.plain_reason(r) != r[:1].upper() + r[1:] for r in pick["reasons"])


def test_the_trigger_is_said_from_the_stored_level_and_side():
    assert twr.plain_trigger(_type(level=784.6)) == "Call option buy if it goes above 784.60."
    assert twr.plain_trigger(_type("INTRADAY_BREAKDOWN", level=1215.5)) == "Put option buy if it goes below 1,215.50."
    assert twr.plain_trigger(_type("BREAKOUT", "BUY", "EQUITY", 153.0)) == "Stock buy on a breakout if it goes above 153.00."
    assert twr.plain_trigger(_type("PULLBACK", "SELL", "EQUITY", 90.0)) == "Stock sell after a pullback if it goes below 90.00."


EVIDENCE = {"stage": "WATCH", "stage_text": LONG_STAGE, "backtest_text": "b", "paper_text": "p",
            "backtest": {"trades": 366, "expectancy_rs": 346.39}, "paper": {"n": 139, "mean_net_rupees": -90.87}}


def test_the_long_stage_reason_becomes_short_sentences_and_keeps_the_estimate_warning():
    text = twr.plain_record(EVIDENCE)
    assert text == ("Past-data test: 366 trades made ₹346 each after costs. On paper: 139 ideas lost ₹90.87 each. "
                    "Its record is not good enough yet. Test prices are estimates, so real results may be lower.")
    assert len(text) < len(LONG_STAGE) / 2
    assert twr.plain_record({"stage": None, "backtest": None, "paper": None, "backtest_text": "Backtest: could not be read"}) == (
        "Past-data test: could not be read. On paper: could not be read. Its stage is not known.")


def test_the_view_gives_each_pick_its_plain_lines_and_no_internal_code():
    pick = _pick(types=[_type(evidence=EVIDENCE), _type("BREAKOUT", "BUY", "EQUITY", 103.0)],
                 reasons=["volume 4.3x its usual today", "opened 3.0% lower today", "4.1% weaker than NIFTY today",
                          "trend breakout setup (down)"])
    row = _row(FRI, picks=[pick])
    gift = {"status": "OK", "target_session": FRI, "implied_gap_pct": 0.42, "line": "GIFT NIFTY implies open ~+0.4% (range x)"}
    out = twr.view(row, None, gift, _at(THU, 18), recent=[row], bars={})
    plain = out["picks"][0]["plain"]
    assert plain["why"] == "Traded 4.3 times its usual volume. Opened 3.0% lower. Did 4.1% worse than NIFTY. And 1 more."
    assert plain["why_all"].endswith("Broke below its recent low in a downtrend.")
    assert plain["trigger"] == "Call option buy if it goes above 102.00."
    assert plain["also"] == ["Stock buy on a breakout if it goes above 103.00."]
    assert out["gap"]["line"] == "GIFT NIFTY points to an open about +0.4% from the last close. This is a rough guess."
    assert out["picks"][0]["gap_note"] == ("GIFT NIFTY points to a higher open (+0.4%). The price may already be past "
                                           "this level at the open.")
    assert "_" not in " ".join([plain["why"], plain["trigger"], plain["record"], out["advisory"]])


def test_the_last_list_record_is_short_sentences_from_its_numbers():
    fired = {"count": 12, "fired": 7, "won": 2, "lost": 5, "net_rupees_1_lot": 7970.18, "text": "old words"}
    row = _row(fired=fired)
    out = twr.view(_row(FRI), row, None, _at(THU, 18), recent=[], bars={})
    assert out["previous"]["text"] == ("Thu 5 Nov list: 7 of 12 shares became ideas. On paper 2 made money and 5 lost. "
                                       "Together +₹7,970 per lot.")
    assert res.fired_words(THU, {"count": 2, "fired": 0}) == "Thu 5 Nov list: 0 of 2 shares became ideas."


def test_a_move_that_rounds_to_nothing_has_no_sign():
    """Live 9 Dec 2026: a GIFT NIFTY gap of -0.02% was printed "−0.0%". Rounded to nothing, a move has no sign."""
    assert res.signed(-0.02, 1) == "0.0%"
    assert res.signed(0.02, 1) == "0.0%"
    assert res.signed(-1.2, 1) == "\u22121.2%"
    assert res.signed(0.5, 1) == "+0.5%"
