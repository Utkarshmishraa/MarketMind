"""T-3513 (whole-app review 13 Nov 2026): the options lane's "3 of 4" counted the breakout vote, which is true by
construction for a list / index row (its trigger IS the crossing of the watch level), so the card claimed three
confirmations where only two were independent. Now a reading that is the trigger itself is not counted: the bar drops by
one (the same rows pass: no replay evidence picks a replacement measure yet) and the words say "2 of 3 independent".
Mocked component readings, the live config's rule; fails on the code before T-3513 ("3 of 4 agree").
"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from ideas.clock import IST
from ideas.ideas.option_lane import qualify
from shared.contracts.ideas_params import load_params

AT = datetime(2026, 11, 6, 10, 15, tzinfo=IST)


def _cfg(**over) -> dict:
    block = {**load_params()["option_lane"]["qualification"], "by_regime": None,
             "components": ["adx", "breakout", "ema", "market"], "min_agree": 3, "required": [], **over}
    return qualify.settings({"option_lane": {"qualification": block}})


def _parts(adx=True, ema=True, market=False, level=True) -> dict:
    breakout = {"agree": True, "value": 1500.0, "why": "beyond the watch level", "independent": False} if level \
        else {"agree": True, "value": "previous day", "why": ""}
    return {"adx": {"agree": adx, "value": 25.0, "why": "" if adx else "below 20"},
            "supertrend": {"agree": None, "value": None, "why": "not counted"},
            "breakout": breakout,
            "ema": {"agree": ema, "value": 1.5, "why": "" if ema else "the fast average is on the other side"},
            "fisher": {"agree": None, "value": None, "why": "not counted"},
            "edge": {"agree": False, "value": "No edge yet", "why": "not graded an edge"},
            "market": {"agree": market, "value": 0.2, "why": "" if market else "moving the other way"}}


@pytest.fixture
def judged(monkeypatch):
    def run(parts, cfg=None):
        monkeypatch.setattr(qualify, "components", lambda trigger, bars, cfg, market=None, first_bar=None: parts)
        return qualify.judge(SimpleNamespace(level=1500.0, side="CE", bar_close_at=AT), [], cfg or _cfg())
    return run


def test_a_level_row_with_two_of_the_other_three_never_claims_three_confirmations(judged):
    q = judged(_parts(adx=True, ema=True, market=False))
    assert q.passed   # the same rows pass as before
    assert q.words == "Qualified: 2 of 3 independent agree (ADX 25, average); the breakout is the trigger itself"
    assert "3 of 4" not in q.words and "3 of" not in q.words
    assert q.facts["agree"] == 2 and q.facts["counted"] == ["adx", "ema", "market"]
    assert q.facts["not_counted"] == ["breakout"] and q.facts["rule"] == "2 of 3 independent"


def test_a_level_row_with_one_independent_vote_is_refused_and_says_the_bar_is_two(judged):
    q = judged(_parts(adx=True, ema=False, market=False))
    assert not q.passed
    assert q.words.startswith("Not alerted: 1 of 3 independent agree (min 2): ")
    assert q.words.endswith("; the breakout is the trigger itself")
    assert "breakout" not in q.facts["refusal"]


def test_a_strategy_row_still_counts_its_measured_breakout(judged):
    q = judged(_parts(adx=True, ema=True, market=False, level=False))
    assert q.passed and q.words == "Qualified: 3 of 4 agree (ADX 25, breakout, average)"
    assert q.facts["agree"] == 3 and "not_counted" not in q.facts and q.facts["rule"] == "3 of 4"


def test_the_short_list_ranking_is_unchanged(judged):
    level, strategy = judged(_parts(level=True)), judged(_parts(level=False))
    assert level.score == strategy.score == pytest.approx(3 + 25.0 / 1000)


def test_the_level_rows_breakout_reading_is_marked_not_independent():
    trigger = SimpleNamespace(level=1500.0, side="CE", bar_close_at=AT, spot=1510.0)
    part = qualify._breakout(trigger, [], AT, 1, _cfg())
    assert part == {"agree": True, "value": 1500.0, "why": "beyond the watch level", "independent": False}
