"""T-3028 (owner 6 Nov 2026): recorded ticks (market_minds/ticks) stay 5 TRADING days; an older day leaves only when its
Kite archive day verifies on D: with at least as many ticks and has the external-drive receipt Mirror-Archive.ps1
writes. Temp folders, real Parquet parts, a fixed clock; no network, no Kite. Old code: ticks were never deleted
(DEFAULT_RETENTION_DAYS ticks None) and a calendar-day limit was the only rule a caller could pass."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import pyarrow  # noqa: F401

import shared.session
from collector.store import ParquetStore
from collector.types import Tick
from shared.contracts import archive_copy

TODAY = date(2026, 10, 23)                     # Fri; Tue 20 Oct is a holiday; 5 sessions before: 22, 21, 19, 16, 15
CLOSED = {"2026-10-20"}
NOW = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def calendar(monkeypatch):
    real = shared.session.previous_session
    monkeypatch.setattr(shared.session, "previous_session",
                        lambda day, closed=None, schedule=None, **kw: real(day, CLOSED if closed is None else closed,
                                                                           schedule, **kw))


def ticks_day(store: ParquetStore, day: date, symbols=("NIFTY_50", "RELIANCE"), n=4) -> None:
    pa, pq = __import__("pyarrow"), __import__("pyarrow.parquet", fromlist=["x"])
    for sym in symbols:
        path = store.part_path("ticks", sym, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        start = datetime(day.year, day.month, day.day, 4, 0, tzinfo=timezone.utc)
        pq.write_table(pa.table({"seq": list(range(n)), "ltp": [100.0 + i for i in range(n)],
                                 "ts_recv": [start + timedelta(seconds=i) for i in range(n)]}), path)


def mirrored(outbox, day: date, ticks: int, receipt=True):
    folder = outbox / f"date={day.isoformat()}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ticks.parquet").write_bytes(b"archived ticks")
    sha = hashlib.sha256(b"archived ticks").hexdigest()
    (folder / "manifest.json").write_text(json.dumps({"files": [{"dataset": "ticks", "file": "ticks.parquet",
                                                                 "rows": ticks, "sha256": sha}]}), encoding="utf-8")
    if receipt:
        (folder / archive_copy.RECEIPT).write_text(json.dumps({
            "schema": archive_copy.RECEIPT_SCHEMA, "verified": True,
            "manifest_sha256": hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest()}), encoding="utf-8")


def days_on_disk(root):
    return sorted({p.name.split("=", 1)[1] for p in (root / "ticks").glob("symbol=*/date=*")})


def test_keeps_five_sessions_across_a_holiday_and_deletes_only_archived_older_days(tmp_path):
    store, outbox = ParquetStore(tmp_path / "mm"), tmp_path / "outbox"
    for d in (12, 13, 14, 15, 16, 19, 21, 22, 23):
        ticks_day(store, date(2026, 10, d))
    mirrored(outbox, date(2026, 10, 12), ticks=8)
    mirrored(outbox, date(2026, 10, 13), ticks=8, receipt=False)        # external copy not done yet
    mirrored(outbox, date(2026, 10, 14), ticks=7)                       # the archive holds fewer ticks than the store
    for d in (15, 16):
        mirrored(outbox, date(2026, 10, d), ticks=8)                    # archived, but inside the hot window
    rec = store.prune_ticks_archived(TODAY, 5, outbox, now=lambda: NOW)
    assert rec["oldest_kept"] == "2026-10-15"                           # a 5-calendar-day rule would have cut 15-17 Oct
    assert rec["removed"] == ["2026-10-12"]
    assert set(rec["kept"]) == {"2026-10-13", "2026-10-14"} and rec["ok"] is False
    assert "external-drive copy" in rec["kept"]["2026-10-13"] and "7 ticks rows" in rec["kept"]["2026-10-14"]
    assert days_on_disk(tmp_path / "mm") == ["2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19",
                                             "2026-10-21", "2026-10-22", "2026-10-23"]
    on_disk = json.loads((tmp_path / "mm" / "ticks" / "cleanup.json").read_text(encoding="utf-8"))
    assert on_disk["schema"] == "mm.ticks_cleanup.v1" and on_disk["removed"] == ["2026-10-12"]


def test_a_day_whose_archive_is_missing_stays(tmp_path):
    store = ParquetStore(tmp_path / "mm")
    ticks_day(store, date(2026, 10, 9))
    rec = store.prune_ticks_archived(TODAY, 5, tmp_path / "no-outbox", now=lambda: NOW)
    assert rec["removed"] == [] and "no archive of date=2026-10-09 on D:" in rec["kept"]["2026-10-09"]
    assert days_on_disk(tmp_path / "mm") == ["2026-10-09"]


def test_zero_keeps_every_day(tmp_path):
    store, outbox = ParquetStore(tmp_path / "mm"), tmp_path / "outbox"
    ticks_day(store, date(2026, 10, 9))
    mirrored(outbox, date(2026, 10, 9), ticks=8)
    assert store.prune_ticks_archived(TODAY, 0, outbox, now=lambda: NOW)["removed"] == []


def test_the_engine_runs_the_tick_rule_after_the_spool_clean_up():
    import inspect
    from collector import config, service
    src = inspect.getsource(service.Engine.clean_spool)
    assert src.index("clean_spool") < src.index("prune_ticks_archived") and "ticks_keep_sessions" in src
    assert config.load_config().data.ticks_keep_sessions == 5

def test_an_unarchived_weekend_or_holiday_is_kept_said_as_such_and_never_blocks_a_later_day(tmp_path):
    """Owner log Sat 14 Nov 2026: Sat 17 Oct (and the 20 Oct holiday) held ticks with no archive day. Each day is judged
    on its own: the archived 19 and 21 Oct leave, the off-session days stay (never deleted unarchived) with a reason
    that names them, until the nightly archive copies them (kite_archive.off_session_tick_days)."""
    store, outbox = ParquetStore(tmp_path / "mm"), tmp_path / "outbox"
    for d in (17, 19, 20, 21):
        ticks_day(store, date(2026, 10, d))
    for d in (19, 21):
        mirrored(outbox, date(2026, 10, d), ticks=8)
    rec = store.prune_ticks_archived(date(2026, 10, 30), 5, outbox, now=lambda: NOW)
    assert rec["oldest_kept"] == "2026-10-23" and rec["removed"] == ["2026-10-19", "2026-10-21"]
    assert set(rec["kept"]) == {"2026-10-17", "2026-10-20"}
    assert rec["kept"]["2026-10-17"].startswith("not a session (Sat 2026-10-17): 8 ticks recorded off-session")
    assert rec["kept"]["2026-10-20"].startswith("not a session (Tue 2026-10-20)")   # old code: only "no archive of ..."
    assert "no archive of date=2026-10-17 on D:" in rec["kept"]["2026-10-17"]
    assert days_on_disk(tmp_path / "mm") == ["2026-10-17", "2026-10-20"]
    # once the nightly archive has copied it and E: has the receipt, it leaves like any other day
    mirrored(outbox, date(2026, 10, 17), ticks=8)
    assert store.prune_ticks_archived(date(2026, 10, 30), 5, outbox, now=lambda: NOW)["removed"] == ["2026-10-17"]
