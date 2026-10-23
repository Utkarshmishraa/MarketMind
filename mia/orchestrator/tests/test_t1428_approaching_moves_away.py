"""T-1428: an APPROACHING notice ends once price has moved well away from the level. Live 23 Oct 2026 NIFTY 22700 CE
was APPROACHING at 09:30 (0.20 ATR short of the previous-day high), price then fell away and the card stayed on the
Desk until the 15:00 cut-off (T-1424). It now ends (EXPIRED, plain reason) after the close has stayed more than
``entry_timing.approaching.away_atr`` x ATR short of the level for ``away_minutes`` minutes in a row.
Every bar, contract and idea here is SIMULATED; no Kite, no network, no orders. Each test fails on the code before."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.options import Contract
from orchestrator.ideas.series import Bar
from orchestrator.ideas.staged import (APPROACHING_AWAY_REASON, APPROACHING_EXPIRED_REASON, simulate_staged,
                                       staged_defaults)
from orchestrator.tests.test_staged_alerts import CONTRACTS, DAY, PREV, at

PARAMS = staged_defaults()
RULE = PARAMS["entry_timing"]["approaching"]


def spot_bars(end: str, fall_at: str = "10:30", fallen: float = 94.0) -> list[Bar]:
    """Previous-day high 100, ATR 4: the close nears 99.5 on a volume surge at 10:00-10:04 (APPROACHING), then from
    ``fall_at`` sits at ``fallen`` (94 = 1.5 ATR short of the level)."""
    bars, clock = [], at("09:15")
    while clock <= at(end):
        price = fallen if clock >= at(fall_at) else 99.5 if clock >= at("10:00") else 97.0
        volume = 6000 if at("10:00") <= clock < at("10:05") else 1000
        bars.append(Bar(clock, price, price + 0.02, price - 0.02, price, volume))
        clock += timedelta(minutes=1)
    return bars


def ce(bars, now=None, params=PARAMS) -> Idea:
    (idea,) = [i for i in simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], params, now=now)
               if i.contract["option_type"] == "CE"]
    return idea


def test_approaching_away_rule_is_in_config():
    assert RULE["away_atr"] == 1.0 and RULE["away_minutes"] == 15


def test_approaching_away_ends_after_the_run_of_minutes_away():
    idea = ce(spot_bars("11:29"), now=at("11:30"))
    assert idea.status == "EXPIRED"                                   # old: APPROACHING until 15:00
    end = idea.events[-1]
    assert end.type == "IDEA_EXPIRED" and end.price is None
    assert end.at == at("10:30") + timedelta(minutes=RULE["away_minutes"])
    assert end.detail["reason"] == APPROACHING_AWAY_REASON == "Expired: price moved away from the level"


def test_approaching_away_not_before_the_run_completes():
    idea = ce(spot_bars("10:40"), now=at("10:41"))
    assert idea.status == "APPROACHING" and [e.type for e in idea.events] == ["APPROACHING"]


def test_approaching_away_price_still_near_keeps_the_notice():
    idea = ce(spot_bars("14:29", fallen=98.0), now=at("14:30"))         # 0.5 ATR short: still near
    assert idea.status == "APPROACHING"


def test_approaching_away_keeps_the_notice_id():
    early, late = ce(spot_bars("10:20"), now=at("10:21")), ce(spot_bars("11:29"), now=at("11:30"))
    assert late.idea_id == early.idea_id and late.events[0].event_id == early.events[0].event_id


def test_approaching_away_rule_off_falls_back_to_the_cutoff():
    params = {**PARAMS, "entry_timing": {**PARAMS["entry_timing"], "approaching": {**RULE, "away_atr": None}}}
    idea = ce(spot_bars("15:29"), params=params)
    assert idea.events[-1].detail["reason"] == APPROACHING_EXPIRED_REASON


# ── root cause (live 23 Oct NIFTY): the notice was raised after the level had traded and been rejected, on a falling
# price, and nothing ended it when price reversed through the previous-day low ─────────────────────────────────────

def path(points: dict[str, float], end: str = "11:29", surge: str = "10:00") -> list[Bar]:
    """Closes held from each 'HH:MM' key until the next; volume surge in the 5 minutes from ``surge``."""
    keys = sorted(points)
    bars, clock = [], at("09:15")
    while clock <= at(end):
        price = points[max(k for k in keys if at(k) <= clock)]
        volume = 6000 if at(surge) <= clock < at(surge) + timedelta(minutes=5) else 1000
        bars.append(Bar(clock, price, price + 0.02, price - 0.02, price, volume))
        clock += timedelta(minutes=1)
    return bars


def ce_ideas(bars, now) -> list[Idea]:
    return [i for i in simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], PARAMS, now=now)
            if i.contract["option_type"] == "CE"]


def test_approaching_reversal_through_the_other_level_ends_the_notice_and_says_so():
    bars = path({"09:15": 97.0, "10:00": 99.5, "11:00": 89.0})         # previous-day low 90
    (idea,) = ce_ideas(bars, at("11:30"))
    end = idea.events[-1]
    assert idea.status == "EXPIRED" and end.type == "IDEA_EXPIRED"     # old: APPROACHING until 15:00
    assert end.at == at("11:01")                                       # first close below 90, before the away rule
    assert end.detail["reason"] == "Reversed: price closed below the previous-day low 90.00, so this notice no longer applies"
    from orchestrator.ideas.messages import render
    assert "Reversed: price closed below the previous-day low 90.00" in render(idea, end)


def test_approaching_index_notice_claims_no_volume():
    from orchestrator.ideas.messages import render
    bars = path({"09:15": 97.0, "10:00": 99.5}, end="10:10")
    (idea,) = ce_ideas(bars, at("10:11"))
    idea.symbol = "NIFTY"
    text = render(idea, idea.events[0])
    assert "rising volume" not in text and "volume not checked" in text      # old: "rising volume (0.5x)" on NIFTY


# ── T-1430: the stricter detection, for notices not yet stored only ────────────────────────────────────────────

def old_rule(monkeypatch):
    """The detection before T-1430 (first window within distance with the volume), as the live store recorded it."""
    from orchestrator.ideas import staged
    monkeypatch.setattr(staged, "find_approaching", lambda prev, bars, side, rule, params, symbol="", stored_at=None:
                        staged._approach_scan(prev, bars, side, rule, params, symbol, strict=False))


@pytest.fixture
def store(tmp_path, monkeypatch):
    from orchestrator import aiad_validation
    from orchestrator.ideas.store import IdeaStore
    monkeypatch.setattr(aiad_validation, "submit_idea", lambda *a, **k: None)
    live = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    live.initialize()
    return live


def ce_with(bars, now, stored) -> Idea:
    (idea,) = [i for i in simulate_staged("X", PREV, bars, CONTRACTS, lambda c: [], PARAMS, now=now,
                                          stored_approaching=stored) if i.contract["option_type"] == "CE"]
    return idea


def test_approaching_after_a_rejected_touch_of_the_level_is_no_notice():
    bars = path({"09:15": 97.0, "10:00": 99.5})
    bars[1] = Bar(bars[1].ts, 99.0, 100.1, 98.9, 99.0, 1000)          # 09:16 trades through 100, closes back below
    assert ce_ideas(bars, at("11:30")) == []                           # old: APPROACHING at 10:05


def test_approaching_on_a_price_moving_away_is_no_notice():
    bars = path({"09:15": 99.9, "10:00": 99.5})                        # within 0.25 ATR but falling from 99.9
    assert ce_ideas(bars, at("11:30")) == []                           # old: APPROACHING at 10:05


def test_approaching_a_later_window_toward_the_level_still_gives_a_notice():
    bars = path({"09:15": 99.9, "10:00": 99.5, "10:16": 99.7}, surge="10:15")
    (idea,) = ce_ideas(bars, at("11:30"))
    assert idea.events[0].type == "APPROACHING" and idea.events[0].at == at("10:20")   # 99.7 vs 99.5 a window before


def test_approaching_pe_mirror_rules():
    from orchestrator.ideas.staged import find_approaching
    falling = path({"09:15": 92.0, "10:00": 90.5})                     # previous-day low 90, nearing it from above
    assert find_approaching(PREV, falling, "PE", RULE, PARAMS, "X")[0] == at("10:05")
    rising = path({"09:15": 90.1, "10:00": 90.5})                      # within 0.25 ATR but moving up, away from 90
    assert find_approaching(PREV, rising, "PE", RULE, PARAMS, "X") is None
    touched = path({"09:15": 92.0, "10:00": 90.5})
    touched[1] = Bar(touched[1].ts, 91.0, 91.1, 89.9, 91.0, 1000)      # traded through 90 and pushed back up
    assert find_approaching(PREV, touched, "PE", RULE, PARAMS, "X") is None


def test_nifty_23_oct_path_raises_no_ce_notice(monkeypatch):
    """Live 23 Oct NIFTY (simulated replica): previous-day high 22,785; 09:16 high 22,787.25, rejected; the price
    then fell to 22,713 by 09:30 (0.20 ATR short with ATR 360) and lower. An index has no volume test."""
    from orchestrator.ideas.staged import _approach_scan, find_approaching
    from orchestrator.tests.test_ideas_engine import ctx
    prev = ctx(session=date(2026, 9, 29), high=22785.0, low=22600.0, close=22700.0, atr=360.0)
    closes = {"09:15": 22760.0, "09:16": 22770.0, "09:20": 22745.0, "09:25": 22730.0, "09:29": 22713.0,
              "09:45": 22690.0, "10:30": 22650.0}
    bars = [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in path(closes, end="11:29")]   # no index volume
    bars[1] = Bar(bars[1].ts, 22762.0, 22787.25, 22755.0, 22770.0, 0)
    assert _approach_scan(prev, bars, "CE", RULE, PARAMS, "NIFTY 50", strict=False) is not None   # old: a notice
    assert find_approaching(prev, bars, "CE", RULE, PARAMS, "NIFTY 50") is None
    nifty = [Contract(f"NIFTY26OCT{k}CE", k, "NIFTY", date(2026, 10, 6), float(k), "CE", 75)
             for k in range(22500, 23100, 50)]

    def ce_notices():
        ideas = simulate_staged("NIFTY 50", prev, bars, nifty, lambda c: [], PARAMS, now=at("11:30"),
                                stored_approaching={})
        return [i for i in ideas if i.contract["option_type"] == "CE"]
    assert ce_notices() == []
    old_rule(monkeypatch)
    assert [e.type for i in ce_notices() for e in i.events][:1] == ["APPROACHING"]      # old: the 23 Oct notice


def broken(end: str = "11:29") -> list[Bar]:
    """Old-rule notice at 10:05 on a falling price, then a break above 100 from 10:30 (WATCHLIST)."""
    return path({"09:15": 99.9, "10:00": 99.5, "10:30": 100.5}, end=end)


def test_approaching_rederiving_a_stored_idea_keeps_its_event_ids(store, monkeypatch):
    """Live 23 Oct 13:27: a stricter detection dropped the stored APPROACHING of ideas that went on to an entry, shifted
    their positional event ids and failed every fast-pass save. A notice already stored is re-derived as stored."""
    from orchestrator.ideas import backtest_gate
    screen = backtest_gate.Screen(False, {})
    with monkeypatch.context() as old:                                # stored before the deploy, by the old rule
        old_rule(old)
        (before,) = ce_ideas(broken("10:59"), at("11:00"))
    store.save_ideas([before], None, screen, at("11:00"))
    assert [e.type for e in before.events] == ["APPROACHING", "WATCHLIST"]
    times = store.staged_approaching(DAY.isoformat())
    assert times == {before.idea_id: at("10:05")}
    assert ce_ideas(broken(), at("11:30"))[0].events[0].type == "WATCHLIST"   # unaware: the shift that broke live
    again = ce_with(broken(), at("11:30"), times)
    assert [e.event_id for e in again.events] == [e.event_id for e in before.events]
    assert again.events[0].at == at("10:05") and again.events[0].detail == before.events[0].detail
    store.save_ideas([again], None, screen, at("11:30"))
    assert store.last_save["conflicts"] == [] and store.idea(before.idea_id)["status"] != "WITHDRAWN"


def test_approaching_stored_idea_without_a_notice_never_gains_one(store):
    from orchestrator.ideas import backtest_gate
    (first,) = ce_ideas(broken(), at("11:30"))                         # new rule: WATCHLIST only
    assert first.events[0].type == "WATCHLIST"
    store.save_ideas([first], None, backtest_gate.Screen(False, {}), at("11:30"))
    times = store.staged_approaching(DAY.isoformat())
    assert times == {first.idea_id: None}
    assert [e.event_id for e in ce_with(broken(), at("11:31"), times).events] == [e.event_id for e in first.events]


def test_approaching_new_notice_is_rederived_at_its_own_time():
    bars = path({"09:15": 99.9, "10:00": 99.5, "10:16": 99.7}, surge="10:15")
    (new,) = ce_ideas(bars, at("11:30"))
    again = ce_with(bars, at("11:31"), {new.idea_id: new.events[0].at})
    assert again.events[0].at == at("10:20") and again.events[0].event_id == new.events[0].event_id
