"""T-1549 (23 Oct: three jobs restarts in one evening each restarted `stale_check --rebuild` at symbol 1, ~70 min for
219 symbols): a run interrupted mid-way resumes from the units it finished, and the result is byte-identical to one
uninterrupted full rebuild. Synthetic data root of a few symbols (the T-971 fixture); the real engines run on it."""
from __future__ import annotations

import json
import os
import shutil

import pytest

from replay_lab.backtest import incremental as inc
from test_t971_parallel_incremental import FO, STOCKS, _config, _root, _run, _sessions

UNITS = len(FO) + len(STOCKS)


@pytest.fixture(scope="module")
def sessions():
    return _sessions(60)


@pytest.fixture(scope="module")
def reference(tmp_path_factory, sessions):
    """One uninterrupted rebuild without any store or checkpoint: the answer every resumed run must equal."""
    root = tmp_path_factory.mktemp("t1549ref")
    _root(root, sessions)
    result, _ = _run(_config(), root, workers=1, incremental=False)
    assert result["trades"], "the fixture must produce trades, or the equality proves nothing"
    return result


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv(inc.WORKERS_ENV, raising=False)


class Killed(BaseException):
    """The jobs container stopping mid-run (not an Exception, so nothing on the way swallows it)."""


def _interrupt_after(monkeypatch, n: int) -> list:
    calls = []
    real = inc.run_unit

    def unit(task):
        if len(calls) == n:
            raise Killed()
        calls.append(task)
        return real(task)
    monkeypatch.setattr(inc, "run_unit", unit)
    return calls


def _counting(monkeypatch) -> list:
    calls = []
    real = inc.run_unit
    monkeypatch.setattr(inc, "run_unit", lambda task: calls.append(task) or real(task))
    return calls


def _checkpoints(root) -> list:
    base = inc.store_dir(root, _config()) / inc.CHECKPOINT_DIR
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*.json.gz")) if base.is_dir() else []


def test_rebuild_resume_after_an_interruption_computes_only_the_unfinished_units(tmp_path, sessions, reference,
                                                                                monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    assert len(_checkpoints(root)) == 3                 # the three finished units survived the stop
    monkeypatch.undo()
    calls = _counting(monkeypatch)
    resumed, summary = _run(config, root, workers=1)
    assert len(calls) == UNITS - 3, f"restart computed {len(calls)} units, {UNITS - 3} were left"
    assert summary["checkpoint_units"] == 3
    assert resumed == reference                         # identical to one uninterrupted full rebuild
    assert _checkpoints(root) == []                     # a finished run leaves no checkpoint behind


def test_rebuild_resume_twice_interrupted_and_finished_in_parallel(tmp_path, sessions, reference, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 2)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    _interrupt_after(monkeypatch, 1)                    # the second attempt is stopped too, one unit later
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    assert len(_checkpoints(root)) == 3
    monkeypatch.undo()
    resumed, summary = _run(config, root, workers=2)
    assert summary["checkpoint_units"] == 3 and resumed == reference


def test_rebuild_resume_is_refused_when_an_input_file_changed(tmp_path, sessions, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions[:-1])
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    _root(root, sessions)                               # a fetch appended a session meanwhile
    calls = _counting(monkeypatch)
    after, summary = _run(config, root, workers=1)
    assert len(calls) == UNITS and summary["checkpoint_units"] == 0
    fresh = tmp_path / "fresh"
    _root(fresh, sessions)
    expected, _ = _run(config, fresh, workers=1, incremental=False)
    assert after == expected


def test_rebuild_resume_is_refused_after_a_code_or_settings_change(tmp_path, sessions, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    stale = _checkpoints(root)
    monkeypatch.undo()
    real_key = inc.store_key
    monkeypatch.setattr(inc, "store_key", lambda cfg: {**real_key(cfg), "key": "another-version"})
    calls = _counting(monkeypatch)
    _, summary = _run(config, root, workers=1)
    assert len(calls) == UNITS and summary["checkpoint_units"] == 0
    assert stale and not _checkpoints(root)             # the other version's checkpoint is deleted, not kept


def test_rebuild_resume_ignores_an_unreadable_or_foreign_record(tmp_path, sessions, reference, monkeypatch):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    _interrupt_after(monkeypatch, 3)
    with pytest.raises(Killed):
        _run(config, root, workers=1)
    monkeypatch.undo()
    base = inc.store_dir(root, config) / inc.CHECKPOINT_DIR
    first, second = sorted(base.rglob("*.json.gz"))[:2]
    first.write_bytes(b"not gzip")                      # torn write
    shutil.copy(second, second.with_name("00004.json.gz"))   # a record of another task at index 4
    calls = _counting(monkeypatch)
    resumed, summary = _run(config, root, workers=1)
    assert summary["checkpoint_units"] == 2 and len(calls) == UNITS - 2
    assert resumed == reference


def test_input_fingerprint_covers_every_folder_the_replay_reads(tmp_path, sessions):
    root = tmp_path / "root"
    _root(root, sessions)
    config = _config()
    before = inc.data_fingerprint(root, config)
    assert inc.data_fingerprint(root, config) == before
    (root / "backtest" / "trades.jsonl").write_text("{}\n", encoding="utf-8")      # an output: not an input
    (root / "reports").mkdir()
    (root / "reports" / "x.log").write_text("x", encoding="utf-8")
    assert inc.data_fingerprint(root, config) == before
    for rel in ("backtest/5minute/NEW.json", "backtest/minute/X/2026.json.gz", "backtest/options_minute/O.json",
                "catalogue/snapshots/nfo_options_x.json", "universe/day/AAA.json", "minute_history/minute/AAA.json"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"candles": []}), encoding="utf-8")
        now = inc.data_fingerprint(root, config)
        assert now != before, f"{rel} is read by the replay but does not change the input fingerprint"
        before = now
    path = root / "backtest" / "day" / "AAA.json"
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))            # rewritten in place
    assert inc.data_fingerprint(root, config) != before
