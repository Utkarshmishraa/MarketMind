"""T-3183: each pick says its side first and how stretched its close is; a stretched pick stays at its rank with a plain flag
(owner 7 Nov: M&M's run is the target). Old code: the pick left the list; before that it had no side label and no stretch, and a
stock sell below a level read 'on a breakout'. SIMULATED day bars,
fixed clocks."""
from __future__ import annotations

import pytest
from datetime import date, datetime, timedelta

import shared.session
from ideas import tomorrow_watchlist as tw, tomorrow_watchlist_read as twr
from ideas.ideas.equity import daily_contexts
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar

IST = shared.session.IST
PARAMS = load_params()
FRI = date(2026, 11, 6)
PIIND_STRETCH = {"pct_from_ema20": -16.8, "rsi_day": 25.0, "rsi_week": 31.7, "pct_from_year_high": -54.8, "pct_from_year_low": 1.0}


def _bars(closes, last: date = FRI) -> list[Bar]:
    days, day = [], last
    while len(days) < len(closes):
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return [Bar(datetime(d.year, d.month, d.day, tzinfo=IST), c, c + 1.0, c - 1.0, c, 1_000_000.0)
            for d, c in zip(reversed(days), closes)]


def _series(bars, next_session=None):
    return tw.stretch_series(bars, daily_contexts("X", bars, lookback=20, tick_size=0.05), next_session)


def _pick(way="down", stretch=None, note=None, symbol="PIIND", level=1716.4):
    family = "INTRADAY_BREAKDOWN" if way == "down" else "INTRADAY_BREAKOUT"
    return {"symbol": symbol, "direction_note": note, "stretch": stretch, "reasons": [],
            "types": [{"family": family, "side": "BUY", "kind": "OPTION", "level": level}]}


def test_percent_from_ema20_is_signed_and_rsi_is_the_days():
    falling = _series(_bars([100.0 - i for i in range(40)]))[-1]
    assert falling["pct_from_ema20"] < 0 and falling["rsi_day"] == 0.0
    rising = _series(_bars([100.0 + i for i in range(40)]))[-1]
    assert rising["pct_from_ema20"] > 0 and rising["rsi_day"] == 100.0


def test_week_rsi_reads_closed_weeks_only_and_an_unknown_next_session_fails_closed():
    closes = [100.0 + i for i in range(120)]
    closes[-1] = 40.0     # Friday's collapse is in the week that may still be forming
    bars = _bars(closes)
    closed = _series(bars, date(2026, 11, 9))[-1]["rsi_week"]        # next session Monday: the week closed on Friday
    forming = _series(bars, date(2026, 11, 8))[-1]["rsi_week"]       # next session Sunday (Muhurat): same week, still forming
    unknown = _series(bars)[-1]["rsi_week"]
    assert closed < 95.0 and forming == 100.0
    assert unknown == forming


def test_each_bar_reads_only_its_own_and_earlier_bars():
    bars = _bars([100.0 + (i % 7) * 3 for i in range(300)])
    whole = _series(bars)
    cut = bars[:280]
    assert _series(cut, bars[280].session)[-1] == whole[279]


def test_the_year_extremes_need_a_year_of_sessions():
    short = _series(_bars([100.0] * 251))[-1]
    assert short["pct_from_year_high"] is None and short["pct_from_year_low"] is None
    whole = _series(_bars([100.0] * 251 + [90.0]))[-1]
    assert whole["pct_from_year_high"] == -10.9 and whole["pct_from_year_low"] == 1.1      # high 101, low 89


def test_a_pick_carries_its_stretch_through_the_one_scoring():
    bars = _bars([100.0] * 39 + [80.0])
    pick = tw.score_close("X", bars, nifty_change=0.0, events=[], params=PARAMS, cfg=tw.Settings(), next_session=date(2026, 11, 9))
    ctxs = daily_contexts("X", bars, lookback=int(PARAMS["equity"]["breakout"]["lookback_sessions"]))
    same = tw.score_day("X", bars, ctxs, len(bars) - 1, tw.stretch_series(bars, ctxs, date(2026, 11, 9))[-1], nifty_change=0.0,
                        events=[], params=PARAMS, cfg=tw.Settings())
    assert pick == same and pick["stretch"]["pct_from_ema20"] < -10


def test_stretched_means_the_way_the_pick_points_either_direction():
    assert tw.far_from_ema20("down", {"pct_from_ema20": -16.8}, 10.0)
    assert tw.far_from_ema20("up", {"pct_from_ema20": 10.0}, 10.0)
    assert not tw.far_from_ema20("up", {"pct_from_ema20": -16.8}, 10.0)     # far under EMA 20 but pointing up: not stretched that way
    assert not tw.far_from_ema20("down", {"pct_from_ema20": -9.9}, 10.0)
    assert not tw.far_from_ema20("down", {"pct_from_ema20": None}, 10.0)


def _falling(start):   # a share that falls hard on the last day, so its pick points down
    return _bars([start] * 39 + [start * 0.8])


def test_a_stretched_pick_stays_at_its_rank_and_is_flagged():
    bars = {"AAA": _falling(100.0), "BBB": _falling(200.0), "CALM": _bars([100.0] * 39 + [100.5]), "NIFTY_50": _bars([24000.0] * 40)}
    plain = tw.rank(bars, FRI, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=2))
    flagged = tw.rank(bars, FRI, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=2, stretched_flag_from_ema20_pct=10.0))
    assert [p["symbol"] for p in flagged["picks"]] == [p["symbol"] for p in plain["picks"]]     # no drop, no rank change
    assert [p["rank"] for p in flagged["picks"]] == [1, 2] and [p["score"] for p in flagged["picks"]] == [p["score"] for p in plain["picks"]]
    assert all(p["stretched"] for p in flagged["picks"]) and not any(p["stretched"] for p in plain["picks"])
    assert "left_out" not in flagged


def test_a_calm_pick_is_not_flagged():
    bars = {"CALM": _bars([100.0] * 39 + [100.5]), "NIFTY_50": _bars([24000.0] * 40)}
    ranked = tw.rank(bars, FRI, events_by_name={}, params=PARAMS, cfg=tw.Settings(top_n=5, stretched_flag_from_ema20_pct=10.0))
    assert not any(p["stretched"] for p in ranked["picks"])


def test_the_flag_value_is_in_the_file_and_no_rule_is_left_behind():
    assert tw.load_settings().stretched_flag_from_ema20_pct == 10.0
    assert not hasattr(tw, "leave_out_stretched") and not hasattr(twr, "_left_out")


def test_the_side_comes_first_in_plain_words():
    assert twr.result.call_words(_pick("down")) == "PE, bearish"
    assert twr.result.call_words(_pick("up")) == "CE, bullish"
    mixed = _pick("up", note="Mixed day: up on the day but closed nearer the day's low, so it could go either way")
    mixed["types"].append({"family": "INTRADAY_BREAKDOWN", "side": "BUY", "kind": "OPTION", "level": 90.0})
    assert twr.result.call_words(mixed) == "CE or PE, could go either way"
    assert twr.plain_pick(_pick("down"))["direction"] == "PE, bearish"


def test_a_stock_sell_below_a_level_is_a_breakdown_not_a_breakout():
    sell = {"family": "BREAKOUT", "side": "SELL", "kind": "EQUITY", "level": 90.0}
    assert twr.plain_trigger(sell) == "Stock sell on a breakdown if it goes below 90.00."
    buy = {"family": "BREAKOUT", "side": "BUY", "kind": "EQUITY", "level": 153.0}
    assert twr.plain_trigger(buy) == "Stock buy on a breakout if it goes above 153.00."


def test_the_stretch_is_stated_for_the_side_of_the_pick():
    assert twr.plain_stretch(_pick("down", PIIND_STRETCH)) == ("How stretched: 16.8% under EMA 20. RSI 25 on the day, 32 on the last "
                                                               "closed week. 1.0% above its 1-year low.")
    up = twr.plain_stretch(_pick("up", {"pct_from_ema20": 12.0, "rsi_day": 78.0, "rsi_week": None,
                                        "pct_from_year_high": 0.0, "pct_from_year_low": 90.0}))
    assert up == "How stretched: 12.0% over EMA 20. RSI 78 on the day, not known on the last closed week. At its 1-year high."
    assert twr.plain_stretch(_pick("down", None)) == ""       # a list stored before this says nothing rather than guessing


def test_the_flag_says_how_far_in_plain_words():
    up = {**_pick("up", {"pct_from_ema20": 10.54}), "stretched": True}
    assert twr.plain_stretched(up) == "Stretched: already 10.5% above EMA 20"
    assert twr.plain_stretched({**_pick("down", PIIND_STRETCH), "stretched": True}) == "Stretched: already 16.8% below EMA 20"
    assert twr.plain_stretched({**_pick("up", {"pct_from_ema20": 4.0}), "stretched": False}) == ""
    assert twr.plain_stretched(_pick("down", PIIND_STRETCH)) == ""       # a list stored before the flag says nothing


def test_the_view_carries_the_flag_and_drops_an_old_lists_left_out():
    pick = {**_pick("up", {"pct_from_ema20": 10.5}, symbol="M&M", level=3300.0), "stretched": True}
    body = {"target_session": "2026-11-09", "built_from": "2026-11-06", "picks": [pick], "left_out": [_pick("down", PIIND_STRETCH)],
            "settings": {"stretched_flag_from_ema20_pct": 10.0}}
    out = twr.view({"body": body, "fired": None}, None, None, datetime(2026, 11, 7, 18, 0, tzinfo=IST))
    assert [p["symbol"] for p in out["picks"]] == ["M&M"]
    assert out["picks"][0]["plain"]["stretched"] == "Stretched: already 10.5% above EMA 20"
    assert "left_out" not in out and "stretch_rule" not in out


# T-3190: the evening's closes are provisional, so the list for the coming session is rebuilt from the corrected ones, by itself
class _Store:
    def __init__(self, scan, stored=True):
        self.scan, self.stored = scan, stored

    def latest_scan(self):
        return self.scan

    def last_daily_session(self, _symbol):
        return date(2026, 11, 6) if self.stored else None

    def connect(self):
        raise AssertionError("not read here")


SETTLED_MORNING = datetime(2026, 11, 8, 8, 30, tzinfo=IST)      # Sunday: the Muhurat session is the next one, at 13:45
SCAN = {"as_of": "2026-11-06", "created_at": "2026-11-08T08:20:00+05:30"}


@pytest.fixture
def morning(monkeypatch):
    saved, built = {}, []

    def fake_build(_store, session, **_inputs):
        built.append(session)
        return {"target_session": "2026-11-08", "built_from": session.isoformat(), "notes": [], "picks": []}

    monkeypatch.setattr(tw, "build", fake_build)
    monkeypatch.setattr(tw, "read", lambda _ledger, target: saved.get(target))
    monkeypatch.setattr(tw, "write", lambda _ledger, body: saved.__setitem__(body["target_session"], {"body": body}))
    return saved, built


def test_the_list_is_rebuilt_once_from_the_settled_closes(morning):
    saved, built = morning
    saved["2026-11-08"] = {"body": {"target_session": "2026-11-08", "picks": ["evening"]}}
    assert tw.morning_rebuild(_Store(SCAN), None, SETTLED_MORNING, lambda _s: {}) == "BUILT"
    assert built == [date(2026, 11, 6)]
    assert saved["2026-11-08"]["body"]["closes_settled"] is True and "corrected closes" in saved["2026-11-08"]["body"]["notes"][-1]
    assert tw.morning_rebuild(_Store(SCAN), None, SETTLED_MORNING, lambda _s: {}) == "KEPT" and len(built) == 1


def test_the_rebuild_waits_for_the_settled_scan_and_stays_inside_the_window(morning):
    _saved, built = morning
    evening_scan = {"as_of": "2026-11-06", "created_at": "2026-11-06T16:30:00+05:30"}
    assert tw.morning_rebuild(_Store(evening_scan), None, SETTLED_MORNING, lambda _s: {}) == "WAITING"
    assert tw.morning_rebuild(_Store(None), None, SETTLED_MORNING, lambda _s: {}) == "WAITING"
    assert tw.morning_rebuild(_Store(SCAN, stored=False), None, SETTLED_MORNING, lambda _s: {}) == "WAITING"
    assert tw.morning_rebuild(_Store(SCAN), None, datetime(2026, 11, 6, 18, 0, tzinfo=IST), lambda _s: {}) == "OUTSIDE"
    assert built == []
