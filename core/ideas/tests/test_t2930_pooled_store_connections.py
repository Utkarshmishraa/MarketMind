"""T-2930 / T-3052 / T-3054 / T-3055 (Desk reads 1-3 s in session 4-6 Nov while the same reads take 1-6 ms alone).

Root cause, measured on the 8 Nov copy of the live database: every IdeaStore / Inbox call opened its own SQLite
connection (mkdir, connect, two PRAGMAs, commit, close). Each of those C calls hands the GIL away, and while the pass's
threads run Python each hand-back waits up to the 5 ms switch interval, so a read's set-up, not its query, was most of
its time (three busy threads: inbox items(100) p50 348 -> 85 ms, counts + pending 542 -> 174 ms, get 236 -> 6 ms).
The stores now use the thread's pooled connection (shared.observability.sqlite_pool) and still publish their change
hints only after a commit. Old code: one new sqlite3 connection per call. No Kite, no network, no orders."""
from __future__ import annotations

import sqlite3
import threading

import pytest

from ideas import events as change_events
from ideas.ideas.store import IdeaStore


class _Bus:
    def __init__(self) -> None:
        self.changes: list[tuple[str, list]] = []

    def change(self, type_: str, ids, **_extra) -> None:
        self.changes.append((type_, list(ids)))


def _opened(monkeypatch) -> list[str]:
    opened: list[str] = []
    real = sqlite3.connect

    def counting(*args, **kwargs):
        opened.append(str(args[0] if args else kwargs.get("database")))
        return real(*args, **kwargs)
    monkeypatch.setattr(sqlite3, "connect", counting)
    return opened


def test_repeated_store_and_inbox_reads_on_one_thread_open_one_connection(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    result: dict = {}

    def reads() -> None:   # a worker thread of its own, like asyncio.to_thread: no pooled connection yet
        opened = _opened(monkeypatch)
        store.initialize()
        for _ in range(5):
            store.inbox.items(limit=100)
            store.inbox.counts()
            store.inbox.pending_by_segment()
            store.inbox.get("missing")
            store.ideas(limit=50)
        # this store's file only: a background thread left by another test may open its own database meanwhile
        result["opened"] = [path for path in opened if path == str(store.database_path)]
    worker = threading.Thread(target=reads)
    worker.start()
    worker.join()
    # old code: one connection per call (26 here); now the thread's one pooled connection
    assert len(result["opened"]) == 1, result["opened"]


def test_change_hints_are_published_after_commit_and_dropped_on_rollback(tmp_path):
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    bus = _Bus()
    with store.connect() as conn:
        change_events.note(conn, bus, "idea_state_changed", ["a"])
        assert bus.changes == []   # not before the commit
    assert bus.changes == [("idea_state_changed", ["a"])]

    with pytest.raises(RuntimeError):
        with store.connect() as conn:
            conn.execute("INSERT INTO idea_annotations (idea_id, kind, note, created_at) VALUES ('x', 'k', 'n', 't')")
            change_events.note(conn, bus, "idea_state_changed", ["b"])
            raise RuntimeError("rolled back")
    assert bus.changes == [("idea_state_changed", ["a"])]   # the rolled-back hint is never published
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM idea_annotations").fetchone()[0] == 0
    with store.connect() as conn:   # the next checkout carries no hint left from the rolled-back one
        pass
    assert bus.changes == [("idea_state_changed", ["a"])]


def test_a_nested_checkout_keeps_its_own_transaction(tmp_path):
    """An Inbox call inside an open IdeaStore block (same file, same thread) gets its own connection, as before."""
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as outer:
        outer.execute("INSERT INTO idea_annotations (idea_id, kind, note, created_at) VALUES ('x', 'k', 'n', 't')")
        with store.inbox.connect() as inner:
            assert inner is not outer
            assert inner.execute("SELECT COUNT(*) FROM idea_annotations").fetchone()[0] == 0   # not committed yet
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM idea_annotations").fetchone()[0] == 1
