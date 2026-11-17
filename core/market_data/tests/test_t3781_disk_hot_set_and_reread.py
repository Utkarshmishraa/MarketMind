"""T-3781 second part (owner 16 Nov 2026: fetch once, then append only what changed). Audit 17 Nov 2026
(local-data/reviews/2026-11-17-db-backend-audit.md section 4, offender 2: Sat 14 Nov one orchestrator minute series was
asked of Kite 54 times while a replay-lab backfill ran): the disk store's least-recently-used order never saw a read
served from memory, so the hot set aged on disk and a backfill evicted it first; and the batch tools' once-per-session
corporate-action re-read (``recheck``) of intraday bars was never held, so every later reader of those days asked Kite
again. SIMULATED Kite (a counting fake), fixed clocks, temp folders, no network, no sleeps. Each test fails on the code
before this change."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

from market_data import history_days as hd
from market_data.options import IST
from shared.contracts import history_gaps

EVENING = datetime(2026, 11, 16, 20, 0, tzinfo=IST)           # Mon 16 Nov, closed and settled
FRI = date(2026, 11, 13)
FRI_WINDOW = (datetime(2026, 11, 13), datetime(2026, 11, 13, 23, 59, 59))


def _days(tmp_path, max_disk_bytes=4_000):
    days = hd.HistoryDays(tmp_path / "history_days.sqlite3", max_disk_bytes=max_disk_bytes, now=lambda: EVENING,
                          wall=lambda: EVENING.timestamp())
    tick = {"t": 0.0}

    def clock():
        tick["t"] += 1.0
        return tick["t"]
    days.disk.clock = clock                                   # a strictly increasing disk clock (used_at order)
    return days


async def _flush(days) -> None:
    await asyncio.get_running_loop().run_in_executor(None, lambda: days.disk.pool.submit(lambda: None).result())


def _fetch(calls: list):
    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [["2026-11-13T09:15:00+0530", 1, 2, 0.5, 1.5, 10]]
    return fetch


def _on_disk(days, token) -> bool:
    return bool(days.disk.load((str(token), "minute", 0), FRI, FRI))


def test_a_piece_read_from_memory_stays_on_disk_while_older_ones_are_evicted(tmp_path):
    """Old code: only a disk load moved ``used_at``; the piece read again and again from memory aged like the piece
    read once, and the disk bound evicted both in save order."""
    calls: list = []

    async def run():
        days = _days(tmp_path)
        await days.get(1, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")   # read once
        await days.get(2, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")   # the hot one
        for token in range(3, 40):
            await days.get(token, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
            await days.get(2, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        await _flush(days)
        return days
    days = asyncio.run(run())
    assert days.disk.evicted > 0 and days.disk.bytes <= days.disk.max_bytes
    assert len(calls) == 39                                    # token 2 served from memory every time
    assert _on_disk(days, 2)                                   # old code: evicted with token 1
    assert not _on_disk(days, 1)


def test_a_batch_backfill_evicts_its_own_pieces_never_the_main_set(tmp_path):
    """Old code: one least-recently-used order for everything: a backfill's pieces pushed the interactive ones out."""
    calls: list = []

    async def run():
        days = _days(tmp_path)
        await days.get(177665, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        for token in range(10_000, 10_060):                    # the band backfill: many pieces read once
            await days.get(token, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        await _flush(days)
        return days
    days = asyncio.run(run())
    assert days.disk.evicted > 0
    assert _on_disk(days, 177665)                              # old code: evicted first (the oldest)
    assert days.disk.batch_bytes <= days.disk.batch_max
    assert days.stats()["disk"]["batch_bytes"] == days.disk.batch_bytes
    restarted = _days(tmp_path)                                # after a restart: read back from disk, no Kite call
    asyncio.run(restarted.get(177665, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles"))
    assert len(calls) == 61


def test_a_batch_piece_read_by_another_caller_joins_the_main_set_on_disk(tmp_path):
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        await days.get(5, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        await _flush(days)
        held = days.disk.batch_bytes
        await days.get(5, "minute", *FRI_WINDOW, False, _fetch(calls), caller="orchestrator-candles")
        days._flush_touches()
        await _flush(days)
        return held, days.disk.batch_bytes
    held, after = asyncio.run(run())
    assert held > 0 and after == 0 and len(calls) == 1


def test_a_whole_day_corporate_action_reread_is_held_for_every_later_reader(tmp_path):
    """Old code: the fresh intraday bars of the re-read were never held: the backtest's and the archive's later reads
    of the same days asked Kite again."""
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        candles, readjusted = await days.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        later = await days.get(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        again, _ = await days.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        return candles, readjusted, later, again
    candles, readjusted, later, again = asyncio.run(run())
    assert not readjusted and candles == later == again
    assert len(calls) == 1                                     # old code: 2 (the re-read was not held)


def test_whole_day_windows_of_different_spans_share_held_days_while_16_00_windows_do_not(tmp_path):
    """The audit's mechanism: two nightly overlap reads (Mon: 29 Oct-5 Nov, Tue: 30 Oct-6 Nov) share seven days."""
    whole, exact = [], []

    async def run():
        days = _days(tmp_path, max_disk_bytes=10_000_000)
        await days.get(8, "minute", *history_gaps.window(date(2026, 10, 29), date(2026, 11, 5)), False,
                       _fetch(whole), caller="replay-lab")
        await days.get(8, "minute", *history_gaps.window(date(2026, 10, 30), date(2026, 11, 6)), False,
                       _fetch(whole), caller="replay-lab")
        for first, last in ((date(2026, 10, 29), date(2026, 11, 5)), (date(2026, 10, 30), date(2026, 11, 6))):
            await days.get(9, "minute", datetime.combine(first, datetime.min.time()),
                           datetime.combine(last, datetime.min.time()).replace(hour=16), False, _fetch(exact),
                           caller="replay-lab")
    asyncio.run(run())
    assert len(whole) == 2 and whole[1][0] == datetime(2026, 11, 6)        # the second asks 6 Nov only
    assert len(exact) == 2 and exact[1][0] == datetime(2026, 10, 30)        # the old window: the whole span again


# ------------------------------------------------------------------------------------------- review fixes (S1, S2)
OLD_SCHEMA = """CREATE TABLE history_days (
    token TEXT NOT NULL, interval TEXT NOT NULL, oi INTEGER NOT NULL, day TEXT NOT NULL,
    lo TEXT NOT NULL, hi TEXT NOT NULL, settled TEXT NOT NULL, fetched_at REAL NOT NULL,
    candles BLOB NOT NULL, rows INTEGER NOT NULL, bytes INTEGER NOT NULL, used_at REAL NOT NULL,
    PRIMARY KEY (token, interval, oi, day)) WITHOUT ROWID;
    CREATE INDEX history_days_used ON history_days (used_at);"""


def _old_insert(path, token, day="2026-11-12"):
    """The image before T-3781 writes a piece with a positional 12-value insert (no column list)."""
    import json
    import sqlite3
    import zlib
    blob = zlib.compress(json.dumps([[f"{day}T09:15:00+0530", 1, 1, 1, 1, 1]]).encode())
    conn = sqlite3.connect(path)
    conn.execute("INSERT OR REPLACE INTO history_days VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (str(token), "minute", 0, day, f"{day}T00:00:00", f"{day}T23:59:59", f"{day}T23:59:59", 1.0, blob, 1,
                  len(blob) + 160, 1.0))
    conn.commit()
    conn.close()


def test_a_rollback_image_still_writes_the_store_the_new_code_used(tmp_path):
    """Review S1. First fix: an added ``batch`` column made the previous image's 12-value insert fail ("13 columns but
    12 values"), so after a rollback the cache ran memory-only. Now the flag lives in a table of its own."""
    import sqlite3
    path = tmp_path / "history_days.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript(OLD_SCHEMA)
    conn.close()
    _old_insert(path, 1)                                       # a store the old image wrote
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        await days.get(2, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")      # batch flag written
        await _flush(days)
        return days
    days = asyncio.run(run())
    assert days.disk.batch_bytes > 0 and _on_disk(days, 2)
    assert days.disk.load(("1", "minute", 0), date(2026, 11, 12), date(2026, 11, 12))           # the old row is read
    _old_insert(path, 3)                                       # the rolled-back image writes again: no error
    _old_insert(path, 2, FRI.isoformat())                      # ... and replaces a flagged piece
    restarted = _days(tmp_path, max_disk_bytes=1_000_000)
    asyncio.run(restarted.disk.run(restarted.disk._prepare))
    assert restarted.disk.load(("3", "minute", 0), date(2026, 11, 12), date(2026, 11, 12))


def _two_intervals(tmp_path, calls):
    """Token 7 holds day candles (ideas' read) and nothing of its minute bars."""
    async def day_fetch(lo, hi):
        calls.append(("day", lo, hi))
        return [["2026-11-12T00:00:00+0530", 1, 2, 0.5, 1.5, 10], ["2026-11-13T00:00:00+0530", 1, 2, 0.5, 1.5, 10]]
    days = _days(tmp_path, max_disk_bytes=1_000_000)
    span = (datetime(2026, 11, 12), datetime(2026, 11, 13, 23, 59, 59))
    return days, day_fetch, span


def _kinds(calls) -> list:
    return [c[0] for c in calls if isinstance(c[0], str)]


def test_an_unverifiable_minute_reread_never_drops_the_tokens_day_candles(tmp_path):
    """Review S2. First fix: a re-read whose days held no bar of its interval dropped the WHOLE token, so the minute
    archive's first night dropped ~225 names' day and 5-minute pieces and ideas' 09:15 scan asked Kite again."""
    for caller in ("replay-lab", "orchestrator-candles"):
        calls: list = []
        folder = tmp_path / caller
        folder.mkdir()

        async def run():
            days, day_fetch, span = _two_intervals(folder, calls)
            await days.get(7, "day", *span, False, day_fetch, caller="orchestrator-candles")
            _rows, readjusted = await days.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller=caller)
            await days.get(7, "day", *span, False, day_fetch, caller="orchestrator-candles")
            return readjusted
        readjusted = asyncio.run(run())
        assert _kinds(calls) == ["day"]                        # first fix: the day candles asked again
        assert readjusted is (caller != "replay-lab")          # a batch re-read stores its answer and drops nothing


def test_a_moved_close_still_drops_every_interval_of_the_token(tmp_path):
    calls: list = []

    async def run():
        days, day_fetch, span = _two_intervals(tmp_path, calls)
        await days.get(7, "day", *span, False, day_fetch, caller="orchestrator-candles")
        await days.get(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")

        async def split(lo, hi):                               # the held 09:15 bar's open and close halved
            calls.append(("minute", lo, hi))
            return [["2026-11-13T09:15:00+0530", 0.5, 1, 0.25, 0.75, 10]]
        _rows, readjusted = await days.recheck(7, "minute", *FRI_WINDOW, False, split, caller="replay-lab")
        await days.get(7, "day", *span, False, day_fetch, caller="orchestrator-candles")
        return readjusted
    assert asyncio.run(run()) is True
    assert _kinds(calls) == ["day", "minute", "day"]           # the re-adjusted day candles are read again


def test_a_second_reread_after_a_restart_mid_session_compares_and_keeps_everything(tmp_path):
    """The once-per-session mark is memory: after a restart the re-read is fresh once more; it compares with the held
    (stored) minute bars, so nothing is dropped."""
    calls: list = []

    async def run():
        first = _days(tmp_path, max_disk_bytes=1_000_000)
        await first.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        await _flush(first)
        restarted = _days(tmp_path, max_disk_bytes=1_000_000)
        _rows, readjusted = await restarted.recheck(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        held = await restarted.get(7, "minute", *FRI_WINDOW, False, _fetch(calls), caller="backtest")
        return readjusted, held, restarted.counters
    readjusted, held, counters = asyncio.run(run())
    assert readjusted is False and len(calls) == 2 and len(held) == 1
    assert counters["readjust_unverified"] == 0 and counters["readjusted"] == 0


def test_the_batch_budget_is_read_back_after_a_restart(tmp_path):
    calls: list = []

    async def run():
        days = _days(tmp_path, max_disk_bytes=1_000_000)
        for token in range(20, 25):
            await days.get(token, "minute", *FRI_WINDOW, False, _fetch(calls), caller="replay-lab")
        await _flush(days)
        restarted = _days(tmp_path, max_disk_bytes=1_000_000)
        await restarted.disk.run(restarted.disk._prepare)
        return days.disk.batch_bytes, restarted.disk.batch_bytes
    before, after = asyncio.run(run())
    assert before > 0 and after == before
