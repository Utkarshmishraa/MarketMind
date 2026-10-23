"""T-1428: an APPROACHING notice ends once price has moved well away from the level. Live 23 Oct 2026 NIFTY 22700 CE
was APPROACHING at 09:30 (0.20 ATR short of the previous-day high), price then fell away and the card stayed on the
Desk until the 15:00 cut-off (T-1424). It now ends (EXPIRED, plain reason) after the close has stayed more than
``entry_timing.approaching.away_atr`` x ATR short of the level for ``away_minutes`` minutes in a row.
Every bar, contract and idea here is SIMULATED; no Kite, no network, no orders. Each test fails on the code before."""
from __future__ import annotations

from datetime import timedelta

from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import Bar
from orchestrator.ideas.staged import (APPROACHING_AWAY_REASON, APPROACHING_EXPIRED_REASON, simulate_staged,
                                       staged_defaults)
from orchestrator.tests.test_staged_alerts import CONTRACTS, PREV, at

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


def test_approaching_rederiving_a_stored_idea_keeps_its_event_ids():
    """Live 23 Oct 13:27: a stricter detection dropped the stored APPROACHING of ideas that went on to an entry, shifted
    their positional event ids and failed every fast-pass save. Detection must give the same events as before."""
    bars = path({"09:15": 99.9, "10:00": 99.5})                         # falling toward... a notice the old rule raised
    (idea,) = ce_ideas(bars, at("11:30"))
    assert [e.type for e in idea.events][:1] == ["APPROACHING"]
