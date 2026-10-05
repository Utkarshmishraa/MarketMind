"""Committee 5 Oct (areas 1, 2, 3, 5) closing tests: findings F-01-02 and others (see docs/reviews/2026-10/11b)."""
from __future__ import annotations

from pathlib import Path

from replay_lab.tools import live_session_recorder as rec


def test_second_recorder_cannot_take_the_same_day(tmp_path: Path):
    log = tmp_path / "session_log.jsonl"
    first = rec.acquire_single_instance(log)
    assert first is not None
    assert rec.acquire_single_instance(log) is None      # F-01-02: a duplicate recorder is refused
    first.close()
    again = rec.acquire_single_instance(log)             # released with the process/handle
    assert again is not None
    again.close()


def test_ban_list_default_day_is_the_ist_date(tmp_path, monkeypatch):
    """F-7: with no date the store answers for the IST trading day, not the host's local date."""
    from datetime import date
    from orchestrator import ban_list
    store = ban_list.BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    store.set_ban_list(["SAIL"], date(2026, 10, 5))
    monkeypatch.setattr(ban_list, "ist_today", lambda: date(2026, 10, 5))
    assert store.is_banned("sail")                      # default day = the (patched) IST today
    monkeypatch.setattr(ban_list, "ist_today", lambda: date(2026, 10, 6))
    store._cache = None
    assert not store.is_banned("sail")
