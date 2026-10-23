"""T-1551 tick spool retention: the live spool held 17-23 Oct (1.3 GB) against its 3-day rule because the clean-up
ran only inside ``end_session`` and pruned only days that end of day had compacted. Weekend ticks (17, 18 Oct) and a
day the engine was not running at the close (20 Oct) never got a ``.compacted`` marker, so they were kept forever, and
no day was cleaned on a day without a session. Now ``clean_spool`` runs once a day on every day, late-compacts those
days through the store's verified compaction, prunes, and records the run for System > Storage."""
from __future__ import annotations

import asyncio
import json
import types
from datetime import date, datetime, timedelta, timezone

import pytest

from signal_engine import service
from signal_engine.bars import IST
from signal_engine.spool import COMPACTED_MARKER, SpoolWriter, clean_spool, cleanup_path, mark_compacted, prune_spool
from signal_engine.types import Tick

NOW = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)           # Saturday 11:30 IST
SAT = date(2026, 10, 24)


def spool_day(root, day: date, n: int = 3) -> None:
    w = SpoolWriter(root, fsync_every_s=0)
    start = datetime(day.year, day.month, day.day, 11, 0, tzinfo=IST)
    w.append_many([Tick(5, "X", None, (start + timedelta(seconds=i)).astimezone(timezone.utc), 100.0 + i, None, 1, None)
                   for i in range(n)])
    w.close()


def live_like(root) -> None:
    """The live spool of 24 Oct: 17, 18 (weekend ticks) and 20 never compacted, 21-23 compacted by end of day."""
    for d in (17, 18, 20, 21, 22, 23):
        spool_day(root, date(2026, 10, d))
    for d in (21, 22, 23):
        mark_compacted(root, date(2026, 10, d))


def test_tick_spool_retention_old_prune_kept_uncompacted_days_forever(tmp_path):
    """The old behaviour, still true of prune_spool alone: it never deletes an uncompacted day."""
    live_like(tmp_path)
    r = prune_spool(tmp_path, SAT, keep_days=3)
    assert r["removed"] == [] and r["kept_uncompacted"] == ["2026-10-17", "2026-10-18", "2026-10-20"]


def test_tick_spool_retention_clean_spool_compacts_late_then_prunes_and_records(tmp_path):
    live_like(tmp_path)
    compacted = []

    def compact(day):                                   # the store's compaction marks the day once verified
        compacted.append(day.isoformat())
        mark_compacted(tmp_path, day)

    rec = clean_spool(tmp_path, SAT, 3, compact, now=lambda: NOW)
    assert compacted == ["2026-10-17", "2026-10-18", "2026-10-20"]     # 21-23 are within the rule: untouched
    days = sorted(p.name for p in (tmp_path / "spool").iterdir() if p.is_dir())
    assert days == ["2026-10-21", "2026-10-22", "2026-10-23"]
    assert rec["removed"] == ["2026-10-17", "2026-10-18", "2026-10-20"] and rec["ok"] is True
    on_disk = json.loads(cleanup_path(tmp_path).read_text(encoding="utf-8"))
    assert on_disk == rec and on_disk["at"] == NOW.isoformat() and on_disk["keep_days"] == 3


def test_tick_spool_retention_failed_compaction_keeps_the_day_and_says_so(tmp_path):
    live_like(tmp_path)

    def compact(day):
        if day == date(2026, 10, 20):
            raise RuntimeError("tick compaction mismatch for X: 2 != 3")
        mark_compacted(tmp_path, day)

    rec = clean_spool(tmp_path, SAT, 3, compact, now=lambda: NOW)
    assert (tmp_path / "spool" / "2026-10-20").is_dir() and not (tmp_path / "spool" / "2026-10-20" / COMPACTED_MARKER).exists()
    assert rec["ok"] is False and rec["failed"][0]["day"] == "2026-10-20" and "mismatch" in rec["failed"][0]["error"]
    assert rec["kept_uncompacted"] == ["2026-10-20"] and "2026-10-17" in rec["removed"]


def test_tick_spool_retention_compaction_with_no_valid_tick_marks_the_day(tmp_path):
    d = tmp_path / "spool" / "2026-10-17"
    d.mkdir(parents=True)
    (d / "ticks-11.ndjson").write_bytes(b"garbage\n")
    rec = clean_spool(tmp_path, SAT, 3, lambda day: {}, now=lambda: NOW)    # verified: nothing readable to keep
    assert rec["removed"] == ["2026-10-17"] and not d.exists()


def test_tick_spool_retention_real_compaction_writes_parquet_before_delete(tmp_path):
    pytest.importorskip("pyarrow")
    from signal_engine.store import ParquetStore
    spool_day(tmp_path, date(2026, 10, 17), n=4)
    store = ParquetStore(tmp_path)
    rec = clean_spool(tmp_path, SAT, 3, store.compact_ticks, now=lambda: NOW)
    assert rec["removed"] == ["2026-10-17"] and store.part_path("ticks", "X", date(2026, 10, 17)).is_file()


# -- the engine runs it once a day, every day ------------------------------------------------------------------------------
def tick_stub(cfg, clock, *, session_day=None, eod_done=None):
    calls = []
    stub = types.SimpleNamespace(cfg=cfg, calendar={}, now=lambda: clock[0], session_day=session_day, eod_done=eod_done,
                                 last_flush=1e18, disk={}, spool_cleaned=None, _mods={"spool": object()})

    async def clean(day):
        stub.spool_cleaned = day
        calls.append((clock[0], day))

    async def nothing(*_a):
        return None
    stub.clean_spool, stub.start_session, stub.end_session, stub.flush_bars = clean, nothing, nothing, nothing
    return stub, calls


def run_ticks(stub, clock, until):
    async def go():
        while clock[0] < until:
            await service.Engine._session_tick(stub)
            clock[0] += timedelta(minutes=5)
    asyncio.run(go())


@pytest.fixture()
def cfg():
    from signal_engine import config as C
    return C.load_config()


def test_tick_spool_retention_runs_on_a_weekend_once(cfg, monkeypatch):
    monkeypatch.setattr(service, "is_trading_day", lambda d, c: False)
    clock = [datetime(2026, 10, 24, 0, 0, tzinfo=IST)]
    stub, calls = tick_stub(cfg, clock)
    run_ticks(stub, clock, datetime(2026, 10, 24, 23, 0, tzinfo=IST))
    assert [c[1] for c in calls] == [SAT]                              # once, on a day with no session at all


def test_tick_spool_retention_trading_day_waits_for_the_close_and_end_of_day(cfg, monkeypatch):
    monkeypatch.setattr(service, "is_trading_day", lambda d, c: True)
    day = date(2026, 10, 23)
    clock = [datetime(2026, 10, 23, 8, 0, tzinfo=IST)]
    stub, calls = tick_stub(cfg, clock, session_day=day)              # session running, end of day not done
    run_ticks(stub, clock, datetime(2026, 10, 23, 18, 0, tzinfo=IST))
    assert calls == []                                                 # never during or after the session before EOD
    stub.eod_done = day
    run_ticks(stub, clock, datetime(2026, 10, 23, 19, 0, tzinfo=IST))
    assert [c[1] for c in calls] == [day]
    clock2 = [datetime(2026, 10, 23, 16, 0, tzinfo=IST)]               # engine started after the close: no session
    stub2, calls2 = tick_stub(cfg, clock2)
    run_ticks(stub2, clock2, datetime(2026, 10, 23, 16, 10, tzinfo=IST))
    assert [c[1] for c in calls2] == [day]


def test_tick_spool_retention_has_one_owner_and_one_setting():
    import inspect
    from signal_engine import spool
    assert inspect.signature(spool.prune_spool).parameters["keep_days"].default is inspect.Parameter.empty
    src = inspect.getsource(service.Engine)
    assert "prune_spool" not in src and '_mods["spool"].clean_spool' in src     # end of day no longer prunes on its own
    assert "spool_keep_days" in inspect.getsource(service.Engine.clean_spool)
