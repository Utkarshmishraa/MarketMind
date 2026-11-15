"""T-3104: the watchlist picked the option direction only from where the close sat in the day's range, so CGPOWER, down
4.5% and below the previous low but closing near its (low) day high, read 'Call option buy above 784.60'. The direction
now follows the level actually broken and the day's move; a mixed day names both sides and says so. SIMULATED bars."""
from __future__ import annotations

from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr
from shared.contracts.ideas_params import load_params
from ideas.tests.test_t2771_tomorrow_watchlist import _bars

PARAMS = load_params()
CFG = tw.Settings(top_n=2)
PREV = [820.0] * 30   # previous day: close 820, high 821, low 819


def _pick(last, key="CGPOWER") -> dict:
    return tw.score_close(key, _bars(PREV, last=last), nifty_change=0.0, events=[], params=PARAMS, cfg=CFG)


def _options(pick) -> list[tuple]:
    return [(t["family"], t["level"]) for t in pick["types"] if t["kind"] == "OPTION"]


def test_below_the_previous_low_is_a_put_even_when_the_close_is_near_the_day_high():
    pick = _pick((780.0, 784.6, 770.0, 783.0, 3_000_000.0))   # down 4.5%, close near the high of a down day
    assert _options(pick) == [("INTRADAY_BREAKDOWN", 770.0)]
    assert pick["direction_note"] is None
    assert twr.plain_pick(pick)["trigger"] == "Put option buy if it goes below 770.00."


def test_above_the_previous_high_is_a_call_even_when_the_close_is_near_the_day_low():
    pick = _pick((850.0, 880.0, 825.0, 830.0, 3_000_000.0))
    assert _options(pick) == [("INTRADAY_BREAKOUT", 880.0)]
    assert twr.plain_pick(pick)["trigger"] == "Call option buy if it goes above 880.00."


def test_a_move_and_close_that_agree_inside_the_old_range_keep_one_side():
    assert _options(_pick((819.5, 820.9, 819.4, 820.8, 3_000_000.0))) == [("INTRADAY_BREAKOUT", 820.9)]
    assert _options(_pick((820.5, 820.6, 819.1, 819.2, 3_000_000.0))) == [("INTRADAY_BREAKDOWN", 819.1)]


def test_a_mixed_day_names_both_sides_and_says_so():
    # down on the day inside the old range, but the close sits nearer the day's high
    pick = _pick((820.0, 820.5, 819.1, 819.9, 3_000_000.0))
    assert _options(pick) == [("INTRADAY_BREAKDOWN", 819.1), ("INTRADAY_BREAKOUT", 820.5)]
    plain = twr.plain_pick(pick)
    assert plain["trigger"] == ("Mixed day: down on the day but closed nearer the day's high, so it could go either way. "
                                "Put option buy if it goes below 819.10.")
    assert "Call option buy if it goes above 820.50." in plain["also"]


def test_a_stored_list_without_the_note_still_reads():
    plain = twr.plain_pick({"reasons": [], "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION",
                                                      "level": 10.0}]})
    assert plain["trigger"] == "Call option buy if it goes above 10.00."
