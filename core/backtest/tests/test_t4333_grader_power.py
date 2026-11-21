"""T-4333 grader power test (owner 21 Nov 2026: "confirm 'no edge' works as expected"): synthetic controls through the library's OWN path (``score`` and
``tiers``: tier_of, the hierarchical Benjamini-Hochberg q, the Deflated Sharpe), inside a context of other rules. Pins: a planted edge that is large enough
is seen (SMALL EDGE) when the rule carries its neighbour readings and never without them (the library's rule: no neighbours, no SMALL EDGE); zero-edge
rules are not graded SMALL EDGE beyond the false-discovery design; the run is seeded and deterministic; the grid, the power table and the minimum
detectable edge are read off the graded rows; the real library's stored grade and rules are never changed (deep copies)."""
from __future__ import annotations

import copy
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import research_rules as rr
from backtest.research import grader_power as gp

DAYS = [(date(2019, 1, 1) + timedelta(days=i)).isoformat() for i in range(900) if (date(2019, 1, 1) + timedelta(days=i)).weekday() < 5]
HALF = DAYS[len(DAYS) // 2]


def _context(k: int = 12) -> list[dict]:
    out = []
    for i in range(k):
        rng = np.random.default_rng(100 + i)
        base = gp.planted_trades(rng, DAYS, 400, 0.0, 0.7)
        out.append(gp.make_result(f"CTX{i}", {rr.PRIMARY: base}, HALF))
    return out


def _spec(edge: float, n: int, sd: float, seed: str, neighbours: bool) -> dict:
    rng = np.random.default_rng(int.from_bytes(seed.encode()[:8].ljust(8, b"0"), "big") % (2 ** 32))   # a stable seed from the name
    base = gp.planted_trades(rng, DAYS, n, edge, sd)
    readings = {rr.PRIMARY: base}
    if neighbours:
        readings.update(gp.neighbours_of(rng, base, lambda d, r=rng: float(edge + gp.noise(r, 1, sd)[0])))
    return {"readings": readings, "half_cut": HALF}


def _rate(rows: list[dict]) -> float:
    return sum(1 for r in rows if r["tier"] in gp.GOOD) / len(rows)


def test_a_large_planted_edge_is_seen_with_neighbours_and_never_without_them():
    ctx = _context()
    seen = gp.run_batches(ctx, [(f"a{i}", _spec(0.20, 1000, 0.7, f"a{i}", True)) for i in range(10)], 5000)
    blind = gp.run_batches(ctx, [(f"b{i}", _spec(0.20, 1000, 0.7, f"b{i}", False)) for i in range(10)], 5000)
    assert _rate(seen) >= 0.9, "an edge of 0.20 % a trade over 1000 trades with its neighbours is seen"
    assert _rate(blind) == 0.0, "without neighbour readings the library's own rule makes SMALL EDGE unreachable"
    assert all("not most neighbours>0" in r["reasons"] for r in blind)


def test_a_zero_edge_rule_is_not_called_an_edge_beyond_the_false_discovery_design():
    ctx = _context()
    rows = gp.run_batches(ctx, [(f"z{i}", _spec(0.0, 1000, 0.7, f"z{i}", True)) for i in range(60)], 5000)
    assert sum(1 for r in rows if r["tier"] in gp.GOOD) <= 6, "at most the q 0.10 of 60 rules"
    assert max(r["t"] for r in rows) < 4.0


def test_a_small_edge_in_a_small_sample_is_not_seen_and_the_reason_is_named():
    rows = gp.run_batches(_context(), [(f"s{i}", _spec(0.03, 300, 1.5, f"s{i}", True)) for i in range(20)], 5000)
    assert _rate(rows) <= 0.2
    missed = [reason for r in rows if r["tier"] not in gp.GOOD for reason in r["reasons"]]
    assert "not t>=2" in missed, "'cannot see it' is said as the check it failed: the t, not the edge"


def test_the_run_is_deterministic_and_the_context_is_never_changed():
    ctx = _context(4)
    before = copy.deepcopy(ctx)
    items = [(f"d{i}", _spec(0.10, 300, 0.7, f"d{i}", True)) for i in range(5)]
    a = gp.run_batches(ctx, items, 5000)
    b = gp.run_batches(ctx, items, 5000)
    assert a == b
    assert ctx == before and all("tiers" not in r for r in ctx), "the stored library results are graded as copies"


def test_the_power_grid_is_every_edge_size_and_noise_with_the_stated_number_of_rules_per_cell():
    specs = gp.positive_specs(gp.SEED, DAYS, HALF, 3, True)
    assert len(specs) == len(gp.EDGES) * len(gp.SIZES) * len(gp.SIGMAS) * 3
    names = [n for n, _, _ in specs]
    assert len(set(names)) == len(names)
    _, spec, meta = specs[0]
    assert set(spec["readings"]) == {rr.PRIMARY, *gp.READINGS} and meta["neighbours"] is True
    assert len(gp.positive_specs(gp.SEED, DAYS, HALF, 3, False)[0][1]["readings"]) == 1
    assert [t["signal_day"] for t in spec["readings"][rr.PRIMARY]] == sorted(t["signal_day"] for t in spec["readings"][rr.PRIMARY])
    again = gp.positive_specs(gp.SEED, DAYS, HALF, 3, True)
    assert again[5][1]["readings"][rr.PRIMARY] == specs[5][1]["readings"][rr.PRIMARY]


def test_neighbours_keep_the_stated_share_of_the_primarys_trades():
    rng = np.random.default_rng(1)
    base = gp.planted_trades(rng, DAYS, 2000, 0.1, 0.7)
    near = gp.neighbours_of(rng, base, lambda d: 0.1)
    for name, trades in near.items():
        same = sum(1 for a, b in zip(base, trades) if a is b)
        assert abs(same / len(base) - gp.NEIGHBOUR_SHARE) < 0.05, name
    assert set(near) == set(gp.READINGS)


def test_sign_shuffled_copies_keep_the_magnitudes_and_lose_the_edge():
    series = {"R|line": {d: 0.3 for d in DAYS[:300]}, "S|line": {d: 0.2 for d in DAYS[:50]}}   # the second has fewer than 100 days: never drawn
    specs = gp.shuffle_specs(gp.SEED, series, HALF, 12, False)
    for _, spec, meta in specs:
        assert meta["source"] == "R|line"
        nets = [t["net_pct"] for t in spec["readings"][rr.PRIMARY]]
        assert all(abs(abs(v) - 0.3) < 1e-12 for v in nets) and abs(np.mean(nets)) < 0.1


def test_random_entries_use_real_bars_a_random_side_and_pay_one_round_trip():
    n = 4000
    d0 = date(2020, 1, 1)
    bars = [SimpleNamespace(session=d0 + timedelta(days=i // 75), close=100.0 * (1.0 + 0.0002 * i)) for i in range(n)]   # a steady drift of +0.02 % a bar
    specs = gp.random_entry_specs(gp.SEED, {"NIFTY 50": bars}, HALF, 6, True)
    for _, spec, meta in specs:
        base = spec["readings"][rr.PRIMARY]
        assert len(base) == meta["n"] and meta["hold_bars"] in (6, 12, 24)
        assert abs(np.mean([t["net_pct"] for t in base]) + gp.COST_PCT) < 0.15, "a random side cancels the drift; the round trip is paid"
        assert len(spec["readings"]) == 1 + gp.N_NEIGHBOURS


def test_power_table_and_the_minimum_detectable_edge():
    rows, metas = [], {}
    for edge, p in ((0.03, 0.1), (0.05, 0.5), (0.10, 0.85), (0.20, 1.0)):
        for k in range(20):
            name = f"{edge}|{k}"
            metas[name] = {"edge": edge, "n": 1000, "sd": 0.7, "neighbours": True}
            rows.append({"name": name, "tier": rr.SMALL_EDGE if k < p * 20 else rr.NO_EDGE, "reasons": [] if k < p * 20 else ["not t>=2"], "t": 2.0})
    table = gp.power_table(rows, metas)
    assert [r["rate"] for r in table] == [0.1, 0.5, 0.85, 1.0]
    mde = gp.minimum_detectable(table)
    assert mde == [{"trades": 1000, "noise_pct": 0.7, "neighbours": True, "minimum_edge_pct": 0.10, "power": 0.8, "grid_max_rate": 1.0}]
    nothing = gp.minimum_detectable([{"edge_pct": 0.03, "trades": 300, "noise_pct": 1.5, "neighbours": True, "rate": 0.0}])
    assert nothing[0]["minimum_edge_pct"] is None
