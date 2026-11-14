"""T-2598 (live 1 Nov 2026): ideas batch-health p95 787-878 ms, p50 190-270 ms, the heaviest steady read (System's
slowest read on every tab).

Root cause, timed in the local copy's ideas container (no profiler: 84-115 ms per read, of which load_settings 31 ms and
backtest_freshness.current ~55 ms): every read parsed config/backtest.yaml (29 KB of YAML) three times, in
stale_check.status and backtest_freshness.current (backtest.core.load_config, no cache) and in the jobs config's night
blackout (jobs._night_blackout, a plain yaml.safe_load). Pure-Python YAML holds the GIL, so on the busy live service
these parses also waited behind every other thread. The minute-archive scan was not the cost: it is already keyed on
the files' size and mtime (T-1686) and took 1.5 ms there.

Now those readers parse the file once per content (config_cache, the change key is the file's bytes), so a second
read with unchanged files parses it zero times; an edit is parsed on the very next read. Counted parses, no timing.
Old code: 3 parses of backtest.yaml on the second read."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import yaml

import config_cache
from backtest import core as backtest_core
from backtest.core import stale_check
from ideas import backtest_freshness, batch_health

NOW = datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)   # Sunday 11:00 IST


class Ban:
    def loaded(self, _day):
        return True

    def banned_symbols(self, _day):
        return []


@pytest.fixture
def parses(monkeypatch, tmp_path):
    """Counts yaml.safe_load calls on config/backtest.yaml's content (text, bytes or an open file of it)."""
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MIA_MINUTE_HISTORY_DIR", str(tmp_path / "minute"))
    monkeypatch.setenv("BATCH_SCHEDULER_STATE", str(tmp_path / "state.json"))
    from jobs import scheduler_view
    scheduler_view.write(NOW)   # T-3004: the jobs loop writes the scheduler view the reads use
    config_cache.clear()
    raw = backtest_core.CONFIG_PATH.read_bytes()
    counted: list[int] = []
    real = yaml.safe_load

    def safe_load(stream):
        name = str(getattr(stream, "name", ""))
        if name.endswith("backtest.yaml") or stream in (raw, raw.decode("utf-8")):
            counted.append(1)
        return real(stream)

    monkeypatch.setattr(yaml, "safe_load", safe_load)
    return counted


def test_a_second_batch_health_read_parses_the_backtest_config_zero_times(parses):
    first = batch_health.snapshot(Ban(), None, now=NOW)
    assert first["jobs"] is not None and parses, "the first read parses the file"
    parses.clear()
    second = batch_health.snapshot(Ban(), None, now=NOW)
    assert len(parses) == 0, f"backtest.yaml parsed {len(parses)} times on a read with no file changed"
    assert second["backtest_results"]["state"] == first["backtest_results"]["state"]


def test_the_cached_reader_returns_load_configs_answer_and_sees_an_edit_on_the_next_read(monkeypatch, tmp_path, parses):
    assert stale_check.read_config() == backtest_core.load_config()
    path = tmp_path / "backtest.yaml"
    path.write_text("fetch:\n  blackout_ist: {start: '08:15', end: '15:45'}\n", encoding="utf-8")
    monkeypatch.setattr(backtest_core, "CONFIG_PATH", path)
    loads: list[int] = []
    monkeypatch.setattr(yaml, "safe_load", lambda stream, real=yaml.safe_load: loads.append(1) or real(stream))
    one, two = stale_check.read_config(), stale_check.read_config()
    assert len(loads) == 1 and one == two
    one["fetch"]["changed_by_caller"] = True                  # each caller gets its own copy
    assert "changed_by_caller" not in stale_check.read_config()["fetch"]
    path.write_text("fetch:\n  blackout_ist: {start: '08:00', end: '15:45'}\n", encoding="utf-8")
    edited = stale_check.read_config()
    assert len(loads) == 2 and edited["fetch"]["blackout_ist"]["start"] == "08:00"
    assert edited["config_version"] != one["config_version"]


def test_backtest_freshness_reads_the_config_through_the_cached_reader(monkeypatch, parses):
    backtest_freshness.current(NOW)
    parses.clear()
    backtest_freshness.current(NOW)
    assert len(parses) == 0
