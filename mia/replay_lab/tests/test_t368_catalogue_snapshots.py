import json
from datetime import datetime, timezone

import pytest

from replay_lab.tools import catalogue
from replay_lab import staged_replay
from replay_lab import replay_ideas
from replay_lab.backtest.data import Cache, total_market_symbols
from orchestrator.ideas.series import Bar, IST
from orchestrator.ideas import simulate
from datetime import date, time


def _snapshot(at: str, token: int) -> dict:
    return {
        "fetched_at": at,
        "rows": [{
            "tradingsymbol": f"TEST26OCT100CE{token}", "instrument_token": token, "name": "TEST",
            "expiry": "2026-10-29", "strike": 100, "option_type": "CE", "lot_size": 50,
        }],
    }


def test_archived_catalogue_snapshot_is_immutable(tmp_path, monkeypatch):
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", tmp_path / "snapshots")
    first = _snapshot("2026-10-09T10:00:00+00:00", 9)

    path = catalogue._archive_snapshot(first)

    assert json.loads(path.read_text(encoding="utf-8")) == first
    assert catalogue._archive_snapshot(first) == path
    with pytest.raises(FileExistsError, match="immutable"):
        catalogue._archive_snapshot(_snapshot("2026-10-09T10:00:00+00:00", 99))


def test_replay_catalogue_selects_newest_snapshot_not_after_cutoff(tmp_path, monkeypatch):
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", snapshots)
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    (snapshots / "nfo_options_20261008T100000.000000Z.json").write_text(
        json.dumps(_snapshot("2026-10-08T10:00:00+00:00", 8)), encoding="utf-8")
    (snapshots / "nfo_options_20261009T100000.000000Z.json").write_text(
        json.dumps(_snapshot("2026-10-09T10:00:00+00:00", 9)), encoding="utf-8")
    # The compatibility/current file is newer than the replay and must not shadow the archive.
    (tmp_path / "nfo_options.json").write_text(
        json.dumps(_snapshot("2026-10-10T10:00:00+00:00", 10)), encoding="utf-8")

    contracts = catalogue.load_contracts("TEST", as_of=datetime(2026, 10, 9, 10, 0, tzinfo=timezone.utc))

    assert [contract.instrument_token for contract in contracts] == [9]


def test_replay_catalogue_is_unavailable_when_every_snapshot_is_from_the_future(tmp_path, monkeypatch):
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", snapshots)
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    (tmp_path / "nfo_options.json").write_text(
        json.dumps(_snapshot("2026-10-10T10:00:00+00:00", 10)), encoding="utf-8")

    assert catalogue.load_contracts("TEST", as_of=datetime(2026, 10, 9, 10, 0, tzinfo=timezone.utc)) == []


def test_replay_universe_uses_the_last_member_snapshot_at_or_before_cutoff(tmp_path, monkeypatch):
    directory = tmp_path / "catalogue"
    snapshots = directory / "snapshots"
    snapshots.mkdir(parents=True)
    monkeypatch.setattr(replay_ideas, "DATA", tmp_path)
    (snapshots / "nifty_total_market_20261008T100000.000000Z.json").write_text(json.dumps({
        "fetched_at": "2026-10-08T10:00:00+00:00", "rows": [{"symbol": "AAA", "industry": "IT"}],
    }), encoding="utf-8")
    (directory / "nifty_total_market.json").write_text(json.dumps({
        "fetched_at": "2026-10-10T10:00:00+00:00", "rows": [{"symbol": "BBB", "industry": "AUTO"}],
    }), encoding="utf-8")

    assert set(replay_ideas.members(as_of=datetime(2026, 10, 9, 10, tzinfo=timezone.utc))) == {"AAA"}


def test_backtest_contract_cache_reads_the_session_snapshot(tmp_path):
    snapshots = tmp_path / "catalogue" / "snapshots"
    snapshots.mkdir(parents=True)
    (snapshots / "nfo_options_20261008T100000.000000Z.json").write_text(
        json.dumps(_snapshot("2026-10-08T10:00:00+00:00", 8)), encoding="utf-8")
    (tmp_path / "catalogue" / "nfo_options.json").write_text(
        json.dumps(_snapshot("2026-10-10T10:00:00+00:00", 10)), encoding="utf-8")
    cache = Cache(tmp_path, {})

    contracts = cache.contracts(as_of=datetime(2026, 10, 9, 10, tzinfo=timezone.utc))

    assert [contract.instrument_token for contract in contracts["TEST"]] == [8]


def test_backtest_total_market_universe_obeys_catalogue_cutoff(tmp_path):
    snapshots = tmp_path / "catalogue" / "snapshots"
    snapshots.mkdir(parents=True)
    (snapshots / "nifty_total_market_20261008T100000.000000Z.json").write_text(json.dumps({
        "fetched_at": "2026-10-08T10:00:00+00:00", "rows": [{"symbol": "AAA"}],
    }), encoding="utf-8")
    (tmp_path / "catalogue" / "nifty_total_market.json").write_text(json.dumps({
        "fetched_at": "2026-10-10T10:00:00+00:00", "rows": [{"symbol": "BBB"}],
    }), encoding="utf-8")
    config = {"fetch": {"total_market_catalogue": "catalogue/nifty_total_market.json"}}

    assert total_market_symbols(tmp_path, config, as_of=datetime(2026, 10, 9, 10, tzinfo=timezone.utc)) == ["AAA"]


def test_replay_catalogue_requires_a_timezone_aware_cutoff():
    with pytest.raises(ValueError, match="timezone"):
        catalogue.load_contracts("TEST", as_of=datetime(2026, 10, 9, 10, 0))


def test_staged_replay_refuses_to_fall_forward_to_a_future_catalogue(monkeypatch):
    session = date(2026, 10, 9)
    daily = [Bar(datetime.combine(date(2026, 10, 8), time(15, 30), IST), 100, 101, 99, 100, 10)]
    minute = [Bar(datetime.combine(session, time(9, 15), IST), 100, 101, 99, 100, 10)]
    monkeypatch.setattr(staged_replay, "underlying_daily", lambda _: daily)
    monkeypatch.setattr(staged_replay, "underlying_minutes", lambda _: minute)
    monkeypatch.setattr(staged_replay, "daily_contexts", lambda *_: [type("Context", (), {"session": daily[0].session})()])
    requested = []

    def no_snapshot(underlying, *, as_of):
        requested.append((underlying, as_of))
        return []

    monkeypatch.setattr(staged_replay, "load_contracts", no_snapshot)
    with pytest.raises(ValueError, match="refusing a replay that would use a later catalogue"):
        staged_replay.run([session], ["TEST"], {}, None)

    assert requested == [("TEST", datetime.combine(session, time(9, 15), IST))]


def test_equity_replay_limits_new_entries_to_point_in_time_membership(monkeypatch):
    sessions = [date(2026, 10, 7), date(2026, 10, 8), date(2026, 10, 9)]
    contexts = [type("Context", (), {"session": session})() for session in sessions]
    bars = [Bar(datetime.combine(session, time(9, 15), IST), 100, 101, 99, 100, 10)
            for session in sessions[1:]]
    evaluated = []
    monkeypatch.setattr(simulate, "find_setups", lambda prev, params: evaluated.append(prev.session) or [])

    simulate.simulate_equity("TEST", bars, bars, 5, sessions[1:], {}, contexts=contexts,
                             eligible_sessions={sessions[1]})

    assert evaluated == [sessions[0]]
