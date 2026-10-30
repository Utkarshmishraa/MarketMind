"""T-2362 (perf probe 30 Oct 06:01 IST: GET /api/orchestrator/backtest/families 3.9 s against 500 ms).

Root cause: every read opened the gate store and rebuilt the family table and the recent windows, although they change
only when a backtest run or an approval writes the store, the night run rewrites its trades files, or a deploy changes
the rule version. One answer is now kept per (store, version) and rebuilt only when one of those files changes.
SIMULATED cells and trades on a fixed calendar; no clock, no network."""
from __future__ import annotations

import os

import config_cache
from orchestrator import backtest_summary as bs
from orchestrator.tests.test_t2341_backtest_recent import MIN, _book, _files
from replay_lab.backtest import gate_store
from replay_lab.backtest import regime_report as rr


def _run(store, version: str, as_of: str, expectancy: float) -> None:
    run = store.begin_run(version, as_of, inputs={})
    store.finish_run(run, version, [{"scope": "UNIVERSE", "symbol": "*", "family": "STAGED_BREAKOUT", "side": "CE",
                                     "regime_key": "TREND_UP|LOW|ALIGNED", "layer": "MODELLED|5minute", "n": 10,
                                     "expectancy": expectancy}], [], 1, as_of, samples=[])


def _setup(tmp_path, monkeypatch):
    config_cache.clear()
    trades, cf, days = _book()
    t, r = _files(tmp_path, trades, cf)
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    _run(store, "v1", days[-2], -1.0)
    state = {"version": "v1", "freshness": "CURRENT", "builds": 0}
    real = bs.build_summary
    monkeypatch.setattr(bs, "build_summary", lambda *a, **k: state.__setitem__("builds", state["builds"] + 1)
                        or real(*a, **k))
    monkeypatch.setattr(bs, "_store_file", lambda: store.path)
    monkeypatch.setattr(bs, "_recent_files", lambda: (t, r, {}))
    monkeypatch.setattr(gate_store, "current_version", lambda *a, **k: state["version"])
    monkeypatch.setattr(rr, "certification_minimum", lambda *a, **k: MIN)
    monkeypatch.setattr("orchestrator.backtest_freshness.current_cached",
                        lambda now=None: {"state": state["freshness"], "stale": False})
    return store, state, days, t


def _bump(path) -> None:
    """A new mtime even on a file system with coarse timestamps (the stat memo compares size and mtime_ns)."""
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def test_two_reads_without_a_store_change_build_once_and_a_store_change_rebuilds(tmp_path, monkeypatch):
    store, state, days, trades_file = _setup(tmp_path, monkeypatch)
    first = bs.page_summary()
    assert first["state"] == "OK" and first["recent"]["state"] == "OK" and state["builds"] == 1
    state["freshness"] = "STALE"                     # the freshness line moves with the clock: read per request
    again = bs.page_summary()
    assert state["builds"] == 1, "old code rebuilt the summary and the recent windows on every read"
    assert again["families"] == first["families"] and again["freshness"]["state"] == "STALE"

    _run(store, "v1", days[-1], 5.0)                 # a backtest run writes the store
    _bump(store.path)
    changed = bs.page_summary()
    assert state["builds"] == 2 and changed["families"][0]["expectancy_rs"] == 5.0

    _bump(trades_file)                               # the night run rewrote its trades file
    bs.page_summary()
    assert state["builds"] == 3
    state["version"] = "v2"                          # a deploy changed the rule version
    bs.page_summary()
    assert state["builds"] == 4
    bs.page_summary()
    assert state["builds"] == 4


def test_a_read_failure_is_returned_and_never_kept(tmp_path, monkeypatch):
    store, state, days, trades_file = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(bs, "_recent_files", lambda: (tmp_path / "missing.jsonl", tmp_path / "missing2.jsonl", {}))
    out = bs.page_summary()
    assert out["state"] == "OK" and out["recent"]["state"] == "UNAVAILABLE"
    bs.page_summary()
    assert state["builds"] == 2                      # stated each time, the store asked again

    monkeypatch.setattr(bs, "_store_file", lambda: tmp_path / "no-cache.sqlite3")
    gone = bs.page_summary()
    assert gone["state"] == "UNAVAILABLE" and "no backtest cache" in gone["reason"]
