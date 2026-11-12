"""T-3361: a lane alert whose My strategy holds overnight is judged over its whole hold (the next sessions' recorded
option bars: the overnight gap, decay and IV as the premium moved), or stays HOLD_PENDING until those bars exist.
Old code: the nightly scorecard judged it on its entry day only, at that day's exit, so a gap through the stop the next
morning never showed. Mocked bars and catalogue, fixed dates; no Kite, no store."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import shared.session
from backtest.research import scorecard as sc
from backtest.sandbox import lane_outcome as lo
from backtest.sandbox import ports
from ideas.ideas.option_lane import audit

ENTRY_DAY = date(2026, 11, 11)
NEXT = shared.session.next_session(ENTRY_DAY)
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}


def _bars(day: date, start: str, n: int, price: float, low: float | None = None) -> list:
    t0 = datetime.fromisoformat(f"{day.isoformat()}T{start}:00+05:30")
    return [SimpleNamespace(open_time=t0 + timedelta(minutes=i), open=price, high=price + 0.5,
                            low=low if low is not None else price - 0.5, close=price) for i in range(n)]


@pytest.fixture
def market(monkeypatch):
    """The entry day trades flat at 100 to the close; the next session opens at 80, through the 90 stop."""
    days = {ENTRY_DAY: _bars(ENTRY_DAY, "14:00", 90, 100.0), NEXT: _bars(NEXT, "09:15", 30, 80.0, low=78.0)}

    class Bars:
        def __init__(self, _root, day, *_a):
            self.day = day

    class Catalogue:
        def __init__(self, *_a):
            pass

        def nfo(self):
            return [{"tradingsymbol": "ABB26NOV5000CE", "lot_size": 125, "tick_size": 0.05}]
    monkeypatch.setattr(ports, "RecordedBars", Bars)
    monkeypatch.setattr(ports, "ReplayCatalogue", Catalogue)
    monkeypatch.setattr(lo, "session_bars", lambda bars, contract, day: list(days.get(day, [])))
    import option_charges
    monkeypatch.setattr(option_charges, "friction_for", lambda *a: CELL)
    return days


def alert(time_exit):
    return {"trigger_id": "T1", "symbol": "ABB", "family": "MY_STOCK_EMA_9_20_45_HOLD_2_SESSIONS",
            "contract": "ABB26NOV5000CE", "entry": 100.0, "stop": 90.0, "t1": 130.0, "lot": 125,
            "fired_at": f"{ENTRY_DAY.isoformat()}T14:00:05+05:30", "time_exit": time_exit}


HELD = {"rule": audit.HOLD_PLAN_RULE, "at": None, "hold": audit.NEXT_OPEN, "until": NEXT.isoformat()}


def test_an_overnight_hold_is_judged_through_the_next_mornings_gap(market):
    got = sc.simulate([alert(HELD)], ENTRY_DAY.isoformat(), Path("."), models=("base",))["T1"]["base"]
    assert got["result"] == "STOP" and got["gap"] is True and got["held_until"] == NEXT.isoformat()
    same_day = sc.simulate([alert(None)], ENTRY_DAY.isoformat(), Path("."), models=("base",))["T1"]["base"]
    assert same_day["result"] != "STOP"        # the entry day alone (the old judge) never saw the gap


def test_a_hold_whose_later_session_has_no_bars_is_pending_never_a_same_day_figure(market):
    market.pop(NEXT)
    got = sc.simulate([alert(HELD)], ENTRY_DAY.isoformat(), Path("."), models=("base", "stress"))["T1"]
    assert got["base"]["result"] == lo.HOLD_PENDING and got["base"].get("net") is None
    card = sc.build([alert(HELD)], {}, {"T1": got}, ENTRY_DAY.isoformat())
    assert card["totals"]["base"]["net"] is None and card["totals"]["base"]["hold_pending"] == 1


def test_a_pending_hold_is_judged_again_once_its_last_session_is_in(market, tmp_path):
    later = market.pop(NEXT)
    sims = sc.simulate([alert(HELD)], ENTRY_DAY.isoformat(), Path("."))
    sc.write(sc.build([alert(HELD)], {}, sims, ENTRY_DAY.isoformat()), tmp_path)
    market[NEXT] = later
    assert sc.rescore_pending(tmp_path, Path("."), NEXT.isoformat()) == [ENTRY_DAY.isoformat()]
    card = json.loads((tmp_path / f"{ENTRY_DAY.isoformat()}.json").read_text(encoding="utf-8"))
    assert card["rows"][0]["stress"]["result"] == "STOP" and card["totals"]["stress"]["judged"] == 1
    assert sc.rescore_pending(tmp_path, Path("."), NEXT.isoformat()) == []     # nothing left pending


def test_an_older_row_without_its_plan_takes_the_setups_plan_or_is_not_scored():
    mine = [SimpleNamespace(family="MY_X", holds_overnight=True, holds_to_next_open=False,
                            exit_session=lambda d: shared.session.next_session(shared.session.next_session(d)))]
    got = lo.hold_plan({"rule": audit.HOLD_PLAN_RULE, "at": None}, "MY_X", ENTRY_DAY, strategies=mine)
    assert got["hold"] == audit.SESSIONS and got["until"] > NEXT and "current hold plan" in got["basis"]
    assert lo.hold_plan({"rule": audit.HOLD_PLAN_RULE}, "MY_GONE", ENTRY_DAY, strategies=mine)["until"] is None
    assert lo.hold_plan({"rule": audit.HOLD_TO_CLOSE_RULE}, "MY_X", ENTRY_DAY, strategies=mine) is None


def test_the_alert_records_its_hold_plan_and_last_session():
    s = SimpleNamespace(holds_to_next_open=False, exit_session=lambda d: date(2026, 11, 13))
    got = audit.hold_exit(s, datetime.fromisoformat("2026-11-11T15:15:00+05:30"))
    assert got == {"rule": audit.HOLD_PLAN_RULE, "at": None, "hold": audit.SESSIONS, "until": "2026-11-13"}
