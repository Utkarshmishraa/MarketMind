"""The edge model (owner 19 Nov 2026): the pre-registered edge estimate, its grade rules and its file. Made-up trades with planted edges; fixed seeds."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from backtest.research import edge_model as em
from shared.contracts import edge_table as et


def _sessions(n, start=date(2022, 1, 3)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _rows(family, side, n_sessions, per, mean, seed, *, hold_mean=None, hold_from="2024-08-29", layer="MODELLED", regime="RANGE|NORMAL_VOL|ALIGNED",
          start=date(2022, 1, 3)):
    rng = np.random.default_rng(seed)
    rows = []
    for s in _sessions(n_sessions, start):
        for _ in range(per):
            m = mean if (hold_mean is None or s < hold_from) else hold_mean
            net = float(np.clip(rng.normal(m, 1.0), -3, 5))
            rows.append({"family": family, "layer": layer, "side": side, "session": s, "symbol": "X", "net_r": net, "gross_r": net + 0.1, "cost_r": 0.1,
                         "regime_key": regime, "risk_frac": 0.25, "entry": 10.0})
    return rows


def _table(extra=(), paper=(), library=(), reps=200):
    stored = (_rows("GOOD", "CE", 900, 2, 0.15, 1) + _rows("FADES", "CE", 900, 2, 0.4, 2, hold_mean=-0.05) + _rows("BAD", "PE", 900, 2, -0.2, 3)
              + _rows("TINY", "CE", 30, 2, 0.5, 4) + list(extra))
    return em.build_table(stored, list(paper), list(library), trials=12594, reps=reps, seed=7)


def _by_id(table):
    return {r["id"]: r for r in table["rows"]}


def test_a_persistent_edge_is_a_small_edge_with_its_range_probability_and_cost_drag():
    row = _by_id(_table())["family|GOOD|MODELLED|CE"]
    assert row["grade"] == et.SMALL_EDGE and row["n"] == 1800
    assert row["edge_pct_low"] > 0 and row["edge_pct"] == pytest.approx(15, abs=5)
    assert row["p_edge_positive"] > 0.99 and 0 < row["win_pct"] < 100
    assert row["cost_r"] == pytest.approx(0.1) and row["gross_r"] == pytest.approx(row["mean_net_r"] + 0.1, abs=0.01)
    assert row["edge_pct_of_premium"] == pytest.approx(row["mean_net_r"] * 25, abs=0.2)   # R x risk as a share of the premium
    assert row["holdout"]["n"] > 100 and row["holdout"]["mean_net_r"] > 0 and row["q_bh"] <= em.FDR_Q
    assert "not proven" in row["grade_detail"]   # no forward paper record and the deflated Sharpe does not pass against 12,594 trials
    assert row["dsr"]["trials"] == 12594 and row["dsr"]["dsr"] < em.DSR_MIN_FALLBACK


def test_an_edge_that_vanishes_in_the_holdout_is_no_edge_and_a_loser_says_it_loses():
    rows = _by_id(_table())
    assert rows["family|FADES|MODELLED|CE"]["grade"] == et.NO_EDGE and "did not hold out" in rows["family|FADES|MODELLED|CE"]["grade_detail"]
    bad = rows["family|BAD|MODELLED|PE"]
    assert bad["grade"] == et.NO_EDGE and "loses" in bad["grade_detail"] and bad["edge_pct_high"] < 0 and bad["p_edge_positive"] < 0.01


def test_too_few_trades_is_not_tested_and_shows_its_early_reading():
    tiny = _by_id(_table())["family|TINY|MODELLED|CE"]
    assert tiny["grade"] == et.NOT_TESTED and tiny["n"] == 60
    assert "Not tested" in tiny["sentence"] and tiny["sentence"].count("The first 60 trades read") == 1


def test_one_lucky_cell_among_many_noise_cells_is_not_an_edge():
    noise = []
    for i in range(60):
        noise += _rows("NOISY", "CE", 150, 2, 0.0, 100 + i, regime=f"R{i}|X|Y", start=date(2022, 1, 3) + timedelta(days=i))
    table = _table(extra=noise)
    cells = [r for r in table["rows"] if r["level"] == "market_cell" and r["family"] == "NOISY"]
    assert len(cells) == 60
    best = max(cells, key=lambda r: r["edge_pct"])
    assert best["edge_pct"] > 8                            # some cell looks good by chance alone ...
    assert best["grade"] in (et.NO_EDGE, et.NOT_TESTED) and not any(c["grade"] == et.SMALL_EDGE for c in cells)   # ... and the table does not call it an edge


def test_proven_needs_the_deflated_sharpe_the_holdout_range_and_a_forward_record():
    stored = _rows("STRONG", "CE", 1200, 1, 0.14, 11)
    paper = [{**r, "layer": "PAPER_LIVE", "family": "STRONG", "side": "BUY"} for r in _rows("STRONG", "BUY", 20, 4, 0.3, 12, start=date(2026, 10, 15))]
    table = em.build_table(stored, paper, [], trials=3, reps=200, seed=7)
    row = _by_id(table)["family|STRONG|MODELLED|CE"]
    assert row["grade"] == et.PROVEN and row["holdout"]["ci_low"] > 0 and row["dsr"]["dsr"] >= em.DSR_MIN_FALLBACK
    # the same record deflated against 12,594 tries, or with no forward record, stays a small edge
    assert _by_id(em.build_table(stored, paper, [], trials=12594, reps=200, seed=7))["family|STRONG|MODELLED|CE"]["grade"] == et.SMALL_EDGE
    assert _by_id(em.build_table(stored, [], [], trials=3, reps=200, seed=7))["family|STRONG|MODELLED|CE"]["grade"] == et.SMALL_EDGE


def test_a_paper_family_is_graded_on_its_forward_record_and_never_proven():
    paper = [{**r, "layer": "PAPER_LIVE", "side": "BUY"} for r in _rows("LIVE_OK", "BUY", 25, 6, 0.6, 21, start=date(2026, 10, 15))]
    paper += [{**r, "layer": "PAPER_LIVE", "side": "BUY"} for r in _rows("LIVE_FEW", "BUY", 5, 40, 0.6, 22, start=date(2026, 10, 15))]
    rows = _by_id(em.build_table([], paper, [], trials=1, reps=200, seed=7))
    ok = rows["paper_family|LIVE_OK|PAPER_LIVE|BUY"]
    assert ok["grade"] == et.SMALL_EDGE and ok["holdout"] is None and "forward record only" in ok["grade_detail"]
    few = rows["paper_family|LIVE_FEW|PAPER_LIVE|BUY"]
    assert few["grade"] == et.NOT_TESTED and few["ci_low"] is None   # five sessions are not a bootstrap range


def test_library_rules_are_graded_on_the_whole_search_correction():
    base = {"line": "signal", "reading": "primary", "n": 2000, "days": 800, "win_pct": 55.0, "both_halves_positive": True}
    lib = [{**base, "rule": "BEATS", "mean_net_pct": 0.18, "t_cluster": 6.0, "beats_search": True},
           {**base, "rule": "LUCKY", "mean_net_pct": 0.5, "t_cluster": 3.5, "beats_search": False},
           {**base, "rule": "SMALL", "mean_net_pct": 0.5, "t_cluster": 3.5, "n": 40, "days": 10, "beats_search": True}]
    rows = _by_id(em.build_table([], [], lib, trials=1, reps=50))
    assert rows["library_rule|BEATS|signal"]["grade"] == et.SMALL_EDGE and "underlying" in rows["library_rule|BEATS|signal"]["unit"]
    assert rows["library_rule|LUCKY|signal"]["grade"] == et.NO_EDGE and "does not beat the whole search" in rows["library_rule|LUCKY|signal"]["grade_detail"]
    assert rows["library_rule|SMALL|signal"]["grade"] == et.NOT_TESTED
    assert "of the underlying move per trade" in rows["library_rule|BEATS|signal"]["sentence"] and "+0.18" in rows["library_rule|BEATS|signal"]["sentence"]


def test_the_written_file_reads_back_through_the_contract_and_a_bad_file_is_no_table(tmp_path):
    table = _table()
    em.write(table, et.path(tmp_path))
    got, why = et.read(tmp_path)
    assert why is None and got["schema"] == et.SCHEMA and len(got["rows"]) == len(table["rows"])
    row = et.lookup(got, "GOOD", "CE")
    assert row["id"] == "family|GOOD|MODELLED|CE" and et.sentence(row).startswith("Our record for this setup: 1800 trades")
    assert "Grade: small edge" in et.sentence(row) and "not a promise" in et.sentence(row)
    cell = et.lookup(got, "GOOD", "CE", regime_key="RANGE|NORMAL_VOL|ALIGNED")   # the measured market cell beats the family row
    assert cell["level"] == "market_cell"
    assert et.lookup(got, "NO_SUCH", "CE") is None and et.sentence(None) == et.NO_RECORD
    et.path(tmp_path).write_text("{half", encoding="utf-8")
    assert et.read(tmp_path) == (None, "the edge table file could not be read")
    et.path(tmp_path).write_text('{"schema": 99, "rows": []}', encoding="utf-8")
    assert et.read(tmp_path)[0] is None
    assert et.read(tmp_path / "missing")[1] == "the edge table has not been built yet"


def test_a_positive_range_that_is_not_an_edge_says_why_in_the_sentence():
    base = {"id": "x", "level": "library_rule", "family": "LUCKY", "side": "ALL", "n": 2000, "win_pct": 55.0, "edge_pct": 0.5, "edge_pct_low": 0.1, "edge_pct_high": 0.9,
            "unit_short": "of the underlying move", "decimals": 2, "grade": et.NO_EDGE,
            "grade_detail": "looks positive alone but does not beat the whole search of the library (a lucky draw among thousands of lines)"}
    text = et.sentence(base)
    assert "Grade: no edge. Looks positive alone but does not beat the whole search" in text and text.endswith("not a promise.")
    assert "Looks positive" not in et.sentence({**base, "edge_pct_low": -0.2})   # a range spanning zero needs no explanation
