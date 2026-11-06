"""T-557: the target/exit study's mechanics on SIMULATED bars (no replay cache, no Kite). The study reports; it never tunes."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

from ideas.ideas.options import Contract
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar
from ideas.ideas.staged import staged_levels
from option_charges import costs_for
from option_charges import load_costs
from backtest.tools import target_exit_study as study

DAY = date(2026, 10, 9)
PARAMS = load_params()["staged"]
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
CONTRACT = Contract("AXISBANK26OCT1240CE", 1, "AXISBANK", date(2026, 10, 27), 1240.0, "CE", 625)


def at(hm: str) -> datetime:
    return datetime.combine(DAY, time.fromisoformat(hm), IST)


def path(start: str, closes: list[float]) -> list[Bar]:
    out, previous = [], closes[0]
    for i, close in enumerate(closes):
        out.append(Bar(at(start) + timedelta(minutes=i), previous, max(previous, close), min(previous, close), close, 0))
        previous = close
    return out


def cand(premium: list[Bar], stop=28.0, targets=(36.0, 39.0, 42.0), activated="10:00", entry=34.0) -> study.Candidate:
    return study.Candidate("REAL_OPTION", "AXISBANK", DAY, CONTRACT, entry, at("09:50"), at(activated), stop,
                           list(targets), 1245.0, 25.0, premium)


def test_raise_to_rr_stretches_the_ladder_and_keeps_ratios():
    # T1 0.5 R (risk 4, T1 +2): raised to 1.3 R = +5.2; T2/T3 keep their R ratios (x2.6)
    assert study.raise_to_rr(30.0, 26.0, [32.0, 34.0, 36.0], 1.3) == pytest.approx([35.2, 40.4, 45.6])
    assert study.raise_to_rr(30.0, 26.0, [36.0, 38.0, 40.0], 1.3) == [36.0, 38.0, 40.0]   # already >= 1.3 R


def test_levels_at_matches_the_live_formula_without_decay_or_scaling():
    live = staged_levels(34.0, 1245.0, CONTRACT, at("10:00"), 25.0, PARAMS)
    ours = study.levels_at(34.0, 1245.0, CONTRACT, at("10:00"), 25.0, PARAMS)
    assert live is not None and ours == (live[0], list(live[1]))


def test_theta_and_sqrt_time_only_lower_the_premium_targets():
    # the ATR-priced ladder (staged.target_atr); T-2736 made the live ladder R multiples, which theta does not move
    atr_params = {k: v for k, v in PARAMS.items() if k != "targets_r"}
    base = study.levels_at(34.0, 1245.0, CONTRACT, at("10:00"), 25.0, atr_params)
    decayed = study.levels_at(34.0, 1245.0, CONTRACT, at("10:00"), 25.0, atr_params, decay_minutes=2 * 1440)
    scaled = study.levels_at(34.0, 1245.0, CONTRACT, at("10:00"), 25.0, atr_params, target_scale=0.5)
    assert all(d <= b for d, b in zip(decayed[1], base[1])) and decayed[1][2] < base[1][2]
    assert all(s < b for s, b in zip(scaled[1], base[1])) and scaled[0] == base[0]


def test_variant_levels_cutoff_and_reward_risk_skip():
    c = cand(path("10:01", [34, 35]), activated="13:00")
    assert study.variant_levels(c, {"cutoff": "12:30"}, PARAMS) == "after cut-off"
    assert study.variant_levels(c, {"cutoff": "14:45"}, PARAMS) == (28.0, [36.0, 39.0, 42.0])
    # T1 = 2/6 = 0.33 R < 1.3 R
    assert study.variant_levels(c, {"rr": ("skip", 1.3)}, PARAMS) == "reward:risk below floor"


def test_exit_window_skips_the_activation_bar_and_stops_at_the_session_exit():
    bars = path("09:59", [34] * 400)
    window = study.exit_window(bars, at("10:00"), DAY)
    assert window[0].ts == at("10:00") and window[-1].ts + timedelta(minutes=1) == at("15:15")


def test_t1_then_back_to_entry_pays_zero_live_but_books_t1_with_the_other_rules():
    # premium 34 -> 36.5 (T1 36) -> back to 33 (below cost, above stop 28), then flat to the exit
    premium = path("10:00", [34, 35, 36.5, 35, 34, 33] + [33] * 20)
    c = cand(premium, targets=(36.0, 39.0, 42.0))
    live = study.simulate(c, 28.0, [36.0, 39.0, 42.0], "live", PARAMS)
    assert live["t1_first"] and live["legs"] == [(1.0, 34.0)] and live["reason"] == "TRAILING_STOP_HIT"
    half = study.simulate(c, 28.0, [36.0, 39.0, 42.0], "half_t1", PARAMS)
    assert half["legs"] == [(0.5, 36.0), (0.5, 34.0)]
    first = study.simulate(c, 28.0, [36.0, 39.0, 42.0], "all_t1", PARAMS)
    assert first["legs"] == [(1.0, 36.0)] and first["reason"] == "TARGET_1_HIT"
    hold = study.simulate(c, 28.0, [36.0, 39.0, 42.0], "hold", PARAMS)
    assert hold["legs"] == [(1.0, 33.0)] and hold["reason"] == "SESSION_EXIT" and not hold["final_target"]


def test_stop_first_on_a_bar_touching_both():
    premium = [Bar(at("10:00"), 34, 37, 27, 30, 0)]
    c = cand(premium)
    got = study.simulate(c, 28.0, [36.0, 39.0, 42.0], "all_t1", PARAMS)
    assert got["stop_first"] and not got["t1_first"] and got["legs"] == [(1.0, 28.0)]


def test_split_exit_costs_one_buy_and_two_sell_orders_per_two_lots():
    gross, cost, net = study.net_per_lot(34.0, [(0.5, 36.0), (0.5, 34.0)], 625, COSTS)
    assert gross == pytest.approx(0.5 * 2 * 625)
    two_trips = costs_for(34.0, 36.0, 625, 1, COSTS)["total"] + costs_for(34.0, 34.0, 625, 1, COSTS)["total"]
    assert cost == pytest.approx((two_trips - 20 * 1.18) / 2, abs=0.01)
    single = study.net_per_lot(34.0, [(1.0, 36.0)], 625, COSTS)
    assert single[1] == costs_for(34.0, 36.0, 625, 1, COSTS)["total"] and net == pytest.approx(gross - cost)


def test_statistics_helpers():
    assert study.max_drawdown([100, -50, -80, 40, -200, 500]) == -290
    assert study.wilson(0, 0) is None
    rows = [{"session": f"2026-09-{d:02d}", "net": v} for d, v in zip(range(1, 11), [10, -5, 3, 8, -2, 4, 6, -1, 2, 5])]
    low, high = study.session_bootstrap(rows)
    assert low < 3.0 < high


def test_every_variant_is_evaluated_on_the_same_candidates():
    premium = path("10:00", [34, 35, 36.5, 37, 39.5, 40, 38] + [38] * 10)
    out = study.evaluate([cand(premium)], PARAMS, COSTS)
    assert set(out) == set(study.VARIANTS)
    assert out["B0 baseline (live rules)"]["rows"][0]["t1_first"]
    assert out["C1 skip if T1 < 1.3R"]["skipped"] == {"reward:risk below floor": 1}


def test_candidates_round_trip_through_streamed_json_lines(tmp_path):
    import gzip
    import json
    c = cand(path("10:00", [34, 35, 36.5]))
    target = tmp_path / "cand.jsonl.gz"
    with gzip.open(target, "wt", encoding="utf-8") as handle:
        handle.write(json.dumps(c.to_json()) + "\n")
    back = list(study.iter_candidates(target))
    assert len(back) == 1 and back[0].premium == [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in c.premium]
    assert back[0].contract == CONTRACT and back[0].targets == c.targets
    info = study.scan(target)
    assert info == {"layer": "REAL_OPTION", "sessions": ["2026-10-09"], "symbols": ["AXISBANK"], "n": 1}


def test_split_never_holds_out_a_calibration_session():
    sessions = ["2026-09-24", "2026-09-25", "2026-09-28", "2026-09-29", "2026-09-30", "2026-10-01", "2026-10-05",
                "2026-10-06"]
    dev, hold = study.split_for(sessions)
    assert hold == ["2026-10-05", "2026-10-06"] and "2026-10-01" in dev


def test_the_session_the_variants_were_designed_from_is_never_held_out():
    sessions = ["2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08", "2026-10-09", "2026-10-12",
                "2026-10-13"]
    dev, hold = study.split_for(sessions)
    assert "2026-10-09" in dev and hold == ["2026-10-12", "2026-10-13"]


# ── T-596 (D-19): the underlying-only label ──────────────────────────────────────────────────────────────────────

def ucand(option_type: str, spot_path: list[float], invalidation: float, activated="10:00") -> study.Candidate:
    contract = Contract(f"X26OCT100{option_type}", 1, "AXISBANK", date(2026, 10, 27), 1240.0, option_type, 625)
    return study.Candidate("MODELLED", "AXISBANK", DAY, contract, 34.0, at("09:50"), at(activated), 28.0,
                           [36.0, 39.0, 42.0], spot_path[0], 25.0, path("10:00", [34.0] * len(spot_path)),
                           invalidation, path("10:00", spot_path))


def test_no_skill_rate_is_the_61_percent_random_walk_baseline():
    assert study.no_skill_rate(100.0, 100.0 - 0.44, 100.28) == pytest.approx(0.611, abs=0.001)
    assert study.no_skill_rate(100.0, 99.0, 99.5) == 1.0          # T1 already behind the entry


def test_underlying_levels_use_the_idea_spot_for_today_and_the_activation_spot_when_repriced():
    # CE: IDEA spot = invalidation + 0.44 ATR = 1000 + 11 = 1011; activation spot 1015
    c = ucand("CE", [1015.0, 1016.0], invalidation=1000.0)
    entry, stop, targets = study.underlying_levels(c, {}, PARAMS)
    assert (entry, stop) == (1015.0, 1000.0)
    assert targets == pytest.approx([1011 + m * 25 for m in PARAMS["target_atr"]])
    entry, stop, targets = study.underlying_levels(c, {"pricing": "activation"}, PARAMS)
    assert stop == pytest.approx(1015 - 11) and targets[0] == pytest.approx(1015 + PARAMS["target_atr"][0] * 25)


def test_a_pe_idea_is_mirrored_so_a_falling_underlying_hits_its_targets():
    # PE: invalidation above; IDEA spot = 1030 - 11 = 1019; entry 1015; mirrored stop = 2*1015 - 1030 = 1000
    c = ucand("PE", [1015.0, 1012.0, 1005.0, 1000.0, 990.0], invalidation=1030.0)
    entry, stop, targets = study.underlying_levels(c, {"manage": "all_t1"}, PARAMS)
    assert stop == pytest.approx(1000.0) and targets[0] == pytest.approx(2 * 1015 - (1019 - PARAMS["target_atr"][0] * 25))
    row = study.underlying_row(c, entry, stop, targets, {"manage": "all_t1"}, PARAMS, COSTS)
    assert row["t1_first"] and not row["stop_first"]
    assert row["gross"] == pytest.approx((targets[0] - entry) / (entry - stop), abs=1e-3)
    assert 0 < row["cost"] < 0.1 and row["net"] == pytest.approx(row["gross"] - row["cost"], abs=1e-3)
    assert row["base"] == pytest.approx(study.no_skill_rate(entry, stop, targets[0]))


def test_underlying_stop_first_and_family_labels():
    c = ucand("CE", [1015.0, 1008.0, 999.0, 1030.0], invalidation=1000.0)
    row = study.underlying_row(c, *study.underlying_levels(c, {}, PARAMS), {}, PARAMS, COSTS)
    assert row["stop_first"] and row["gross"] == pytest.approx(-1.0)
    assert study.family(c) == "STOCK_CE"
    nifty = replace(c, contract=Contract("N", 1, "NIFTY", date(2026, 10, 13), 22600.0, "PE", 75))
    assert study.family(nifty) == "NIFTY"
    assert study.family(replace(nifty, session=date(2024, 11, 19))) == "NIFTY_PRE_2024-11-20"


def test_evaluate_scores_premium_and_underlying_and_the_streaming_summary_matches():
    c = ucand("CE", [1015.0 + i for i in range(20)], invalidation=1000.0)
    out = study.evaluate([c], PARAMS, COSTS)
    assert len(out["B0 baseline (live rules)"]["u_rows"]) == 1 and len(out["B0 baseline (live rules)"]["rows"]) == 1
    sink = study.Summaries(["2026-10-09"], [])
    study.evaluate([c], PARAMS, COSTS, sink=sink)
    res = sink.results()
    u = res["UNDERLYING"]["B0 baseline (live rules)"]["STOCK_CE"]["development"]
    assert u["n"] == 1 and "no_skill" in u and u["beats_point"] in (True, False)
    assert res["PREMIUM"]["B0 baseline (live rules)"]["TIME 09:15-10:30"]["development"]["n"] == 1


def test_timed_no_skill_rate_tends_to_the_closed_form_and_is_smaller_with_little_time():
    long_run = study.no_skill_rate_timed(100.0, 99.56, 100.28, var_per_minute=0.01, minutes=1e6)
    assert long_run == pytest.approx(0.611, abs=0.001)
    short = study.no_skill_rate_timed(100.0, 99.56, 100.28, var_per_minute=0.0001, minutes=30)
    assert 0.0 <= short < 0.2
    # symmetric barriers: P(up first in time t) == P(down first in time t) <= 0.5
    up = study.no_skill_rate_timed(100.0, 99.0, 101.0, 0.01, 60)
    assert 0 < up < 0.5 and study.no_skill_rate_timed(100.0, 99.0, 101.0, 0.01, 1e7) == pytest.approx(0.5, abs=1e-3)
    assert study.minute_variance(path("10:00", [100, 101, 100, 102])) == pytest.approx((1 + 1 + 4) / 3)


def test_t858_variants_raise_t1_to_one_r_and_keep_the_preregistered_order():
    """T-858 (16 Oct live: T1 at a median 0.74 R): V2 raises T1 to at least 1 R, V4 adds half booked at T1; both come
    after the 9 Oct set, so its order (and every earlier comparison) is unchanged."""
    names = list(study.VARIANTS)
    assert names[-2:] == ["V2 raise T1 to 1.0R", "V4 V2 + D4"] and names[0] == "B0 baseline (live rules)"
    c = cand(path("10:01", [34, 35]))            # risk 6, T1 +2 = 0.33 R
    stop, targets = study.variant_levels(c, study.VARIANTS["V2 raise T1 to 1.0R"], PARAMS)
    assert stop == 28.0 and targets[0] == pytest.approx(40.0)   # T1 = entry + 1 R
    assert study.VARIANTS["V4 V2 + D4"] == {"rr": ("raise", 1.0), "manage": "half_t1"}
