"""DB audit 17 Nov 2026: the gate store keeps only indexes a query uses. cells_family (family, side, regime_key, layer,
config_version) served no query (cell() reads the primary key; cells(version[, scope]) and finish_run's DELETE read
cells_version_scope) and held 63 MB of the 380 MB live copy. A store made before the audit loses it at initialize();
every cells read keeps its index. SIMULATED cells in a temp folder."""
from __future__ import annotations

import sqlite3

from backtest.core.gate_store import CELL_COLUMNS, GateStore


def _cell(symbol: str, family: str, scope: str = "UNIVERSE") -> dict:
    return {"scope": scope, "symbol": symbol, "family": family, "side": "BUY", "regime_key": "ALL", "layer": "EQUITY",
            "n": 10, "run_id": "r", "generated_at": "2026-11-17T00:00:00+00:00"}


def _indexes(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='cells'")}


def _plan(path, sql: str, args: tuple) -> str:
    with sqlite3.connect(path) as conn:
        return " / ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_initialize_drops_the_unused_family_index_of_an_old_store(tmp_path):
    path = tmp_path / "gate.sqlite3"
    store = GateStore(path)
    store.initialize()
    with sqlite3.connect(path) as conn:   # a store written before the audit still has it
        conn.execute("CREATE INDEX cells_family ON cells (family, side, regime_key, layer, config_version)")
    assert "cells_family" in _indexes(path)
    store.initialize()
    assert "cells_family" not in _indexes(path)
    assert "cells_version_scope" in _indexes(path)


def test_every_cells_read_still_uses_an_index_and_answers_the_same(tmp_path):
    path = tmp_path / "gate.sqlite3"
    store = GateStore(path)
    store.initialize()
    run = store.begin_run("v1", inputs={})
    cells = [_cell("NIFTY", "ORB"), _cell("RELIANCE", "ORB", scope="SYMBOL"), _cell("NIFTY", "BREAKOUT")]
    store.finish_run(run, "v1", cells, [], trials=1)
    assert [c["family"] for c in store.cells("v1", scope="UNIVERSE")] == ["BREAKOUT", "ORB"]
    assert len(store.cells("v1")) == 3
    assert store.cell("NIFTY", "ORB", "BUY", "ALL", "EQUITY", "v1")["n"] == 10
    one = _plan(path, "SELECT * FROM cells WHERE symbol = ? AND family = ? AND side = ? AND regime_key = ? AND layer = ? "
                      "AND config_version = ?", ("NIFTY", "ORB", "BUY", "ALL", "EQUITY", "v1"))
    version = _plan(path, "SELECT * FROM cells WHERE config_version = ? AND scope = ?", ("v1", "UNIVERSE"))
    delete = _plan(path, "DELETE FROM cells WHERE config_version = ?", ("v1",))
    assert "sqlite_autoindex_cells_1" in one
    assert "cells_version_scope" in version and "cells_version_scope" in delete
    assert set(CELL_COLUMNS) >= {"scope", "symbol", "family"}
