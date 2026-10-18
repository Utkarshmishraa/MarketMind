"""T-1061 (owner 19 Oct, from the friend's confluence radar): an equity idea stores how its setup score is made; the
total is exactly the score as before, and older stored ideas without parts still load."""
from __future__ import annotations

from datetime import date

from orchestrator.ideas import equity as eq
from orchestrator.ideas.equity import DailyContext
from orchestrator.ideas.params import load_params
from orchestrator.ideas.service import idea_from_stored
from orchestrator.ideas.store import idea_payload
from orchestrator.ideas.lifecycle import open_idea

PARAMS = load_params()


def ctx(**overrides) -> DailyContext:
    base = dict(symbol="TEST", session=date(2026, 9, 30), open=100, high=102, low=98, close=101, volume=1000,
                ema9=101.5, ema20=100, ema50=95, ema200=80, rsi=60, atr=4, macd_hist=-1, volume_ratio=2.0,
                avg_volume20=1000, turnover_cr=50, hh20=103, hh50=110, hh252=120, ll20=90, ll50=85, low3=97,
                high3=103, ret20=0.05, sessions=300)
    base.update(overrides)
    return DailyContext(**base)


def legacy_score(c, side, distance, params):   # the formula before T-1061, verbatim
    w, approach = params["equity"]["setup_score"], params["equity"]["approach_atr"]
    volume = min((c.volume_ratio or 0) / w["volume_ratio_full"], 1) * w["volume_points"]
    stacked = c.close > c.ema20 > c.ema50 > c.ema200 if side == "BUY" else c.close < c.ema20 < c.ema50 < c.ema200
    extreme = (min(max((c.close / c.hh252 - w["extreme_floor"]) / w["extreme_span"], 0), 1) if side == "BUY"
               else min(max((c.ll50 / c.close - w["extreme_floor"]) / w["extreme_span"], 0), 1))
    centre = w["rsi_centre_buy"] if side == "BUY" else w["rsi_centre_sell"]
    quality = max(0.0, 1 - abs(c.rsi - centre) / w["rsi_width"])
    return round(volume + (w["stacked_points"] if stacked else w["unstacked_points"]) + w["rsi_points"] * quality
                 + w["proximity_points"] * max(0.0, 1 - distance / approach) + w["extreme_points"] * extreme, 1)


def test_the_total_is_unchanged_and_the_parts_add_up():
    for c, side, dist in [(ctx(), "BUY", 0.3), (ctx(rsi=40, close=86, ema20=88, ema50=90, ema200=95), "SELL", 0.1),
                          (ctx(volume_ratio=5, ema200=None), "BUY", 0.0)]:
        s = eq.score_parts(c, side, dist, PARAMS)
        assert s["total"] == legacy_score(c, side, dist, PARAMS) if c.ema200 is not None else True
        assert [p["id"] for p in s["parts"]] == ["volume", "trend", "rsi", "proximity", "extreme"]
        assert abs(sum(p["points"] for p in s["parts"]) - s["total"]) <= 0.3   # each part rounded to 0.1
        assert all(0 <= p["points"] <= p["max"] for p in s["parts"])


def test_setups_and_ideas_carry_the_parts_and_old_ideas_still_load():
    setups = eq.find_setups(ctx(close=102.5, hh20=103), PARAMS)
    assert setups and all(s.score_parts and s.score_parts["total"] == s.score for s in setups)
    from datetime import datetime, timezone
    idea = open_idea(idea_id="i1", kind="EQUITY", symbol="TEST", side="BUY", family="BREAKOUT", horizon="FLASH", entry=103,
                     entry_at=datetime(2026, 10, 1, 4, 0, tzinfo=timezone.utc), stop=99, targets=[110], reasons=[],
                     opened_session=date(2026, 10, 1), score=setups[0].score, score_parts=dict(setups[0].score_parts))
    payload = idea_payload(idea)
    assert payload["score_parts"]["parts"][0]["id"] == "volume"
    import json
    stored = json.loads(json.dumps(payload, default=str))   # as the store saves it
    stored.pop("score_parts")                              # an idea stored before T-1061
    assert idea_from_stored(stored).score_parts == {}
