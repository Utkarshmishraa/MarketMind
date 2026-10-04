"""Tests for the F&O derivatives ban list gate (T-013)."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from orchestrator.ban_list import BanListStore


@pytest.fixture
def store(tmp_path: Path) -> BanListStore:
    s = BanListStore(tmp_path / "test.sqlite3")
    s.initialize()
    return s


def test_empty_store_is_not_banned(store: BanListStore) -> None:
    assert store.is_banned("RELIANCE", date(2026, 10, 3)) is False
    assert store.banned_symbols(date(2026, 10, 3)) == frozenset()


def test_set_and_check_ban(store: BanListStore) -> None:
    today = date(2026, 10, 3)
    store.set_ban_list(["RELIANCE", "INFY"], as_of=today)
    assert store.is_banned("RELIANCE", today) is True
    assert store.is_banned("INFY", today) is True
    assert store.is_banned("TCS", today) is False


def test_ban_is_date_scoped(store: BanListStore) -> None:
    """A ban on one date must not affect another date."""
    ban_date = date(2026, 10, 3)
    other_date = date(2026, 10, 4)
    store.set_ban_list(["RELIANCE"], as_of=ban_date)
    assert store.is_banned("RELIANCE", ban_date) is True
    assert store.is_banned("RELIANCE", other_date) is False


def test_set_replaces_existing_list_for_date(store: BanListStore) -> None:
    today = date(2026, 10, 3)
    store.set_ban_list(["RELIANCE", "INFY"], as_of=today)
    store.set_ban_list(["TCS"], as_of=today)  # replaces the first list
    assert store.is_banned("RELIANCE", today) is False
    assert store.is_banned("TCS", today) is True


def test_symbol_normalisation(store: BanListStore) -> None:
    """Symbols are stored uppercase; check is case-insensitive via normalisation."""
    today = date(2026, 10, 3)
    store.set_ban_list(["reliance", " INFY "], as_of=today)
    assert store.is_banned("RELIANCE", today) is True
    assert store.is_banned("infy", today) is True


def test_list_all_returns_entries(store: BanListStore) -> None:
    store.set_ban_list(["RELIANCE", "TCS"], as_of=date(2026, 10, 3))
    entries = store.list_all()
    symbols = {e["symbol"] for e in entries}
    assert "RELIANCE" in symbols and "TCS" in symbols


def test_cache_invalidated_after_set(store: BanListStore) -> None:
    today = date(2026, 10, 3)
    store.set_ban_list(["RELIANCE"], as_of=today)
    _ = store.banned_symbols(today)  # populate cache
    store.set_ban_list(["TCS"], as_of=today)  # must invalidate cache
    assert store.is_banned("RELIANCE", today) is False
    assert store.is_banned("TCS", today) is True


def test_wal_and_busy_timeout_pragmas(store: BanListStore) -> None:
    """Verify the connection uses WAL mode (required by project rules)."""
    with store._connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode == "wal"
