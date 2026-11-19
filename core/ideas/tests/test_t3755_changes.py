"""T-3755 (slice 1): the what-changed feed's detectors, ranking, dedupe, headline guard and grading, on fixture bars
and a fixed time. Information only: nothing here gates, sizes or sounds."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.changes import config as cc
from ideas.changes import detectors as D
from ideas.changes import feed as F
from ideas.changes import grading as G

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 19, 10, 0, tzinfo=IST)
CFG = cc.load()
NIFTY = {"name": "Nifty 50", "root": "NIFTY"}
RELIANCE = {"name": "Reliance Industries", "symbol": "RELIANCE"}


def bars(closes, start=T0, spread=2.0):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append({"t": start + timedelta(minutes=i), "o": prev, "h": max(prev, c) + spread / 2,
                    "l": min(prev, c) - spread / 2, "c": c})
        prev = c
    return out


HIGH = {"prev_day_high": {"value": 100.0, "break": "above", "label": "yesterday's high"}}


def candidate(tier="market", magnitude=1.0, level="x", direction=1, at=T0, subject=NIFTY, cls=D.LEVEL_BREAK):
    return {"subject": subject, "tier": tier, "class": cls, "level": level, "direction": direction,
            "magnitude": magnitude, "at": at, "headline": f"{subject['name']} moved", "facts": {}, "source": "test"}


# --- config ---------------------------------------------------------------------------------------------------------

def test_config_refuses_a_cap_that_lets_a_market_item_outrank_a_position_item(tmp_path):
    bad = tmp_path / "c.yaml"
    text = cc.CONFIG_PATH.read_text(encoding="utf-8").replace("magnitude_cap: 2.0", "magnitude_cap: 3.5")
    bad.write_text(text, encoding="utf-8")
    with pytest.raises(cc.ChangesConfigError):
        cc.load(bad)


# --- LEVEL_BREAK ----------------------------------------------------------------------------------------------------

def test_a_close_through_yesterdays_high_fires_once_on_the_crossing_bar_only():
    series = bars([98.0, 99.0, 100.5, 101.0, 101.5])
    fired = [D.level_break(NIFTY, "market", series[: i + 1], HIGH, CFG) for i in range(1, len(series))]
    assert [len(f) for f in fired] == [0, 1, 0, 0]
    item = fired[1][0]
    assert item["class"] == D.LEVEL_BREAK and item["direction"] == 1
    assert item["headline"] == "Nifty 50 broke above yesterday's high"
    assert item["facts"]["level"] == 100.0 and item["facts"]["previous_close"] == 99.0
    assert item["at"] == series[2]["t"]


def test_a_low_breaks_below_and_a_far_break_is_bigger_than_a_marginal_one():
    low = {"stop": {"value": 100.0, "break": "below", "label": "your stop"}}
    near = D.level_break(RELIANCE, "position", bars([101.0, 99.95]), low, CFG)[0]
    far = D.level_break(RELIANCE, "position", bars([101.0, 99.0]), low, CFG)[0]
    assert near["direction"] == -1 and 1.0 <= near["magnitude"] < far["magnitude"] <= CFG["tiers"]["magnitude_cap"]
    assert D.level_break(RELIANCE, "position", bars([99.0, 98.0]), low, CFG) == []   # already below: no new break


# --- RANGE_UNUSUAL ---------------------------------------------------------------------------------------------------

def test_range_fires_over_the_time_of_day_percentile_and_not_without_a_profile_or_with_a_gap():
    closes = [100.0 + i * 0.1 for i in range(14)] + [102.0]          # 15 bars, a 2 % push
    series = bars(closes, spread=0.2)
    slot = series[-1]["t"].strftime("%H:%M")
    out = D.range_unusual(NIFTY, "market", series, {slot: 1.0}, CFG)
    assert len(out) == 1 and out[0]["direction"] == 1 and out[0]["facts"]["slot"] == slot
    assert out[0]["facts"]["range_pct"] > 1.0 and "more than it usually does" in out[0]["headline"]
    assert D.range_unusual(NIFTY, "market", series, {slot: 5.0}, CFG) == []         # inside its usual range
    assert D.range_unusual(NIFTY, "market", series, {}, CFG) == []                   # no profile: no read
    gap = series[:7] + [{**b, "t": b["t"] + timedelta(minutes=5)} for b in series[7:]]
    assert D.range_unusual(NIFTY, "market", gap, {slot: 1.0}, CFG) == []             # a hole in the tape


# --- VIX, walls, position state -------------------------------------------------------------------------------------

def test_vix_jump_over_its_percentile_change():
    vix = bars([14.0] * 15 + [15.0])                                                   # +7.1 % in 15 minutes
    out = D.vix_jump({"name": "India VIX", "root": "INDIAVIX"}, vix, 5.0, CFG)
    assert len(out) == 1 and out[0]["headline"] == "India VIX jumped 7.1% in 15 minutes" and out[0]["direction"] == 1
    assert D.vix_jump({"name": "India VIX"}, vix, 8.0, CFG) == []
    assert D.vix_jump({"name": "India VIX"}, vix, None, CFG) == []


def test_oi_wall_shift_names_each_side_that_moved():
    out = D.oi_wall_shift(NIFTY, "market", {"call": 25000, "put": 24500}, {"call": 25100, "put": 24500}, T0, CFG)
    assert [(c["level"], c["direction"]) for c in out] == [("call_wall", 1)]
    assert out[0]["headline"] == "Nifty 50 option resistance wall moved from 25000 to 25100"
    assert D.oi_wall_shift(NIFTY, "market", None, {"call": 1, "put": 2}, T0, CFG) == []


def test_position_state_change_is_mirrored_once_with_the_new_state_in_its_key():
    pos = {"name": "Nifty 25000 call", "position_id": "p1"}
    [c] = D.position_state(pos, "In profit", "Near its stop", T0, CFG)
    assert c["tier"] == "position" and c["level"] == "Near its stop"
    assert D.position_state(pos, None, "Near its stop", T0, CFG) == []
    assert D.position_state(pos, "In profit", "In profit", T0, CFG) == []


# --- headline guard ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["Nifty broke T-3755 high", "LEVEL_BREAK on Nifty", "nifty_break fired", "Buy Nifty now",
                                 "Time to sell Reliance", "x" * 91, ""])
def test_headline_guard_rejects_codes_order_words_length(bad):
    with pytest.raises(F.HeadlineRejected):
        F.check_headline(bad, CFG)


def test_every_detector_headline_passes_the_guard():
    series = bars([98.0, 99.0, 100.5])
    cands = (D.level_break(NIFTY, "market", series, HIGH, CFG)
             + D.oi_wall_shift(NIFTY, "market", {"call": 1, "put": 2}, {"call": 2, "put": 1}, T0, CFG)
             + D.position_state({"name": "Reliance", "position_id": "p"}, "In profit", "Near its stop", T0, CFG))
    assert len(cands) == 4
    for c in cands:
        assert F.check_headline(c["headline"], CFG) == c["headline"] and len(c["headline"]) <= 90


# --- ranking, dedupe, pinning -----------------------------------------------------------------------------------------

def test_a_position_item_outranks_a_market_item_of_larger_magnitude():
    market = F.build_item(candidate("market", magnitude=9.0, level="a"), CFG)       # capped at 2.0
    position = F.build_item(candidate("position", magnitude=1.0, level="b", subject=RELIANCE), CFG)
    assert market["magnitude"] == 2.0 and market["score"] == 2.0 and position["score"] == 3.0
    ranked = F.rank([market, position], CFG)
    assert [i["id"] for i in ranked["pinned"]] == [position["id"], market["id"]]
    assert "Your position" in position["why_ranked"] and position["provenance"] == "LIVE"


def test_lift_counts_only_from_min_n_graded_items():
    few = {"class_key": D.LEVEL_BREAK, "n": 39, "followed": 30, "base_followed": 10, "base_n": 39, "lift": 3.0, "label": "x"}
    many = {**few, "n": 40}
    assert F.build_item(candidate(), CFG, few)["score"] == 1.0
    assert F.build_item(candidate(), CFG, many)["score"] == 3.0


def test_top_five_pinned_rest_folded_and_a_poor_record_is_folded_not_silenced():
    items = [F.build_item(candidate("watch", magnitude=1.0 + i / 10, level=f"l{i}", subject={"name": f"S{i}", "symbol": f"S{i}"}),
                          CFG) for i in range(7)]
    ranked = F.rank(items, CFG)
    assert len(ranked["pinned"]) == 5 and len(ranked["folded"]) == 2
    assert [i["magnitude"] for i in ranked["pinned"]] == [1.6, 1.5, 1.4, 1.3, 1.2]
    poor = {"class_key": D.LEVEL_BREAK, "n": 100, "followed": 10, "base_followed": 40, "base_n": 100, "lift": 0.25, "label": "x"}
    weak = F.build_item(candidate("position", level="w", subject=RELIANCE), CFG, poor)
    out = F.rank([weak] + items, CFG)
    assert weak["id"] in {i["id"] for i in out["folded"]} and weak["id"] not in {i["id"] for i in out["pinned"]}


def test_same_key_is_said_once_in_thirty_minutes_again_after_a_reversal_or_the_window():
    first = F.build_item(candidate(level="prev_day_high", direction=1, at=T0), CFG)
    again = F.build_item(candidate(level="prev_day_high", direction=1, at=T0 + timedelta(minutes=10)), CFG)
    reversed_ = F.build_item(candidate(level="prev_day_high", direction=-1, at=T0 + timedelta(minutes=12)), CFG)
    late = F.build_item(candidate(level="prev_day_high", direction=-1, at=T0 + timedelta(minutes=50)), CFG)
    other = F.build_item(candidate(level="prev_day_low", direction=1, at=T0 + timedelta(minutes=11)), CFG)
    assert F.dedupe([first], [], CFG) == [first]
    assert F.dedupe([again], [first], CFG) == []
    kept = F.dedupe([first, again, reversed_, other, late], [], CFG)
    assert {i["id"] for i in kept} == {first["id"], reversed_["id"], other["id"], late["id"]}
    assert again["id"] not in {i["id"] for i in kept}


# --- grading ----------------------------------------------------------------------------------------------------------

def test_followed_needs_a_close_beyond_the_threshold_inside_the_horizon_and_waits_for_the_full_horizon():
    series = bars([100.0] + [100.0] * 9 + [100.2, 100.6] + [100.7] * 30)               # item bar = index 9 (close 100)
    assert G.followed_at(series, 9, 1, 0.5, 30) is True                                # 100.6 is +0.6 %
    assert G.followed_at(series, 9, 1, 0.9, 30) is False
    assert G.followed_at(series, 9, -1, 0.1, 30) is False
    assert G.followed_at(series, 9, 0, 0.1, 30) is None                                # flat item: nothing to follow
    assert G.followed_at(series[:25], 9, 1, 0.5, 30) is None                           # horizon not over yet


def test_grading_reproduces_hand_counts_and_the_record_lift():
    # session: flat, then up. Item on bar 9 (up). Base minutes 0, 4, 20, 25 (two of them can follow).
    closes = [100.0] * 10 + [100.0 + 0.1 * k for k in range(1, 61)]
    series = bars(closes)
    item_at = series[9]["t"]
    grade = G.grade_item(item_at, 1, series, 0.3, [0, 4, 20, 25, 9], CFG)
    # hand count: from bar 9 (100.0) a close above 100.3 comes by bar 13 -> followed; base minute 0 (100.0): bar 4 has the
    # same 100.0, bars 11..30 climb past 100.3 -> followed; 4 -> followed; 20 (101.0): 101.3 at bar 23 -> followed;
    # 25 (101.5): 101.8 at bar 28 -> followed; 9 itself is not in its own base.
    assert grade == {"followed": True, "base_followed": 4, "base_n": 4}
    assert G.grade_item(item_at, 1, series[:20], 0.3, [0], CFG) is None                 # horizon not over: not graded
    rec = G.record(D.LEVEL_BREAK, [grade, {"followed": False, "base_followed": 1, "base_n": 4}], CFG)
    assert (rec["n"], rec["followed"], rec["base_followed"], rec["base_n"]) == (2, 1, 5, 8)
    assert rec["rate"] == 0.5 and rec["base_rate"] == 0.625 and rec["lift"] == 0.8
    assert "Followed 1 of 2 times; 62% of ordinary minutes did" in rec["label"] and "small sample" in rec["label"]
    assert G.record(D.LEVEL_BREAK, [], CFG)["label"] == F.NO_RECORD_LABEL


def test_the_package_reads_no_clock():
    from pathlib import Path
    import ideas.changes as pkg
    for path in Path(pkg.__file__).parent.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "datetime.now" not in text and "time.time" not in text and "utcnow" not in text, path.name


# --- T-3764: build-up flip, implied volatility shift, breadth turn ----------------------------------------------------

def readings(values, start=T0):
    return [{"t": start + timedelta(minutes=i), "c": v} for i, v in enumerate(values)]


def test_buildup_flip_names_both_classes_and_leans_the_way_the_new_class_does():
    [c] = D.oi_buildup_change(NIFTY, "market", "the strikes around the money", "Short build-up", "Short covering", T0, CFG)
    assert c["direction"] == 1 and c["class"] == D.OI_BUILDUP_CHANGE
    assert c["headline"] == "Nifty 50: the strikes around the money flipped from short build-up to short covering"
    assert D.oi_buildup_change(NIFTY, "market", "b", "Long build-up", "Long build-up", T0, CFG) == []
    assert D.oi_buildup_change(NIFTY, "market", "b", None, "Long build-up", T0, CFG) == []
    assert D.oi_buildup_change(NIFTY, "market", "b", "Long build-up", "Mixed", T0, CFG) == []
    assert F.check_headline(c["headline"], CFG)


def test_iv_shift_in_points_over_its_percentile_and_silent_without_a_threshold():
    series = readings([14.0] * 15 + [15.6])
    [c] = D.iv_shift(NIFTY, "market", series, 1.0, CFG)
    assert c["direction"] == 1 and c["headline"] == "Nifty 50 option volatility rose 1.6 points in 15 minutes"
    assert c["magnitude"] == 1.6 and F.check_headline(c["headline"], CFG)
    assert D.iv_shift(NIFTY, "market", series, 2.0, CFG) == [] and D.iv_shift(NIFTY, "market", series, None, CFG) == []
    [down] = D.iv_shift(NIFTY, "market", readings([16.0] * 15 + [14.0]), 1.0, CFG)
    assert down["direction"] == -1 and "fell 2.0 points" in down["headline"]


def test_breadth_turn_needs_the_new_side_held_for_the_persistence_minutes():
    held = readings([0.40] + [0.55, 0.56, 0.57, 0.58, 0.59])
    [c] = D.breadth_turn(NIFTY, "market", held, CFG)
    assert c["direction"] == 1 and 1.0 < c["magnitude"] < 2.0 and F.check_headline(c["headline"], CFG)
    assert c["headline"] == "Nifty 50: most names are now above their day average price"
    dips = readings([0.40] + [0.55, 0.56, 0.49, 0.58, 0.59])                       # went back under 50 %: not held
    assert D.breadth_turn(NIFTY, "market", dips, CFG) == []
    assert D.breadth_turn(NIFTY, "market", readings([0.60] + [0.55] * 5), CFG) == []   # already above before: no cross
    [down] = D.breadth_turn(NIFTY, "market", readings([0.62] + [0.45, 0.44, 0.43, 0.42, 0.41]), CFG)
    assert down["direction"] == -1 and down["headline"].endswith("below their day average price")
    assert D.breadth_turn(NIFTY, "market", readings([0.4, 0.55, 0.56]), CFG) == []     # too few minutes
