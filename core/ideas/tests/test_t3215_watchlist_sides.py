"""T-3215 (owner, 7 Nov 2026): the list for Sun 8 Nov had 8 PE / 4 CE picks on a day NIFTY rose 2.01 %, and HAL named "option
buy (PE) on a break below 4,828" and "stock buy (trend pullback) above 4,998.30" in one pick. Old code: the option side
followed the day and every equity setup kept its own side (one pick, two sides), and the market's move weighed nothing.

Now (a) a pick names one side: on a one-way day the day's side, and a setup on the other side is left out with its points;
a mixed day takes the setup's side; (b) after a day NIFTY moved 0.5 % or more, a pick against that move is listed after the
picks with it, never removed, and says so. Fixed SIMULATED day bars, the real session schedule (Wed 4 -> Thu 5 Nov 2026)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import yaml

import shared.session
from ideas import tomorrow_watchlist as tw
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar
from ideas.tomorrow_watchlist_result import direction, ways

IST = shared.session.IST
SESSION = date(2026, 11, 4)
PARAMS = load_params()


def _days(n: int, last: date = SESSION) -> list[date]:
    out, day = [], last
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def _bars(closes, *, last=None, volume=1_000_000.0, spread=1.0) -> list[Bar]:
    out = [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c - 0.2, c + spread, c - spread, c, volume)
           for d, c in zip(_days(len(closes)), closes)]
    if last:
        out[-1] = Bar(out[-1].ts, *last)
    return out


DAY = lambda close, high, low: SimpleNamespace(close=close, high=high, low=low)   # noqa: E731
PREV = DAY(100.0, 101.0, 99.0)
DOWN_DAY = DAY(98.0, 100.5, 97.8)      # closed below the previous day's low
MIXED_DAY = DAY(100.5, 101.5, 99.8)    # up on the day, closed nearer the low
PULLBACK_BUY = SimpleNamespace(side="BUY", family="PULLBACK", trigger=102.3)


def test_the_hal_case_one_pick_names_one_side():
    # old: ["down"] with the BUY setup kept -> a PE and a stock buy in one pick
    assert tw.sides_of(DOWN_DAY, PREV, [PULLBACK_BUY], None) == (["down"], [PULLBACK_BUY])
    assert tw.sides_of(DOWN_DAY, PREV, [PULLBACK_BUY], "day") == (["down"], [])
    assert tw.sides_of(DOWN_DAY, PREV, [PULLBACK_BUY], "setup") == (["up"], [PULLBACK_BUY])
    assert tw.SIDE_PREFER == "day"
    types = tw.candidate_types("HAL", DOWN_DAY, PREV, [], ["down"])
    assert [t["words"] for t in types] == ["option buy (PE) on a break below 97.80"]


def test_a_mixed_day_takes_the_setups_side_and_without_a_setup_names_both():
    assert tw.sides_of(MIXED_DAY, PREV, [PULLBACK_BUY], "day") == (["up"], [PULLBACK_BUY])
    assert tw.sides_of(MIXED_DAY, PREV, [], "day")[0] == ["up", "down"]


def test_score_close_leaves_out_the_setup_on_the_other_side_with_its_points(monkeypatch):
    bars = _bars([100.0] * 30, last=(100.0, 100.5, 97.8, 98.0, 3_000_000.0))
    monkeypatch.setattr(tw, "find_setups", lambda ctx, params: [PULLBACK_BUY])
    old = tw.score_close("HAL", bars, nifty_change=0.0, events=[], params=PARAMS, cfg=tw.Settings(), prefer=None)
    new = tw.score_close("HAL", bars, nifty_change=0.0, events=[], params=PARAMS, cfg=tw.Settings())
    assert {direction(t) for t in old["types"]} == {"down", "up"}   # the defect
    assert {direction(t) for t in new["types"]} == {"down"} and all(t["kind"] == "OPTION" for t in new["types"])
    assert new["score"] == round(old["score"] - tw.Settings().scores["setup"], 2)
    assert not any("setup" in r for r in new["reasons"])


NIFTY_UP = _bars([24000.0] * 30, last=(24050.0, 24500.0, 24000.0, 24480.0, 1_000_000.0), spread=50.0)   # +2.0 %
NIFTY_FLAT = _bars([24000.0] * 30, spread=50.0)
FALLER = _bars([100.0] * 30, last=(97.0, 97.2, 95.0, 95.0, 4_000_000.0))   # gapped down, 4x volume, closed at its low
RISER = _bars([100.0] * 30, last=(101.0, 102.0, 100.8, 102.0, 1_500_000.0))  # up, closed at its high


def _rank(nifty, **kw):
    return tw.rank({"FALLER": FALLER, "RISER": RISER, "NIFTY_50": nifty}, SESSION, events_by_name={}, params=PARAMS,
                   cfg=tw.Settings(top_n=kw.pop("top_n", 1)), **kw)


def test_after_a_strong_up_day_a_put_pick_is_listed_after_the_calls_never_removed():
    old = _rank(NIFTY_UP, market_mode=None)
    assert [p["symbol"] for p in old["picks"]] == ["FALLER"]        # the put outranked the call on a +2 % day
    new = _rank(NIFTY_UP)
    assert [p["symbol"] for p in new["picks"]] == ["RISER"]
    both = _rank(NIFTY_UP, top_n=3)   # NIFTY itself is ranked too (an index pick, with the market)
    faller = both["picks"][-1]
    assert faller["symbol"] == "FALLER" and faller["rank"] == len(both["picks"]) and faller["against_market"] is True
    assert ways(faller) == ["down"]
    assert "against the market: NIFTY moved up today, so it is listed after the picks with it" in faller["reasons"]
    assert both["market"] == {"source": "nifty_day", "mode": "downrank", "way": 1, "words": "up"}
    assert both["picks"][0]["against_market"] is False


def test_a_flat_market_weighs_nothing():
    out = _rank(NIFTY_FLAT, top_n=2)
    assert out["market"]["way"] == 0 and [p["symbol"] for p in out["picks"]] == [p["symbol"] for p in _rank(NIFTY_FLAT, top_n=2, market_mode=None)["picks"]]
    assert not any(p["against_market"] for p in out["picks"])


def test_the_market_side_reads():
    assert tw.market_way("nifty_day", [], None, 0.49) == 0 and tw.market_way("nifty_day", [], None, -0.5) == -1
    assert tw.market_way("nifty_day", [], None, None) is None and tw.market_way(None, [], None, 2.0) is None
    rising = [(d, 100.0 + i) for i, d in enumerate(_days(200))]
    assert tw.market_way("trend", rising, date(2026, 11, 5), None) == 1
    assert tw.market_way("trend", rising[:3], date(2026, 11, 5), None) is None   # too few candles: not read


def test_the_trend_values_are_the_owners_index_rule():
    raw = yaml.safe_load((Path(tw.__file__).resolve().parents[1] / "config" / "my_strategies.yaml").read_text(encoding="utf-8"))
    rule = next(s for s in raw["strategies"] if s["id"] == "nifty-trend-calls-2-sessions")["settings"]["extras"]["day_week_trend"]
    assert {k: rule[k] for k in ("average", "fast", "slow")} == tw.MARKET_TREND


def test_the_study_pairs_each_variant_with_todays_list():
    from backtest.tools import tomorrow_watchlist_side_study as study
    assert study.VARIANTS[0] == study.CONTROL == "None|None" and len(study.VARIANTS) - 1 == 14
    put = {"symbol": "P", "score": 9.0, "types": [{"family": "INTRADAY_BREAKDOWN", "side": "BUY", "kind": "OPTION", "level": 1.0}],
           "direction_note": None, "gross": {"1": -1.0, "3": -1.0}, "fee": 0.1}
    call = {**put, "symbol": "C", "score": 8.0, "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1.0}],
            "gross": {"1": 1.0, "3": 1.0}}
    day = {"cands": {p: [put, call] for p in ("None", "setup", "day")}, "market": {"trend": 0, "nifty_day": 1}, "nifty_pct": 2.0}
    out = study.analyse({"2020-01-01": day, "2020-01-02": day}, 1)
    assert out["control_h1_per_slot_pct"] == -1.1
    assert out["variants"]["None|nifty_day|downrank"]["mean_diff_pct"] == 2.0   # the call takes the one slot
    assert out["variants"]["None|trend|downrank"]["mean_diff_pct"] == 0.0         # a trend with no side changes nothing
