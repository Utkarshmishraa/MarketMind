"""T-3299 MM-MVP-003/012/013/014/015 (owner 11 Nov 2026): the scenario registry, the regime state and each scenario's
initial qualification. Fixed bars, a fixed clock and a fixed trend reading (``trend_override``); every price is
SIMULATED. Fails on the code before T-3299 (no scenarios package: no registry, no regime states, no rules).

* the registry: one config source, every entry with id, version, config hash, enabled flag and maturity; the new ones
  experimental and switched off; B1 / R the live router's rules; an invalid entry makes only itself unavailable; the hash
  follows the effective settings (also a value the entry inherits from the lane); T1 governs the transitions;
* the environment: settled, bullish / bearish transition, uncertain and unknown, each with evidence, previous state and
  reason;
* every rule: a positive case and the negatives (trigger not seen, a filter failing, too few candles), on closed candles.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

import shared.session
from ideas.ideas.option_lane import qualify
from ideas.ideas.option_lane.scenarios import evaluate, regime_state, registry, rules
from ideas.ideas.option_lane.scenarios.view import View
from shared.contracts.ideas_params import load_params
from ideas.tests.lane_baseline import baseline_only
from shared.contracts.bar import Bar

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
UP = {"adx": 30.0, "plus_di": 30.0, "minus_di": 10.0, "ema_gap": 5.0, "market_move": 0.4}
DOWN = {"adx": 30.0, "plus_di": 10.0, "minus_di": 30.0, "ema_gap": -5.0, "market_move": -0.4}
FLAT = {"adx": 15.0, "plus_di": 18.0, "minus_di": 17.0, "ema_gap": 1.0, "market_move": 0.0}


def _book():
    return registry.load(load_params())


def _settings(sid: str, **over) -> dict:
    s = copy.deepcopy(_book().scenarios[sid].settings)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(s.get(key), dict):
            s[key].update(value)
        else:
            s[key] = value
    return s


def _scenario(sid: str, **over) -> registry.Scenario:
    base = _book().scenarios[sid]
    return registry.Scenario(sid, base.name, base.engine, True, base.maturity, base.version, _settings(sid, **over),
                             base.config_hash)


def _minutes(candles: list[tuple], volume: float = 0.0, step: int = 5) -> list[Bar]:
    """1-minute bars that fold into ``candles`` (open, high, low, close) of ``step`` minutes from the open."""
    out = []
    for i, (o, h, l, c) in enumerate(candles):
        start = OPENED + timedelta(minutes=step * i)
        path = [(o, o, o, o), (o, h, o, h), (h, h, l, l), (l, max(l, c), l, c)] + [(c, c, c, c)] * (step - 4)
        for k, (bo, bh, bl, bc) in enumerate(path):
            out.append(Bar(start + timedelta(minutes=k), bo, max(bo, bh, bc), min(bo, bl, bc), bc, volume))
    return out


def _view(candles: list[tuple], trend: dict, volume: float = 0.0, step: int = 5) -> View:
    at = OPENED + timedelta(minutes=step * len(candles), seconds=2)
    bars = _minutes(candles, volume, step)
    return View("NIFTY", at, DAY, OPENED, bars, bars, None, None, trend)


def _judge(sid: str, candles, trend, side: str, **over) -> evaluate.Outcome:
    return evaluate.judge(_scenario(sid, **over), _view(candles, trend), side)


def _names(o: evaluate.Outcome) -> dict:
    return {c["name"]: c["passed"] for group in ("trigger", "filters", "confirmations")
            for c in o.conditions.get(group, [])}


def _run(o0: float, step: float, n: int, wick: float = 5.0) -> list[tuple]:
    out, price = [], o0
    for _ in range(n):
        c = price + step
        out.append((price, max(price, c) + wick, min(price, c) - wick, c))
        price = c
    return out


# ------------------------------------------------------------------------------------------------------- the registry
def test_every_scenario_is_registered_with_id_version_hash_enabled_and_maturity():
    book = _book()
    assert set(book.scenarios) == {"B1", "R", "D", "B2", "B3", "S1", "S2A", "S2B", "S3", "R1", "R2", "R3", "T1"}
    for s in book.scenarios.values():
        assert s.available, s.problem
        assert s.version >= 1 and len(s.config_hash) == 12 and s.maturity in registry.MATURITIES
    new = [s for sid, s in book.scenarios.items() if sid not in ("B1", "R")]
    owner_on = {"D", "S1", "S2A", "S3"}   # owner 16 Nov 2026: the downtrend rule and the put scenarios switched on
    assert all(s.enabled is (s.scenario_id in owner_on) and s.maturity == "experimental" for s in new)
    assert [s.scenario_id for s in book.rules()] == ["S1", "S3", "S2A"] and book.unavailable() == []
    assert book.baseline_for("uptrend").scenario_id == "B1" and book.baseline_for("sideways").scenario_id == "R"
    # owner 16 Nov 2026: a downtrend is D's (was vetoed); an unknown regime still has none
    assert book.baseline_for("downtrend").scenario_id == "D" and book.baseline_for("unknown") is None
    assert book.baseline["matches"] and book.baseline["config_hash"] == "dc3abee58990"
    assert book.scenarios["R2"].label == "EXPERIMENTAL" and book.scenarios["B1"].label == ""


def test_a_rule_scenario_reads_the_lanes_own_limits_and_its_hash_follows_every_value():
    p = load_params()
    r2 = registry.load(p).scenarios["R2"]
    assert r2.settings["liquidity"]["min_oi_lots"] == p["option_lane"]["min_oi_lots"]          # inherited, not copied
    assert r2.settings["exits"]["targets_r"] == p["options"]["targets_r"]
    assert r2.settings["contract"]["min_sessions_to_expiry"] == p["options"]["min_sessions_to_expiry"]
    assert registry.load(p).scenarios["S2A"].settings["exits"]["targets_r"] == [1.0]           # its own
    changed = copy.deepcopy(p)
    changed["option_lane"]["min_oi_lots"] = 200
    assert registry.load(changed).scenarios["R2"].config_hash != r2.config_hash
    changed = copy.deepcopy(p)
    changed["option_lane"]["scenarios"]["entries"]["R2"]["qualification"]["ce"]["max_width_pct"] = 0.5
    after = registry.load(changed).scenarios
    assert after["R2"].config_hash != r2.config_hash and after["R1"].config_hash == registry.load(p).scenarios["R1"].config_hash


def test_an_invalid_entry_is_unavailable_alone_and_an_invalid_block_raises():
    p = baseline_only(load_params())
    bad = copy.deepcopy(p)
    entries = bad["option_lane"]["scenarios"]["entries"]
    entries["R2"]["enabled"] = True
    del entries["R2"]["qualification"]["ce"]["max_width_pct"]              # no code default fills it in
    entries["R1"]["enabled"] = True
    book = registry.load(bad)
    assert not book.scenarios["R2"].available and "max_width_pct" in book.scenarios["R2"].problem
    assert [s.scenario_id for s in book.unavailable()] == ["R2"] and [s.scenario_id for s in book.rules()] == ["R1"]
    for mutate in (lambda b: b.pop("baseline"), lambda b: b["baseline"]["mapping"].pop("downtrend"),
                   lambda b: b["regime_states"].update(lookback_bars=0),
                   lambda b: b["baseline"]["mapping"].update(uptrend="R")):
        broken = copy.deepcopy(p)
        mutate(broken["option_lane"]["scenarios"])
        with pytest.raises(registry.ScenarioConfigError):
            registry.load(broken)
    absent = copy.deepcopy(p)
    absent["option_lane"].pop("scenarios")
    assert registry.load(absent) is None
    mirrored = copy.deepcopy(p)
    mirrored["option_lane"]["scenarios"]["entries"]["S1"]["sides"] = ["CE"]   # a bearish rule is never mirrored to CE
    assert not registry.load(mirrored).scenarios["S1"].available


def test_t1_lets_only_its_listed_scenarios_run_in_a_transition_and_nothing_when_uncertain():
    p = copy.deepcopy(load_params())
    book = registry.load(p)
    b3, r1 = _scenario("B3"), _scenario("R1")
    assert book.allowed(b3, "uptrend")[0] and not book.allowed(r1, "uptrend")[0]
    ok, why, policy = book.allowed(b3, "bullish_transition")
    assert not ok and "T1" in why and policy is None                      # T1 off: transitions run nothing
    p["option_lane"]["scenarios"]["entries"]["T1"]["enabled"] = True
    book = registry.load(p)
    assert book.allowed(b3, "bullish_transition")[0] and book.allowed(b3, "bullish_transition")[2].scenario_id == "T1"
    assert not book.allowed(b3, "bearish_transition")[0]
    assert not book.allowed(b3, "uncertain")[0]


# ------------------------------------------------------------------------------------------------- the environment
def _scripted(monkeypatch, labels: list[str]):
    """qualify.regime_of answering ``labels[k]`` for the read k 5-minute closes back."""
    at0 = OPENED + timedelta(minutes=120, seconds=2)

    def regime_of(five, at, bars):
        k = round((at0 - at).total_seconds() / 300)
        label = labels[k]
        return label, ({"label": label} if label != "unknown" else {"why": "fewer than 260 closed NIFTY 5-minute bars"})
    monkeypatch.setattr(qualify, "regime_of", regime_of)
    return at0


@pytest.mark.parametrize("labels, state, previous", [
    (["uptrend"] * 7, "uptrend", "uptrend"),
    (["sideways"] * 7, "sideways", "sideways"),
    (["uptrend", "uptrend", "sideways", "sideways", "sideways", "sideways", "sideways"], "bullish_transition", "sideways"),
    (["sideways", "downtrend", "downtrend", "downtrend", "downtrend", "downtrend", "downtrend"],
     "bullish_transition", "downtrend"),
    (["downtrend", "sideways", "sideways", "uptrend", "uptrend", "uptrend", "uptrend"], "bearish_transition", "sideways"),
    (["uptrend", "sideways", "uptrend", "sideways", "uptrend", "uptrend", "uptrend"], "uncertain", "sideways"),
    (["uptrend", "sideways", "sideways", "uptrend", "uptrend", "uptrend", "uptrend"], "uncertain", "sideways"),
    (["unknown"] * 7, "unknown", "unknown"),
])
def test_the_environment_names_its_state_previous_state_and_reason(monkeypatch, labels, state, previous):
    at = _scripted(monkeypatch, labels)
    env = regime_state.environment([object()], at, 260, {"lookback_bars": 6, "max_changes": 2})
    assert (env.state, env.previous) == (state, previous)
    assert env.change_reason and len(env.evidence["labels"]) == 7
    assert env.evidence["labels"][0]["read_at"] == at.isoformat() and env.facts()["state"] == state


# ------------------------------------------------------------------------------------------------------ bullish rules
B2_BARS = _run(24000, 40, 6) + _run(24240, -25, 6) + [(24090, 24145, 24085, 24140)]


def test_b2_pullback_completion_after_a_recovery_close():
    o = _judge("B2", B2_BARS, UP, "CE")
    assert o.kind == evaluate.SETUP and o.invalidation == 24085.0 and o.spot == 24140.0
    assert _names(o)["recovery_close"] and _names(o)["pullback_depth"] and _names(o)["vwap"] == "skip"  # index: no VWAP
    assert o.candle_close == OPENED + timedelta(minutes=65)
    weak = _judge("B2", B2_BARS, {**UP, "adx": 12.0}, "CE")
    assert weak.kind == evaluate.NOT_QUALIFIED and _names(weak)["adx"] is False and "adx" in weak.reason
    no_turn = _judge("B2", B2_BARS[:-1] + [(24090, 24100, 24060, 24070)], UP, "CE")
    assert no_turn.kind == evaluate.NONE
    assert _judge("B2", B2_BARS[:5], UP, "CE").kind == evaluate.DATA     # too few closed candles: refused with why


def test_b3_breakout_over_a_tight_base_and_the_reversal_variant():
    base = [(24000, 24040, 23980, 24000)] * 6
    o = _judge("B3", base + [(24010, 24080, 24000, 24070)], UP, "CE")
    assert o.kind == evaluate.SETUP and o.variant == "breakout" and o.invalidation == 23980.0
    assert _judge("B3", base + [(24010, 24046, 24000, 24045)], UP, "CE").kind == evaluate.NONE
    wide = [(24000, 24200, 23900, 24000)] * 6
    assert _judge("B3", wide + [(24010, 24260, 24000, 24250)], UP, "CE", variants=["breakout"]).kind == \
        evaluate.NOT_QUALIFIED
    reversal = [(24200, 24205, 24165, 24170)] + _run(24170, -30, 3) + _run(24080, -12.5, 2) + \
        [(24055, 24070, 24050, 24060), (24060, 24085, 24055, 24080), (24080, 24095, 24075, 24090),
         (24090, 24135, 24088, 24130)]
    o = _judge("B3", reversal, UP, "CE", variants=["reversal"])
    assert o.kind == evaluate.SETUP and o.variant == "reversal" and o.invalidation == 24050.0


# ------------------------------------------------------------------------------------------------------ bearish rules
S1_BARS = [(24200, 24210, 24150, 24160), (24160, 24165, 24125, 24130), (24130, 24135, 24095, 24100),
           (24100, 24105, 24075, 24080), (24080, 24085, 24065, 24070), (24070, 24075, 24055, 24060),
           (24060, 24062, 24015, 24020)]


def test_s1_bearish_trend_day_has_its_own_conditions():
    o = _judge("S1", S1_BARS, DOWN, "PE")
    assert o.kind == evaluate.SETUP and o.invalidation == 24085.0
    names = _names(o)
    assert names["open_near_high"] and names["below_opening_range"] and names["falling_highs"]   # no bullish mirror
    assert _judge("S1", S1_BARS, UP, "PE").kind == evaluate.NOT_QUALIFIED   # DI and EMA against the side
    spiked = S1_BARS[:1] + [(24160, 24600, 24125, 24130)] + S1_BARS[2:]     # opened far under the day's high
    o = _judge("S1", spiked, DOWN, "PE")
    assert o.kind == evaluate.NOT_QUALIFIED and _names(o)["open_near_high"] is False


S2A_BARS = _run(24000, 30, 10, 10) + [(24300, 24305, 24275, 24280), (24280, 24285, 24250, 24255),
                                       (24255, 24258, 24220, 24225)]


def test_s2a_pullback_short_inside_a_bullish_market():
    o = _judge("S2A", S2A_BARS, UP, "PE")
    assert o.kind == evaluate.SETUP and o.invalidation == 24285.0
    assert _names(o)["ema_trend"] is True and _names(o)["candle_body"] is True
    crash = S2A_BARS[:-1] + [(24255, 24258, 23880, 23900)]                  # 1.7 % off the high: a reversal, not a pullback
    assert _judge("S2A", crash, UP, "PE").kind == evaluate.NOT_QUALIFIED
    assert _judge("S2A", S2A_BARS, DOWN, "PE").kind == evaluate.NOT_QUALIFIED   # not inside a bullish market


S2B_BARS = _run(24000, 30, 8) + _run(24240, -40, 4) + [(24080, 24205, 24078, 24200)]


def test_s2b_pullback_completion_reclaims_the_line():
    o = _judge("S2B", S2B_BARS, UP, "CE")
    assert o.kind == evaluate.SETUP and o.invalidation == 24075.0 and _names(o)["higher_low"]
    assert _judge("S2B", S2B_BARS[:-1] + [(24080, 24105, 24078, 24100)], UP, "CE").kind == evaluate.NONE   # under EMA


BASE = [(24000, 24040, 23980, 24000)] * 6


def test_s3_breakdown_direct_retest_and_failed_upside():
    o = _judge("S3", BASE + [(23990, 23995, 23945, 23950)], DOWN, "PE")
    assert o.kind == evaluate.SETUP and o.variant == "direct" and o.invalidation == 24010.0
    retest = BASE + [(23990, 23995, 23955, 23960), (23960, 23978, 23958, 23970), (23970, 23975, 23960, 23965),
                     (23965, 23968, 23958, 23962), (23962, 23964, 23935, 23940)]
    o = _judge("S3", retest, DOWN, "PE", variants=["retest"])
    assert o.kind == evaluate.SETUP and o.variant == "retest" and o.invalidation == 23995.0
    failed = BASE + [(24020, 24060, 24015, 24030), (24030, 24035, 24005, 24010), (24010, 24015, 23995, 24000),
                     (24000, 24008, 23995, 24005), (24005, 24008, 23985, 23990)]
    o = _judge("S3", failed, DOWN, "PE", variants=["failed_upside"])
    assert o.kind == evaluate.SETUP and o.variant == "failed_upside" and o.invalidation == 24060.0
    wide = [(24000, 24300, 23800, 24000)] * 6
    assert _judge("S3", wide + [(23990, 23995, 23700, 23750)], DOWN, "PE", variants=["direct"]).kind == \
        evaluate.NOT_QUALIFIED
    assert _judge("S3", BASE + [(23990, 23995, 23975, 23985)], DOWN, "PE", variants=["direct"]).kind == evaluate.NONE


# -------------------------------------------------------------------------------------------------------- range rules
RANGE = [(24000, 24100, 23990, 24080), (24080, 24090, 23950, 24000)] * 5 + [(24000, 24020, 23900, 24010)]


def test_r1_mean_reversion_at_each_edge_with_its_own_side_settings():
    ce = _judge("R1", RANGE + [(24010, 24012, 23910, 23930), (23930, 23965, 23925, 23960)], FLAT, "CE")
    assert ce.kind == evaluate.SETUP and ce.invalidation == 23900.0
    pe = _judge("R1", RANGE + [(24010, 24095, 24005, 24080), (24080, 24085, 24035, 24040)], FLAT, "PE")
    assert pe.kind == evaluate.SETUP and pe.invalidation == 24100.0
    trending = _judge("R1", RANGE + [(24010, 24012, 23910, 23930), (23930, 23965, 23925, 23960)],
                      {**FLAT, "adx": 25.0}, "CE")
    assert trending.kind == evaluate.NOT_QUALIFIED and _names(trending)["no_trend"] is False
    # the PE side has its own ADX limit (18): 19 still passes the CE limit (20) but not the PE one
    assert _judge("R1", RANGE + [(24010, 24095, 24005, 24080), (24080, 24085, 24035, 24040)],
                  {**FLAT, "adx": 19.0}, "PE").kind == evaluate.NOT_QUALIFIED


TIGHT = [(24000, 24030, 23980, 24000)] * 12


def test_r2_consolidation_breakout_on_the_first_window_that_holds():
    o = _judge("R2", TIGHT + [(24000, 24055, 23998, 24050)], FLAT, "CE")
    assert o.kind == evaluate.SETUP and o.variant == "15m" and o.invalidation == 24005.0
    pe = _judge("R2", TIGHT + [(24000, 24002, 23945, 23950)], FLAT, "PE")
    assert pe.kind == evaluate.SETUP and pe.variant == "15m"
    loose = [(24000, 24200, 23800, 24000)] * 12
    assert _judge("R2", loose + [(24000, 24260, 23998, 24250)], FLAT, "CE").kind == evaluate.NOT_QUALIFIED
    assert _judge("R2", TIGHT + [(24000, 24035, 23998, 24020)], FLAT, "CE").kind == evaluate.NONE


R3_BARS = [(24000, 24020, 23990, 24010), (24010, 24015, 23995, 24005), (24005, 24012, 24000, 24008),
           (24008, 24010, 23970, 23995), (23995, 24006, 23992, 24000), (24000, 24008, 23996, 24002),
           (24002, 24025, 24000, 24020)]


def test_r3_failed_breakdown_confirms_up_and_a_plain_day_sees_nothing():
    o = _judge("R3", R3_BARS, FLAT, "CE")
    assert o.kind == evaluate.SETUP and o.variant == "opening_range" and o.invalidation == 23970.0
    plain = R3_BARS[:3] + [(24008, 24010, 23995, 24000)] + R3_BARS[4:]
    assert _judge("R3", plain, FLAT, "CE").kind == evaluate.NONE


# ------------------------------------------------------------------------------------------------- isolation (015)
def test_a_failing_rule_is_unavailable_with_its_reason_and_no_research_sample_never_blocks(monkeypatch):
    def broken(view, s, side):
        raise ZeroDivisionError("bad bar")
    monkeypatch.setitem(rules.RULES, "R2", broken)
    o = _judge("R2", TIGHT, FLAT, "CE")
    assert o.kind == evaluate.UNAVAILABLE and "ZeroDivisionError" in o.reason
    monkeypatch.undo()
    ok = _judge("R1", RANGE + [(24010, 24012, 23910, 23930), (23930, 23965, 23925, 23960)], FLAT, "CE")
    assert ok.kind == evaluate.SETUP and ok.warnings == ("no research sample recorded: experimental evidence only",)


def test_closed_candles_only_a_forming_candle_changes_nothing():
    bars = _minutes(B2_BARS)
    at = OPENED + timedelta(minutes=65, seconds=2)
    forming = bars + [Bar(OPENED + timedelta(minutes=65), 24140, 30000, 100, 100, 0)]   # opened at the read: never read
    a = evaluate.judge(_scenario("B2"), View("NIFTY", at, DAY, OPENED, bars, bars, None, None, UP), "CE")
    b = evaluate.judge(_scenario("B2"), View("NIFTY", at, DAY, OPENED, forming, forming, None, None, UP), "CE")
    assert a == b and a.kind == evaluate.SETUP
