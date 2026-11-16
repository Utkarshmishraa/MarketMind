"""DB audit 17 Nov 2026: the System slow list's first read after a restart read the whole window of service request
rows (100,000 rows, 525 ms of JSON work in SQLite on the 16 Nov copy). The settled rows are now kept in a file beside
the observability store, so the first read after a restart fetches only the rows since the file's cut, and answers the
same as a full read.

Fails on the old code: a fresh Operations (a restart) fetches rows since the start of the long window.
SIMULATED rows, no network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ideas import operations
from ideas.tests.test_t1696_slow_list_incremental import _ops, _post, _request, _spy


def _strip(model):
    return [(i["id"], i["recent"], i["day"], i["incident"]) for i in model["items"]], model["samples"]


def test_the_first_read_after_a_restart_fetches_only_the_rows_since_the_kept_cut(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    path = tmp_path / "ops.db"
    ops, client = _ops(path)
    _post(ops, client, [_request(i, 180, 1200) for i in range(25)] + [_request(i, 600, 900, "/api/market/indices")
                                                                       for i in range(25)])
    ops.warm_slow()                                       # the worker's start-up read keeps the settled rows
    assert (path.parent / operations.SLOW_SETTLED_FILE).exists()
    _post(ops, client, [_request(i, 1, 1300) for i in range(25)])

    restarted, _ = _ops(path)                             # a new process over the same store
    since = _spy(monkeypatch)
    now = datetime.now(timezone.utc)
    first = restarted.slow(now=now)
    oldest = now - timedelta(minutes=20)
    assert since and all(s >= oldest for s in since), f"the first read fetched rows since {min(since)}"
    monkeypatch.undo()
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    (path.parent / operations.SLOW_SETTLED_FILE).unlink()
    full, _ = _ops(path)
    assert _strip(first) == _strip(full.slow(now=now))    # the same answer as the full read
    assert {i["id"] for i in first["items"]} == {"INSIGHT_DATA /api/market/quotes",    # the kept rows still count
                                                 "INSIGHT_DATA /api/market/indices"}


def test_an_unreadable_or_other_shaped_file_falls_back_to_the_full_read(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    path = tmp_path / "ops.db"
    ops, client = _ops(path)
    _post(ops, client, [_request(i, 180, 1200) for i in range(25)])
    (path.parent / operations.SLOW_SETTLED_FILE).write_bytes(b"not a kept file")
    since = _spy(monkeypatch)
    now = datetime.now(timezone.utc)
    body = ops.slow(now=now)
    assert since and min(since) <= now - timedelta(hours=1)          # the whole window was read
    assert [i["id"] for i in body["items"]] == ["INSIGHT_DATA /api/market/quotes"]
