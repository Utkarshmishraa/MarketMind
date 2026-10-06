from datetime import datetime, timedelta

import pytest
import yaml

from signal_engine import validation as val
from signal_engine import variants as v
from signal_engine.bars import IST
from signal_engine.replay_report import measure_outcome
from signal_engine.types import Bar

COSTS = yaml.safe_load((val.CONFIG_DIR / "costs.yaml").read_text(encoding="utf-8"))
BLOCK = COSTS["equity_intraday"]
T0 = datetime(2026, 10, 1, 13, 0, tzinfo=IST)
CFG = v.load_variants()


def bar(i, o, h, lo, c):
    return Bar("AAA", "1m", T0 + timedelta(minutes=i), o, h, lo, c, 100, "HIST")


def flat_path(highs, lows, closes):
    return [bar(i, closes[i], highs[i], lows[i], closes[i]) for i in range(len(highs))]


def history(n5=40, rng=2.0):
    """n5 five-minute bars of history before T0 with a constant true range ``rng`` (so ATR = rng)."""
    out = []
    for i in range(n5):
        st = T0 - timedelta(minutes=5 * (n5 - i))
        for k in range(5):
            out.append(Bar("AAA", "1m", st + timedelta(minutes=k), 100, 100 + rng / 2, 100 - rng / 2, 100, 10, "HIST"))
    return out


def test_config_is_the_fixed_family():
    labs = v.variant_list(CFG)
    assert len(labs) == 7 + 6 * 2 and len({lab for lab, _, _ in labs}) == len(labs)
    assert CFG["exits"]["chandelier"]["atr_period"] == 22 and CFG["exits"]["chandelier"]["atr_mult"] == 3.0
    assert CFG["vix_regime"] == "unavailable"


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_fixed_targets_match_the_engine_outcome_measurement(side):
    s = 1 if side == "CE" else -1
    entry, stop = 100.0, 100.0 - s * 2.0
    paths = [
        ([100.5, 101.5, 104.5, 108.0], [99.5, 100.0, 101.0, 104.0], [100.2, 101.0, 104.0, 107.0]),
        ([100.5, 100.8, 100.3, 100.4], [99.5, 99.0, 98.0, 99.0], [100.1, 99.5, 99.0, 99.5]),
        ([100.4, 100.9, 101.0, 101.2], [99.8, 100.1, 100.0, 100.3], [100.2, 100.6, 100.5, 100.8]),
    ]
    for hi, lo, cl in paths:
        if side == "PE":
            hi, lo = [2 * entry - x for x in lo], [2 * entry - x for x in hi]
            cl = [2 * entry - x for x in cl]
        mins = flat_path(hi, lo, cl)
        ref = measure_outcome(side, entry, stop, mins, (1.0, 2.0, 3.0))
        for t in (1.0, 2.0, 3.0):
            got = v.simulate(side, entry, stop, mins, {"kind": "target", "r": t})
            assert got["gross_r"] == pytest.approx(ref["targets"][t]["r"])
            assert got["minutes"] == pytest.approx(ref["targets"][t]["minutes"])
        stopped = v.simulate(side, entry, stop, mins, {"kind": "time"})
        assert stopped["gross_r"] == pytest.approx(-1.0 if ref["minutes_to_stop"] is not None else ref["time_exit_mtm_r"])


def test_degenerate_and_empty_are_excluded():
    assert v.simulate("CE", 100, 100, [bar(0, 100, 101, 99, 100)], {"kind": "target", "r": 1}) is None
    assert v.simulate("CE", 100, 101, [bar(0, 100, 101, 99, 100)], {"kind": "target", "r": 1}) is None
    assert v.simulate("CE", 100, 99, [], {"kind": "target", "r": 1}) is None


def test_atr_wilder_constant_range():
    b5 = [Bar("AAA", "5m", T0 + timedelta(minutes=5 * i), 100, 101, 99, 100, 1, "HIST") for i in range(30)]
    a = v.atr_wilder(b5, 22)
    assert len(a) == 30 - 21 and all(x == pytest.approx(2.0) for x in a.values())


def test_chandelier_ratchets_up_and_exits_at_the_trail():
    hist = history()
    path = []
    px = 100.0
    for i in range(30):
        px += 1.0
        path.append(Bar("AAA", "1m", T0 + timedelta(minutes=i), px - 0.5, px, px - 0.6, px, 10, "HIST"))
    for i in range(30, 45):
        px -= 2.0
        path.append(Bar("AAA", "1m", T0 + timedelta(minutes=i), px + 2.0, px + 2.0, px, px, 10, "HIST"))
    five = v.FiveMin(hist + path, 22)
    t = v.simulate("CE", 100.0, 98.0, path, CFG["exits"]["chandelier"], five)
    assert t["outcome"] == "TRAIL" and t["gross_r"] > 3.0
    assert 100.0 < t["legs"][0][1] < max(b.h for b in path[:30])
    down = [bar(i, 100 - i * 0.5, 100 - i * 0.5, 99.0 - i * 0.5, 99.0 - i * 0.5) for i in range(10)]
    t2 = v.simulate("CE", 100.0, 98.0, down, CFG["exits"]["chandelier"], v.FiveMin(hist + down, 22))
    assert t2["outcome"] == "STOP" and t2["gross_r"] == pytest.approx(-1.0)


def test_partial_takes_half_at_1r_then_breakeven_stop():
    hist = history()
    path = [bar(0, 100, 102.5, 99.9, 102.2), bar(1, 102, 102.1, 99.0, 99.5)]
    for i in range(2, 8):
        path.append(bar(i, 99.9, 100.2, 99.95, 100.0))
    five = v.FiveMin(hist + path, 22)
    spec = CFG["exits"]["partial_trail"]
    t = v.simulate("CE", 100.0, 98.0, path, spec, five)
    assert t["legs"][0] == pytest.approx((0.5, 102.0)) and t["legs"][1][0] == pytest.approx(0.5)
    assert t["legs"][1][1] == pytest.approx(100.0)
    assert t["gross_r"] == pytest.approx(0.5)
    bad = [bar(0, 100, 100.5, 97.9, 98.0)]
    assert v.simulate("CE", 100.0, 98.0, bad, spec, five)["gross_r"] == pytest.approx(-1.0)


def test_swing_trail_follows_the_fractal_low():
    hist = history()
    path = []
    lows5 = [101.2, 101.0, 100.8, 101.6, 102.0, 102.4, 102.8]      # pivot low 100.8 (index 2) is confirmed after two higher bars
    for k, lo in enumerate(lows5):
        for j in range(5):
            i = k * 5 + j
            path.append(Bar("AAA", "1m", T0 + timedelta(minutes=i), lo + 1, lo + 2, lo if j == 0 else lo + 0.5, lo + 1.5, 10, "HIST"))
    path.append(bar(35, 102, 102, 100.7, 100.9))
    five = v.FiveMin(hist + path, 22)
    t = v.simulate("CE", 100.0, 95.0, path, CFG["exits"]["swing_trail"], five)
    assert t["outcome"] == "TRAIL" and t["legs"][0][1] == pytest.approx(100.8)


def test_cost_mirror_single_leg_matches_validation_and_partial_costs_more():
    c, rs, u = v.cost_legs(1000.0, 5.0, "CE", [(1.0, 1005.0)], BLOCK, 100000.0)
    assert (c, rs, u) == pytest.approx(val.cost_in_r(1000.0, 5.0, 1.0, "CE", BLOCK, 100000.0))
    two, _, _ = v.cost_legs(1000.0, 5.0, "CE", [(0.5, 1005.0), (0.5, 1005.0)], BLOCK, 100000.0)
    assert two >= c
    s, _, _ = v.cost_legs(1000.0, 5.0, "PE", [(1.0, 995.0)], BLOCK, 100000.0)
    assert s == pytest.approx(val.cost_in_r(1000.0, 5.0, 1.0, "PE", BLOCK, 100000.0)[0])


def rec(**kw):
    base = {"session": "2026-10-01", "symbol": "A", "side": "CE", "close_ist": "10:00", "rvol": 2.1, "idx_chg": 0.004, "cost0": 0.2}
    base.update(kw)
    return base


def test_selection_rules_fail_closed():
    sel = CFG["selection"]
    assert v.selected(rec(), sel["rvol_2_0"], sel) and not v.selected(rec(rvol=1.9), sel["rvol_2_0"], sel)
    assert not v.selected(rec(rvol=None), sel["rvol_1_5"], sel)
    assert v.selected(rec(close_ist="10:45"), sel["first_90m"], sel) and not v.selected(rec(close_ist="10:50"), sel["first_90m"], sel)
    assert v.selected(rec(), sel["index_trend"], sel) and not v.selected(rec(side="PE"), sel["index_trend"], sel)
    assert v.selected(rec(side="PE", idx_chg=-0.002), sel["index_trend"], sel) and not v.selected(rec(idx_chg=None), sel["index_trend"], sel)
    assert v.selected(rec(), sel["cost_to_risk"], sel) and not v.selected(rec(cost0=0.3), sel["cost_to_risk"], sel)
    assert v.selected(rec(), sel["stack"], sel) and not v.selected(rec(rvol=1.0), sel["stack"], sel)


def test_verdict_requires_adjusted_evidence():
    good = {"n": 100, "net": 0.2, "ci": (0.05, 0.35), "ci_adj": (0.01, 0.4)}
    assert v.verdict(good, (0.01, True)) == "promising out-of-sample"
    assert v.verdict(good, (0.2, False)) == "no edge"
    assert v.verdict({**good, "ci_adj": (-0.01, 0.4)}, (0.01, True)) == "no edge"
    assert v.verdict({"n": 100, "net": -0.3, "ci": (-0.4, -0.2), "ci_adj": (-0.5, -0.1)}, (1.0, False)) == "negative"
    assert v.verdict({"n": 0}, (1.0, False)).startswith("no edge")


def test_cell_statistics_and_breakeven():
    recs = []
    for i in range(40):
        win = i % 4 == 0
        recs.append({"session": f"2026-10-{1 + i % 10:02d}", "exits": {"x": {
            "gross_r": 3.0 if win else -1.0, "cost_r": 0.1, "net_r": 2.9 if win else -1.1, "win": win,
            "outcome": "TARGET" if win else "STOP", "opt": None, "rupees": 1.0}}})
    c = v.cell(recs, "x", "k", 300, 10, 0.05, 1)
    assert c["n"] == 40 and c["win"] == pytest.approx(0.25) and c["avg_win"] == 3.0 and c["avg_loss"] == 1.0
    assert c["breakeven"] == pytest.approx((1.0 + 0.1) / 4.0)
    assert c["net"] == pytest.approx(0.25 * 2.9 + 0.75 * -1.1)


def test_import_boundary_and_no_order_calls():
    import ast
    src = open(v.__file__, encoding="utf-8").read()
    mods = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods.append(n.module or "")
    assert not any(m.split(".")[0] in ("replay_lab", "orchestrator", "athena") for m in mods)
    assert not any(w in src for w in ("place_order", "modify_order", "cancel_order"))


def test_strict_split_is_chronological_and_clean():
    days = [f"2026-09-{d:02d}" for d in range(1, 31)] + ["2026-10-01", "2026-10-02", "2026-10-05"]
    val = {"split": {"calibration_sessions": ["2026-09-29", "2026-09-30", "2026-10-01"]}}
    dev, hold = v.strict_split(days, val, 8)
    cal = set(val["split"]["calibration_sessions"])
    assert not set(dev) & set(hold)
    assert min(hold) > max(dev)
    assert not set(hold) & cal
    assert hold == ["2026-10-02", "2026-10-05"]          # only two non-calibration sessions exist after calibration
    assert set(dev) | set(hold) == set(days)
    dev2, hold2 = v.strict_split(days[:20], {"split": {"calibration_sessions": []}}, 8)
    assert len(hold2) == 8 and min(hold2) > max(dev2)
