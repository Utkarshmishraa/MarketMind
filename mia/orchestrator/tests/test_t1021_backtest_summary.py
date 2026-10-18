"""T-1021: the Backtest page's per-family table (orchestrator/backtest_summary.py)."""
from __future__ import annotations

from orchestrator import backtest_summary as bs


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
    monkeypatch.setattr("orchestrator.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})
    out = bs.build_summary(lambda: (None, "no backtest cache at X"))
    assert out["state"] == "UNAVAILABLE" and out["reason"] == "no backtest cache at X" and out["families"] == []

    def broken():
        raise OSError("disk")
    out = bs.build_summary(broken)
    assert out["state"] == "UNAVAILABLE" and "OSError" in out["reason"] and out["families"] == []


def test_a_readable_cache_gives_the_run_and_the_family_rows(monkeypatch):
    monkeypatch.setattr("orchestrator.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})

    class Reader:
        def latest_run(self, status):
            return {"run_id": "r1", "started_at": "2026-10-18T19:31:00Z", "finished_at": "2026-10-18T19:50:00Z",
                    "trials": 12, "cells": 2, "status": "COMPLETE"}

        def cells(self, version):
            assert version == "v7"
            return [cell("UNIVERSE", "staged", "CE", 5, -0.1, 0.5)]

        def certifications(self):
            return []
    out = bs.build_summary(lambda: (Reader(), "v7"))
    assert out["state"] == "OK" and out["run"]["run_id"] == "r1" and out["families"][0]["trades"] == 5
    assert "Replay data" in out["basis"]
