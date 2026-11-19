"""T-4228 (19 Nov 2026, 16:30): docker stats read market-data at 593 of 640 MiB while the process's resident set read 289 MB,
and the governor (which sheds at 80 % of the limit) said nothing: it measured only VmRSS. The kernel's limit counts the
container's cgroup memory (page cache and the kernel's own memory for it included), so the governor now acts on the larger of
the resident set and the cgroup working set (total minus inactive file pages, the figure docker stats shows).
Synthetic files and numbers, no network, no real cgroup.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from market_data import history_days as hd, memory_budget
from shared import memory_trim

MB = 1048576


def _v2(tmp_path, total_mb, inactive_mb, anon_mb=100, file_mb=0):
    (tmp_path / "memory.current").write_text(str(int(total_mb * MB)))
    (tmp_path / "memory.stat").write_text(
        f"anon {int(anon_mb * MB)}\nfile {int(file_mb * MB)}\ninactive_file {int(inactive_mb * MB)}\nshmem 0\nkernel 1048576\n")
    return str(tmp_path)


def test_cgroup_working_set_is_the_total_minus_inactive_file_pages_like_docker_stats(tmp_path):
    got = memory_trim.cgroup_mb(_v2(tmp_path, 593, 120, anon_mb=280, file_mb=300))
    assert got["cgroup_total_mb"] == 593.0 and got["cgroup_working_set_mb"] == 473.0
    assert got["cgroup_anon_mb"] == 280.0 and got["cgroup_file_mb"] == 300.0 and got["cgroup_kernel_mb"] == 1.0


def test_cgroup_v1_files_are_read_too_and_no_cgroup_gives_nothing(tmp_path):
    v1 = tmp_path / "memory"
    v1.mkdir()
    (v1 / "memory.usage_in_bytes").write_text(str(500 * MB))
    (v1 / "memory.stat").write_text(f"total_rss {200 * MB}\ntotal_cache {250 * MB}\ntotal_inactive_file {50 * MB}\n")
    got = memory_trim.cgroup_mb(str(tmp_path))
    assert got["cgroup_working_set_mb"] == 450.0 and got["cgroup_anon_mb"] == 200.0 and got["cgroup_file_mb"] == 250.0
    assert memory_trim.cgroup_mb(str(tmp_path / "nothing")) == {}


def test_the_governed_figure_is_the_larger_of_the_resident_set_and_the_cgroup_working_set():
    assert memory_budget.measured_mb(289.0, {"cgroup_working_set_mb": 593.0}) == (593.0, "cgroup")
    assert memory_budget.measured_mb(450.0, {"cgroup_working_set_mb": 400.0}) == (450.0, "rss")
    assert memory_budget.measured_mb(300.0, {}) == (300.0, "rss")
    assert memory_budget.measured_mb(None, {"cgroup_working_set_mb": 300.0}) == (300.0, "cgroup")
    assert memory_budget.measured_mb(None, {}) == (None, None)


class _Data:
    def __init__(self, days):
        self.kite = type("K", (), {"candle_cache": days})()


def _piece(n):
    candles = [[f"2026-10-01T09:{15 + i % 45:02d}:00+0530", 1, 2, 3, 4, 5] for i in range(n)]
    return hd.Piece(datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), datetime(2026, 10, 1, 23, 59, 59), 0.0, candles)


def _fresh_state():
    return {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None,
            "last_cgroup_mb": None, "basis": None, "_at": None, "_noted_at": None}


def _run(days, **kw):
    saved = dict(memory_budget.GOVERNOR)
    memory_budget.GOVERNOR.clear()
    memory_budget.GOVERNOR.update(_fresh_state())
    try:
        asyncio.run(memory_budget.govern_once(_Data(days), None, limit=lambda: 640.0, clock=lambda: 5.0, **kw))
        return dict(memory_budget.GOVERNOR)
    finally:
        memory_budget.GOVERNOR.clear()
        memory_budget.GOVERNOR.update(saved)


def test_a_cgroup_total_over_the_share_sheds_even_when_the_resident_set_is_low(tmp_path):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000, quiet=lambda _now: datetime(2026, 10, 1, 15, 30))
    for k in range(10):
        days._put((str(k), "minute", 0, datetime(2026, 10, 1).date()), _piece(100))
    state = _run(days, rss=lambda: 289 * 1024, cgroup=lambda: {"cgroup_working_set_mb": 593.0})
    assert state["sheds"] == 1 and days._candles == 500, "old: only the 289 MB resident set was read, no shed"
    assert state["basis"] == "cgroup" and state["last_cgroup_mb"] == 593.0 and state["last_rss_mb"] == 593.0


def test_a_low_cgroup_figure_changes_nothing_and_a_full_container_with_empty_caches_says_so_once(tmp_path, caplog):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000, quiet=lambda _now: datetime(2026, 10, 1, 15, 30))
    for k in range(10):
        days._put((str(k), "minute", 0, datetime(2026, 10, 1).date()), _piece(100))
    assert _run(days, rss=lambda: 289 * 1024, cgroup=lambda: {"cgroup_working_set_mb": 300.0})["sheds"] == 0
    assert days._candles == 1000
    empty = hd.HistoryDays(tmp_path / "e.sqlite3", max_memory_candles=1000, quiet=lambda _now: datetime(2026, 10, 1, 15, 30))
    with caplog.at_level(logging.WARNING, logger=memory_budget.__name__):
        state = _run(empty, rss=lambda: 289 * 1024,
                     cgroup=lambda: {"cgroup_working_set_mb": 593.0, "cgroup_anon_mb": 280.0, "cgroup_file_mb": 300.0})
    assert state["sheds"] == 0 and state["_noted_at"] == 5.0
    assert "no cache holds anything to let go" in caplog.text and "300 MB of file cache" in caplog.text


def test_the_health_memory_answer_carries_the_container_figures(monkeypatch):
    monkeypatch.setattr(memory_trim, "cgroup_mb", lambda root=memory_trim.CGROUP_ROOT: {"cgroup_total_mb": 593.0})

    class Data:
        kite = None
    assert memory_budget.report(Data(), None)["process"]["cgroup_total_mb"] == 593.0
