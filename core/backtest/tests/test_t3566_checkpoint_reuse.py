"""T-3566 (live 14 Nov 2026): a rebuild stopped by SIGTERM after 20 of 224 symbols ("finished units stay in the run
checkpoint") restarted from symbol 1 with the same version, and nothing said why. The run checkpoint key (T-1549)
mixes the store key, the unit list, the full flag and the (path, size, mtime) of every file under the input folders,
which other jobs write all evening. Now an in-flight temp file of a concurrent atomic write (``x.json.tmp``,
``x.json.gz.<pid>.tmp``), never read by the replay, is not an input, and a restart that cannot reuse a checkpoint says
which part changed and which input files. Synthetic data root (the T-971 fixture); the real engines run on it."""
from __future__ import annotations

import json

import pytest

from backtest.core import engine, incremental as inc
from test_t1549_rebuild_resume import Killed, _counting, _interrupt_after, UNITS
from test_t971_parallel_incremental import _config, _root, _run, _sessions


@pytest.fixture(scope="module")
def sessions():
    return _sessions(60)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv(inc.WORKERS_ENV, raising=False)


def test_a_concurrent_writers_temp_file_does_not_reset_the_checkpoint(tmp_path, sessions, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    # an evening fetch is mid-write beside the restart (fetch_watch_band, write_partitioned, UnitStore temp names)
    for rel in ("universe/options_minute/AAA25NOV100CE.json.tmp", "backtest/minute/X/2026.json.gz.tmp",
                "backtest/day/AAA.json.4242.tmp"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{", encoding="utf-8")
    calls = _counting(monkeypatch)
    _, summary = _run(config, root, workers=1)
    assert summary["checkpoint_units"] == 3 and len(calls) == UNITS - 3       # old: every unit again
    assert "checkpoint_reset" not in summary


def test_a_restart_that_cannot_reuse_the_checkpoint_names_the_changed_input(tmp_path, sessions, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    changed = root / "universe" / "day" / "ZZZ_NEW.json"
    changed.parent.mkdir(parents=True, exist_ok=True)
    changed.write_text(json.dumps({"candles": []}), encoding="utf-8")
    lines: list[str] = []
    calls = _counting(monkeypatch)
    summary: dict = {}
    engine.run(config, root, None, None, None, lines.append, [], [], [], summary=summary, workers=1)
    assert len(calls) == UNITS and summary["checkpoint_units"] == 0           # the guard stays: an input changed
    reason = summary["checkpoint_reset"]
    assert reason.startswith("3 finished unit(s) not reused") and "new universe/day/ZZZ_NEW.json" in reason
    assert any(line.startswith("run checkpoint of the stopped run: 3 finished unit(s)") for line in lines)


def test_a_settings_change_is_named_too(tmp_path, sessions, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 2)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    real_key = inc.store_key
    monkeypatch.setattr(inc, "store_key", lambda cfg: {**real_key(cfg), "key": "another-version"})
    _, summary = _run(config, root, workers=1)
    assert "code or settings changed" in summary["checkpoint_reset"]
    assert "input files" not in summary["checkpoint_reset"]
