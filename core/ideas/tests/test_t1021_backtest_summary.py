"""T-1021: the Backtest page's per-family table (ideas/backtest_summary.py)."""
from __future__ import annotations

from ideas import backtest_summary as bs


def cell(scope, family, side, n, exp, t1, regime="TREND", layer="BASE", frm="2016-01-04", to="2024-03-28"):
    return {"scope": scope, "symbol": "*" if scope == "UNIVERSE" else "RELIANCE", "family": family, "side": side,
            "regime_key": regime, "layer": layer, "n": n, "expectancy": exp, "t1_rate": t1,
            "from_session": frm, "to_session": to}


def test_universe_cells_add_up_once_per_trade_and_symbol_cells_are_not_double_counted():
    cells = [cell("UNIVERSE", "staged", "CE", 600, -0.10, 0.55), cell("UNIVERSE", "staged", "CE", 400, -0.05, 0.56, regime="RANGE"),
             cell("SYMBOL", "staged", "CE", 50, 0.90, 0.80), cell("SECTOR", "staged", "CE", 300, 0.50, 0.70)]
    [row] = bs.summarize(cells, [])
    assert row["trades"] == 1000 and row["cells"] == 2
    assert row["expectancy_rs"] == round((600 * -0.10 + 400 * -0.05) / 1000, 4)   # trade-weighted, -0.08
    assert row["t1_rate"] == round((600 * 0.55 + 400 * 0.56) / 1000, 4)
    assert row["certification"] == "NOT_CERTIFIED"


def test_certification_is_the_first_holdout_verdict_and_a_repeat_never_replaces_it():
    certs = [{"family": "staged", "side": "PE", "verdict": "REJECTED", "evaluated_at": "2026-10-10T01:00:00Z", "repeat": 0},
             {"family": "staged", "side": "PE", "verdict": "CERTIFIED", "evaluated_at": "2026-10-17T01:00:00Z", "repeat": 1}]
    [row] = bs.summarize([cell("UNIVERSE", "staged", "PE", 10, 0.1, 0.5)], certs)
    assert row["certification"] == "REJECTED" and row["certified_at"] == "2026-10-10T01:00:00Z"


def test_missing_figures_stay_unknown_not_zero():
    [row] = bs.summarize([cell("UNIVERSE", "pullback", "CE", 0, None, None)], [])
    assert row["trades"] == 0 and row["expectancy_rs"] is None and row["t1_rate"] is None


def test_no_cache_or_unreadable_cache_is_unavailable_with_the_reason(monkeypatch):
    monkeypatch.setattr("ideas.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})
    out = bs.build_summary(lambda: (None, "no backtest cache at X"))
    assert out["state"] == "UNAVAILABLE" and out["reason"] == "no backtest cache at X" and out["families"] == []

    def broken():
        raise OSError("disk")
    out = bs.build_summary(broken)
    assert out["state"] == "UNAVAILABLE" and "OSError" in out["reason"] and out["families"] == []


def test_a_readable_cache_gives_the_run_and_the_family_rows(monkeypatch):
    monkeypatch.setattr("ideas.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})

    class Reader:
        def latest_run(self, status):
            return {"run_id": "r1", "started_at": "2026-10-18T19:31:00Z", "finished_at": "2026-10-18T19:50:00Z",
                    "trials": 12, "cells": 2, "status": "COMPLETE"}

        def cells(self, version, scope=None):
            assert version == "v7"
            return [cell("UNIVERSE", "staged", "CE", 5, -0.1, 0.5)]

        def certifications(self):
            return []
    out = bs.build_summary(lambda: (Reader(), "v7"))
    assert out["state"] == "OK" and out["run"]["run_id"] == "r1" and out["families"][0]["trades"] == 5
    assert "Replay data" in out["basis"]


def test_t1056_family_rows_carry_example_wins_and_losses():
    rows = [{"family": "staged", "side": "CE"}, {"family": "staged", "side": "PE"}]
    bs.attach_samples(rows, [
        {"family": "staged", "side": "CE", "kind": "win", "rank": 0, "symbol": "NIFTY", "outcome": "T1_BEFORE_STOP"},
        {"family": "staged", "side": "CE", "kind": "loss", "rank": 0, "symbol": "NIFTY", "outcome": "STOP_FIRST"}])
    assert rows[0]["examples"]["wins"][0]["outcome"] == "T1_BEFORE_STOP"
    assert rows[0]["examples"]["losses"][0]["outcome"] == "STOP_FIRST"   # losses kept like wins
    assert rows[1]["examples"] == {"wins": [], "losses": []}


def test_t1056_the_nightly_store_keeps_the_newest_wins_and_stops_per_family(tmp_path):
    from backtest.core import gate_store
    trades = [{"family": "staged", "side": "CE", "outcome": o, "entry_at": f"2026-10-{d:02d}T10:00:00+05:30", "symbol": "NIFTY",
               "entry": 100, "stop": 90, "t1": 120, "net_rupees": 1.0, "secret_extra": "dropped"}
              for d, o in [(1, "T1_BEFORE_STOP"), (2, "STOP_FIRST"), (3, "T1_BEFORE_STOP"), (4, "NEITHER"), (5, "STOP_FIRST")]]
    picked = gate_store.pick_samples(trades, per_kind=1)
    assert [(p["kind"], p["trade"]["entry_at"][:10]) for p in picked] == [("win", "2026-10-03"), ("loss", "2026-10-05")]
    assert "secret_extra" not in picked[0]["trade"]
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run = store.begin_run("v1", None)
    store.finish_run(run, "v1", [], [], 0, None, samples=picked)
    got = store.samples("v1")
    assert [(g["kind"], g["outcome"]) for g in got] == [("loss", "STOP_FIRST"), ("win", "T1_BEFORE_STOP")]


def test_t2869_an_example_trade_keeps_its_lot_size_basis():
    """T-2869 (live 5 Nov: the Backtest example rows had no lot-size basis): each stored example carries the engine's
    lot_size_basis (DATED_LOT = the NSE lot of that expiry; CURRENT_CATALOGUE = today's lot; CONTRACT = a real option)."""
    from backtest.core import gate_store
    trade = {"family": "staged", "side": "PE", "outcome": "STOP_FIRST", "entry_at": "2026-10-01T10:00:00+05:30",
             "symbol": "NIFTY", "lot_size": 75, "quantity": 75, "lot_size_basis": "DATED_LOT"}
    assert gate_store.pick_samples([trade])[0]["trade"]["lot_size_basis"] == "DATED_LOT"


def test_t1063_after_a_version_change_the_last_results_show_labelled_as_an_older_version(monkeypatch):
    monkeypatch.setattr("ideas.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})

    class Reader:
        def latest_run(self, status):
            return {"run_id": "r1", "finished_at": "2026-10-17T19:31:17Z", "status": "COMPLETE", "config_version": "old"}

        def cells(self, version, scope=None):
            return [cell("UNIVERSE", "staged", "CE", 10, 0.1, 0.5)] if version == "old" else []

        def certifications(self):
            return []

        def samples(self, version):
            return []
    out = bs.build_summary(lambda: (Reader(), "new"))
    assert out["state"] == "OLDER_VERSION" and out["shown_version"] == "old" and len(out["families"]) == 1
    assert "older version" in out["older_note"]


def test_t1535_family_likely_range_combines_the_cell_intervals_and_stays_unknown_when_a_cell_has_none():
    one = dict(cell("UNIVERSE", "staged", "CE", 40, -390.0, 0.4), ci_low=-520.0, ci_high=-260.0)
    [row] = bs.summarize([one], [])
    assert row["expectancy_ci"] == [-520.0, -260.0]   # one cell: its own interval, exactly
    a = dict(cell("UNIVERSE", "staged", "PE", 300, -100.0, 0.5), ci_low=-200.0, ci_high=0.0)            # half-width 100
    b = dict(cell("UNIVERSE", "staged", "PE", 100, 200.0, 0.6, regime="RANGE"), ci_low=0.0, ci_high=400.0)  # half-width 200
    [row] = bs.summarize([a, b], [])
    half = ((0.75 * 100) ** 2 + (0.25 * 200) ** 2) ** 0.5
    assert row["expectancy_rs"] == -25.0 and row["expectancy_ci"] == [round(-25 - half, 2), round(-25 + half, 2)]
    c = cell("UNIVERSE", "staged", "PE", 3, 50.0, 0.3, regime="QUIET")   # under the bootstrap's min_trades: no interval
    [row] = bs.summarize([a, b, c], [])
    assert row["expectancy_rs"] is not None and row["expectancy_ci"] is None
