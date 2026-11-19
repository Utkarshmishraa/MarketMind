import json
from datetime import datetime, timezone

import pytest

from backtest.tools import catalogue
from backtest import replay_ideas
from backtest.core.data import Cache, total_market_symbols
from shared.contracts.bar import Bar
from shared.session import IST
from ideas.ideas import simulate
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


def test_t4103_an_identical_same_day_snapshot_is_not_written_again(tmp_path, monkeypatch):
    """T-4103 (Kite request audit 18 Nov 2026): every run wrote a full copy named by its microsecond fetched_at, also
    when no row had changed (up to 12 copies of one index list on 17 Oct). Old code: three files after the first three
    calls below. The point-in-time reads stay as they were."""
    snapshots = tmp_path / "snapshots"
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", snapshots)
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    files = lambda: sorted(p.name for p in snapshots.glob("nfo_options_*.json"))   # noqa: E731
    token = lambda at: [c.instrument_token for c in catalogue.load_contracts("TEST", as_of=at)]   # noqa: E731
    utc = lambda day, hh: datetime(2026, 10, day, hh, 0, tzinfo=timezone.utc)   # noqa: E731

    first = catalogue._archive_snapshot(_snapshot("2026-10-09T04:00:00+00:00", 9))
    for later in ("2026-10-09T05:00:00+00:00", "2026-10-09T09:30:00+00:00"):
        assert catalogue._archive_snapshot(_snapshot(later, 9)) == first          # the same rows: the day's snapshot
    assert files() == ["nfo_options_20261009T040000.000000Z.json"]
    assert token(utc(9, 10)) == [9]

    # the rows changed, then changed back the same day: each change is its own snapshot (what was known when)
    changed = catalogue._archive_snapshot(_snapshot("2026-10-09T10:00:00+00:00", 10))
    back = catalogue._archive_snapshot(_snapshot("2026-10-09T11:00:00+00:00", 9))
    assert len({first, changed, back}) == 3 and len(files()) == 3
    assert (token(utc(9, 9)), token(utc(9, 10)), token(utc(9, 12))) == ([9], [10], [9])

    # the next IST day always gets its first snapshot, identical or not (18:45 UTC is 00:15 IST on the 10th)
    assert ist_date(utc(9, 18)) == date(2026, 10, 9)
    next_day = catalogue._archive_snapshot(_snapshot("2026-10-09T18:45:00+00:00", 9))
    assert next_day != back and len(files()) == 4
    assert catalogue._archive_snapshot(_snapshot("2026-10-09T20:00:00+00:00", 9)) == next_day and len(files()) == 4

    # another list's files are never taken for this one's, and the immutable rule is unchanged
    other = catalogue._archive_snapshot(_snapshot("2026-10-09T20:30:00+00:00", 9), "nfo_options_extra")
    assert other.name == "nfo_options_extra_20261009T203000.000000Z.json" and len(files()) == 5
    assert catalogue._archive_snapshot(_snapshot("2026-10-09T21:00:00+00:00", 9)) == next_day
    with pytest.raises(FileExistsError, match="immutable"):
        catalogue._archive_snapshot(_snapshot("2026-10-09T04:00:00+00:00", 99))


def ist_date(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def test_t4154_a_replay_reads_only_its_own_lists_snapshots(tmp_path, monkeypatch):
    """T-4154 (19 Nov 2026): the snapshot files of one list were found with the glob `<name>_*.json`, which also
    matches a list whose name only begins with this one (`nfo_options_weekly_...` for `nfo_options`). Old code: the
    replay below is handed the other list's newer rows (token 77), and the same-day check compares against them."""
    snapshots = tmp_path / "snapshots"
    monkeypatch.setattr(catalogue, "SNAPSHOT_DIR", snapshots)
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    own = catalogue._archive_snapshot(_snapshot("2026-10-09T04:00:00+00:00", 9))
    other = catalogue._archive_snapshot(_snapshot("2026-10-09T05:00:00+00:00", 77), name="nfo_options_weekly")
    assert other.name == "nfo_options_weekly_20261009T050000.000000Z.json"
    cutoff = datetime(2026, 10, 9, 6, 0, tzinfo=timezone.utc)
    assert catalogue._snapshot_as_of(cutoff, tmp_path)["rows"][0]["instrument_token"] == 9
    assert catalogue._snapshot_as_of(cutoff, tmp_path, name="nfo_options_weekly")["rows"][0]["instrument_token"] == 77
    assert [p.name for p in catalogue._snapshots_of(snapshots, "nfo_options")] == [own.name]
    # the same-day check of the short-named list compares with its own newest snapshot, not the other list's
    assert catalogue._archive_snapshot(_snapshot("2026-10-09T05:30:00+00:00", 9)) == own
