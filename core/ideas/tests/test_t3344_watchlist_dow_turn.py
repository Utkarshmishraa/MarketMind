"""T-3344: the stock day Dow turn (buy) is a labelled ranking tilt on the tomorrow watchlist, never a live rule or a gate.

Fails on the old code: tomorrow_watchlist had no ``mark_dow_turn`` / ``turn_grade`` and no research library row SWING_TURN_STOCKS_DAY.
SIMULATED day bars, the research library's figure given (no data root, no clock read)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from backtest import research_rules as rr
from backtest.tools import dow_turn_rule
from ideas import tomorrow_watchlist as tw
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar

SESSION = date(2026, 11, 4)
CFG = tw.Settings(top_n=5)
PARAMS = load_params()


def _bars(closes: list[float], last: tuple | None = None, spread: float = 1.0) -> list[Bar]:
    days, day = [], SESSION
    while len(days) < len(closes):
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    out = [Bar(datetime(d.year, d.month, d.day, tzinfo=shared.session.IST), c - 0.2, c + spread, c - spread, c, 1_000_000.0)
           for d, c in zip(days[::-1], closes)]
    if last:
        out[-1] = Bar(out[-1].ts, *last)
    return out


NIFTY = _bars([24000.0] * 30, spread=50.0)
SMALL = {"state": "OK", "tier": rr.SMALL_EDGE, "n": 412, "mean_net_pct": 0.21, "t": 2.3, "session": "2026-11-13"}
NONE = {"state": "OK", "tier": rr.NO_EDGE, "n": 412, "mean_net_pct": 0.01, "t": 0.4, "session": "2026-11-13"}
UNSCORED = {"state": "UNAVAILABLE", "reason": "SWING_TURN_STOCKS_DAY is not in the research rule library yet"}
MOVER_DAY = (103.0, 104.0, 102.5, 104.0, 3_000_000.0)   # gap up on 3x volume, close at the high: two stocks with these bars score the same


def _rank(monkeypatch, grade, turned=("ZZZ",)):
    books = {"AAA": _bars([100.0] * 30, MOVER_DAY), "ZZZ": _bars([100.0] * 30, MOVER_DAY), "NIFTY_50": NIFTY}
    ids = {id(books[k][-1]) for k in turned}
    monkeypatch.setattr(dow_turn_rule, "turned_today", lambda bars: id(bars[-1]) in ids)
    return tw.rank(books, SESSION, events_by_name={}, params=PARAMS, cfg=CFG, turn_grade=grade)


def test_the_turn_is_labelled_with_the_library_grade_and_sample(monkeypatch):
    picks = {p["symbol"]: p for p in _rank(monkeypatch, SMALL)["picks"]}
    turn = picks["ZZZ"]["dow_turn"]
    assert turn["label"] == "Dow turn (buy)" and turn["grade"] == "Small edge" and turn["tilt"] == 1
    assert "412 signals" in turn["line"] and "+0.210 %" in turn["line"] and "never a gate" in turn["basis"]
    assert any(r.startswith("Dow turn (buy) today") and "412 signals" in r for r in picks["ZZZ"]["reasons"])
    assert "dow_turn" not in picks["AAA"]


def test_an_edge_breaks_an_equal_score_tie_and_no_edge_changes_nothing(monkeypatch):
    tilted = _rank(monkeypatch, SMALL)["picks"]
    assert [p["symbol"] for p in tilted] == ["ZZZ", "AAA"] and tilted[0]["score"] == tilted[1]["score"]
    plain = _rank(monkeypatch, NONE)["picks"]
    assert [p["symbol"] for p in plain] == ["AAA", "ZZZ"], "NO EDGE: a label only, the order stays by score then symbol"
    assert plain[1]["dow_turn"]["grade"] == "No edge yet" and plain[1]["dow_turn"]["tilt"] == 0


def test_not_scored_yet_is_said_never_assumed_and_nothing_is_hidden(monkeypatch):
    picks = _rank(monkeypatch, UNSCORED)["picks"]
    assert [p["symbol"] for p in picks] == ["AAA", "ZZZ"]
    turn = picks[1]["dow_turn"]
    assert turn["grade"] == "Not graded" and turn["tilt"] == 0 and "not graded yet" in turn["line"]
    assert all("dow_turn" not in p for p in _rank(monkeypatch, None)["picks"]), "no library figure given: no label (provisional list)"


def test_the_library_row_is_registered_long_only_on_stock_day_candles():
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == tw.TURN_ROW)
    assert row["detector"] == "backtest.tools.dow_turn_rule:research_rule" and row["ticket"] == "T-3344"
    assert row["universe"] == ["FNO_STOCKS"] and row["timeframe"] == "day" and row["sides"] == "long" and row["status"] == "NOT CERTIFIED"
    assert row["registered"] == date(2026, 11, 14) and not rr.live_alert_row(row)
    assert (dow_turn_rule.LINE, rr.PRIMARY) in rr.declared_tries(row)
