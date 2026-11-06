"""T-3028 (owner 6 Nov 2026): option-chain snapshots stay 5 TRADING days in snapshots.db; an older day leaves only when
its market-data archive verifies AND its Kite archive day on D: has the external-drive receipt (Mirror-Archive.ps1).
SIMULATED snapshots, temp folders and a fixed clock; no network, no Kite. Old code: a calendar-day cutoff (default 0 =
never), no external-drive check, and the ATM IV history lost a pruned day."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime

import pytest

import shared.session
from market_data import archive
from market_data.options import IST
from market_data.tests.test_archive import record
from shared.contracts import archive_copy

# Fri 23 Oct 2026, 16:00 IST. Closed: Tue 20 Oct (NSE holiday, Dussehra). Five sessions before 23 Oct: 22, 21, 19, 16, 15
NOW = datetime(2026, 10, 23, 16, 0, tzinfo=IST)
CLOSED = {"2026-10-20"}


def mirrored_day(outbox, day, rows=None, receipt=True, tamper=False):
    """A Kite archive day as kite_archive writes it, with Mirror-Archive.ps1's receipt (manifest SHA-256)."""
    folder = outbox / f"date={day}"
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for name, n in (rows or {}).items():
        path = folder / f"{name}.parquet"
        path.write_bytes(f"{name} {n}".encode())
        files.append({"dataset": name, "file": path.name, "rows": n, "bytes": path.stat().st_size,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    (folder / "manifest.json").write_text(json.dumps({"date": day, "files": files}), encoding="utf-8")
    if receipt:
        sha = hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest()
        (folder / archive_copy.RECEIPT).write_text(json.dumps({"schema": archive_copy.RECEIPT_SCHEMA, "verified": True,
                                                               "manifest_sha256": sha}), encoding="utf-8")
    if tamper and files:
        (folder / files[0]["file"]).write_bytes(b"changed")
    return folder


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("INSIGHT_DATA_CACHE", str(tmp_path / "data"))
    monkeypatch.delenv("MIA_ARCHIVE_DIR", raising=False)
    monkeypatch.setenv("MIA_MINUTE_HISTORY_DIR", str(tmp_path / "bars"))
    monkeypatch.delenv("INSIGHT_ARCHIVE_REQUIRED", raising=False)
    monkeypatch.delenv("INSIGHT_SNAPSHOT_DAYS", raising=False)
    monkeypatch.setenv(archive_copy.OUTBOX_ENV, str(tmp_path / "outbox"))
    real = shared.session.previous_session
    monkeypatch.setattr(shared.session, "previous_session",
                        lambda day, closed=None, schedule=None, **kw: real(day, CLOSED if closed is None else closed,
                                                                           schedule, **kw))
    return archive.default_store(), tmp_path / "outbox"


def _days(store):
    with store.connect() as conn:
        return sorted({d for (d,) in conn.execute("SELECT DISTINCT substr(captured_at,1,10) FROM chain_snapshots")})


def test_the_hot_window_counts_sessions_across_a_holiday_and_a_weekend():
    assert shared.session.oldest_kept_session(date(2026, 10, 23), 5, CLOSED) == date(2026, 10, 15)
    assert shared.session.oldest_kept_session(date(2026, 10, 26), 5, CLOSED) == date(2026, 10, 16)   # a Monday
    assert shared.session.oldest_kept_session(date(2026, 10, 23), 0, CLOSED) == date(2026, 10, 23)


def test_default_keeps_five_sessions_and_deletes_older_days_with_both_copies(env):
    store, outbox = env
    for day in ("2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-22"):
        record(store, day)
        archive.archive_day(day, now=NOW)
        mirrored_day(outbox, day, {"oi_chain": 6, "index_snapshots": 3})
    assert store.prune(NOW) == 12                       # 13 and 14 Oct (2 symbols x 3 minutes each)
    # 15 Oct is the 5th session before Fri 23 Oct (20 Oct holiday, 17-18 weekend): a 5-calendar-day rule had cut it
    assert _days(store) == ["2026-10-15", "2026-10-16", "2026-10-22"]


def test_a_day_without_its_external_drive_copy_stays_and_says_why(env, caplog):
    store, outbox = env
    for day in ("2026-10-12", "2026-10-13", "2026-10-14"):
        record(store, day)
        archive.archive_day(day, now=NOW)
    mirrored_day(outbox, "2026-10-12", {"oi_chain": 6, "index_snapshots": 3})
    mirrored_day(outbox, "2026-10-13", {"oi_chain": 6, "index_snapshots": 3}, receipt=False)   # E: not done yet
    mirrored_day(outbox, "2026-10-14", {"oi_chain": 6, "index_snapshots": 3}, tamper=True)     # D: copy damaged
    with caplog.at_level("WARNING"):
        assert store.prune(NOW) == 6
    assert _days(store) == ["2026-10-13", "2026-10-14"]
    text = caplog.text
    assert "2026-10-13: no verified external-drive copy" in text and "2026-10-14" in text and "checksum" in text


def test_the_external_rule_holds_even_without_the_market_data_archive_requirement(env, monkeypatch):
    store, outbox = env
    monkeypatch.setenv("INSIGHT_ARCHIVE_REQUIRED", "off")
    record(store, "2026-10-12")
    assert store.prune(NOW) == 0
    mirrored_day(outbox, "2026-10-12", {"oi_chain": 5, "index_snapshots": 3})   # fewer rows than the store holds
    assert store.prune(NOW) == 0
    mirrored_day(outbox, "2026-10-12", {"oi_chain": 6, "index_snapshots": 3})
    assert store.prune(NOW) == 6


def test_a_pruned_day_keeps_its_atm_iv_in_the_history(env):
    store, outbox = env
    for day in ("2026-10-12", "2026-10-22"):
        record(store, day)
        archive.archive_day(day, now=NOW)
        mirrored_day(outbox, day, {"oi_chain": 6, "index_snapshots": 3})
    before = store.atm_iv_history("NIFTY", "2026-10-23")
    assert [d for d, _ in before] == ["2026-10-12", "2026-10-22"]
    store.prune(NOW)
    assert _days(store) == ["2026-10-22"]
    assert store.atm_iv_history("NIFTY", "2026-10-23") == before


# --- lead review 6 Nov 2026 -------------------------------------------------------------------------------------
class _Store:
    def __init__(self, path, fail=False):
        self.path, self.fail, self.calls, self.last_prune = path, fail, 0, None

    def prune(self, now):
        self.calls += 1
        if self.fail:
            raise OSError("disk busy")
        self.last_prune = {"removed": ["2026-10-12"], "kept": {"2026-10-13": "no verified external-drive copy"}}
        return 6


def _recorder(tmp_path, monkeypatch, held, fail=False):
    from market_data.snapshots import Recorder
    monkeypatch.setattr(shared.session, "change_freeze", lambda now, *a, **k: {"held": held})
    return Recorder(None, _Store(tmp_path / "snapshots.db", fail))


def test_the_prune_never_runs_inside_the_change_freeze(tmp_path, monkeypatch):
    import asyncio
    rec = _recorder(tmp_path, monkeypatch, held=True)

    async def go():
        return rec.maybe_start_prune(datetime(2026, 10, 23, 10, 30, tzinfo=IST))
    assert asyncio.run(go()) is None and rec.store.calls == 0


def test_the_prune_runs_in_its_own_task_and_records_its_result(tmp_path, monkeypatch):
    import asyncio
    rec = _recorder(tmp_path, monkeypatch, held=False)

    async def go():
        task = rec.maybe_start_prune(NOW)
        assert task is not None and not task.done()          # started, not awaited by the caller
        await task
        return rec.maybe_start_prune(NOW)                     # once a day
    assert asyncio.run(go()) is None and rec.store.calls == 1
    record = json.loads((tmp_path / "snapshot-prune.json").read_text(encoding="utf-8"))
    assert record["removed"] == ["2026-10-12"] and record["ok"] is False
    assert record["failed"][0]["day"] == "2026-10-13" and "external-drive" in record["failed"][0]["error"]


def test_a_failed_prune_is_recorded_once_and_not_retried_every_minute(tmp_path, monkeypatch):
    import asyncio
    rec = _recorder(tmp_path, monkeypatch, held=False, fail=True)

    async def go():
        await rec.maybe_start_prune(NOW)
        return rec.maybe_start_prune(NOW.replace(minute=1))
    assert asyncio.run(go()) is None and rec.store.calls == 1
    record = json.loads((tmp_path / "snapshot-prune.json").read_text(encoding="utf-8"))
    assert record["ok"] is False and "OSError: disk busy" in record["failed"][0]["error"]


def test_the_recording_loop_never_awaits_the_prune():
    import inspect
    from market_data.snapshots import Recorder
    src = inspect.getsource(Recorder.run)
    assert "self.maybe_start_prune(now)" in src and "await asyncio.to_thread(self.store.prune" not in src


def test_a_dataset_the_live_store_did_not_hold_is_not_required(env):
    _, outbox = env
    mirrored_day(outbox, "2026-10-12", {"oi_chain": 6})           # no index snapshots that day, none archived
    assert archive_copy.external_copy_blocker("2026-10-12", {"oi_chain": 6, "index_snapshots": 0}, outbox) is None
    assert "has no index_snapshots" in archive_copy.external_copy_blocker(
        "2026-10-12", {"oi_chain": 6, "index_snapshots": 3}, outbox)


def test_zero_keeps_every_day(env, monkeypatch):
    store, outbox = env
    monkeypatch.setenv("INSIGHT_SNAPSHOT_DAYS", "0")
    record(store, "2026-10-12")
    archive.archive_day("2026-10-12", now=NOW)
    mirrored_day(outbox, "2026-10-12", {"oi_chain": 6, "index_snapshots": 3})
    assert store.prune(NOW) == 0
