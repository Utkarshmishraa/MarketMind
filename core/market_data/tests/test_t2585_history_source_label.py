"""T-2585 (honest data): the Options history head names the source its snapshots were recorded from. A SIMULATED
sample (the local copy's made-up set) or a REPLAY copy keeps its own label; only Kite snapshots are ever called Kite.

Old code: _head always answered provider KITE, source KITE_LIVE / KITE_CLOSED, so a SIMULATED sample read as Kite (and,
inside the session with fresh stamps, as live). Fixed clock via a stubbed session; no store, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from market_data import history_api
from shared.session import IST


@pytest.fixture
def market_open(monkeypatch):
    monkeypatch.setattr(history_api, "market_session", lambda: {"is_market_open": True})


def heads(source: str, minutes_ago: int = 0) -> list[dict]:
    at = (datetime.now(IST) - timedelta(minutes=minutes_ago)).isoformat()
    return [{"id": 1, "at": at, "spot": 25000.0, "atm": 25000.0, "expiry": "2026-11-04", "source": source}]


@pytest.mark.parametrize("source", ["SIMULATED", "KITE_REPLAY", "REPLAY"])
def test_a_simulated_or_replayed_snapshot_is_never_labelled_kite_or_live(market_open, source):
    head = history_api._head("NIFTY", "2026-11-02", "OK", None, heads(source))
    assert head["source"] == source and "LIVE" not in head["source"]
    assert head["provider"] in ("SIMULATED", "REPLAY")
    if source == "SIMULATED":
        assert head["provider"] == "SIMULATED"


def test_a_mixed_day_with_any_simulated_snapshot_is_labelled_simulated(market_open):
    both = heads("KITE_LIVE") + heads("SIMULATED")
    head = history_api._head("NIFTY", "2026-11-02", "OK", None, both)
    assert head["source"] == "SIMULATED" and head["provider"] == "SIMULATED"


def test_kite_snapshots_keep_the_kite_labels(market_open):
    assert history_api._head("NIFTY", "2026-11-02", "OK", None, heads("KITE_LIVE"))["source"] == "KITE_LIVE"
    old = history_api._head("NIFTY", "2026-11-02", "OK", None, heads("KITE_CLOSED", minutes_ago=30))
    assert old["source"] == "KITE_CLOSED" and old["provider"] == "KITE"
    assert history_api._head("NIFTY", None, "NO_DATA", "none", [])["provider"] == "KITE"
