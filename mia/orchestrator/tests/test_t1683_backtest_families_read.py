"""T-1683 (perf probe 24 Oct: GET /api/orchestrator/backtest/families 1.55-2.4 s, budget 500 ms).

Root cause (timed in the decisions container on the live 133 MB gate cache): the read fetched EVERY cell of the
version (~29 000 rows, by a full table scan; 1.77 s cold, 0.5 s warm), twice while the page shows the older version, to
use only the 192 UNIVERSE cells, and hashed the ~50 fingerprinted files again (56-97 ms). It now reads the UNIVERSE
cells through index cells_version_scope and the memoised version (gate_store.current_version). SIMULATED cells."""
from __future__ import annotations

from orchestrator import backtest_summary as bs
from replay_lab.backtest import gate_store


def _cell(scope: str, symbol: str, regime: str = "TREND") -> dict:
    return {"scope": scope, "symbol": symbol, "family": "staged", "side": "CE", "regime_key": regime, "layer": "BASE",
            "n": 10, "expectancy": -1.0, "t1_rate": 0.5, "from_session": "2024-01-01", "to_session": "2024-06-28"}


def _store(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run = store.begin_run("v1", None, inputs={})
    cells = [_cell("UNIVERSE", "*")] + [_cell("SYMBOL", f"S{i}", regime=f"R{i % 7}") for i in range(3000)]
    store.finish_run(run, "v1", cells, [], 1, None, samples=[])
    return store


def test_build_summary_asks_the_store_for_universe_cells_only(tmp_path, monkeypatch):
    monkeypatch.setattr("orchestrator.backtest_freshness.current_cached", lambda now=None: {"state": "CURRENT", "stale": False})
    store = _store(tmp_path)
    asked: list[tuple] = []
    reader = gate_store.GateStore(store.path, read_only=True)
    real = reader.cells
    monkeypatch.setattr(reader, "cells", lambda version=None, scope=None: asked.append((version, scope)) or real(version, scope))
    out = bs.build_summary(lambda: (reader, "v1"))
    assert asked == [("v1", "UNIVERSE")]
    assert out["state"] == "OK" and out["families"][0]["trades"] == 10 and out["families"][0]["cells"] == 1
    assert len(real("v1", "UNIVERSE")) == 1 and len(real("v1")) == 3001


def test_the_universe_lookup_uses_the_version_scope_index_also_on_an_existing_cache(tmp_path):
    store = _store(tmp_path)
    with store.connect() as conn:
        conn.execute("DROP INDEX cells_version_scope")   # a cache written before T-1683
    store.initialize()                                   # the next rebuild's writer adds it
    with gate_store.GateStore(store.path, read_only=True).connect() as conn:
        plan = " ".join(str(r[3]) for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM cells WHERE config_version = ? AND scope = ?", ("v1", "UNIVERSE")))
    assert "cells_version_scope" in plan, plan


def test_the_live_version_is_hashed_once_until_an_input_file_changes(tmp_path, monkeypatch):
    calls: list[int] = []
    real = gate_store.gate_config_version
    monkeypatch.setattr(gate_store, "gate_config_version", lambda *a, **k: calls.append(1) or real(*a, **k))
    first = gate_store.current_version()
    assert gate_store.current_version() == first and calls == [1]
