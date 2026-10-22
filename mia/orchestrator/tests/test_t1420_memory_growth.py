"""T-1420: the decisions service's memory must not grow with the session's quote tape.

Root cause (ops-board samples 14-22 Oct + offline reproduction): every tape read built a NEW full parse of the growing
day tape (old cache keyed by file size + mtime), from the 16 executor threads; RSS rose with the tape all session and
was never given back (22 Oct: 2.7 GB cap). Old reader, 22 Oct-size tape (134k lines), 2 reads per poll from a 16-thread
pool: 34 MiB -> 1,534 MiB; current reader: 18 -> 21 MiB. These tests fail on the old reader (a new object per read,
every quote body kept) and on the old writer (its last-quote map kept every contract of every day).
SIMULATED synthetic tapes only (no Kite, no orders)."""
from __future__ import annotations

import gc
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from orchestrator import session_outcomes as so
from orchestrator.tests.test_t1194_tape_memory import START, write_tape
from orchestrator.tests.test_t236_session_outcomes import DAY
from quote_tape import IST, QuoteTape

STEPS, LINES_PER_STEP = 30, 1_000          # 30 polls, 1,000 new lines per tape file between polls (60,000 lines)
STEP_US = 112_500


def test_memory_growth_live_tape_is_one_reader_holding_an_index_only(tmp_path):
    so.clear_tape_cache()
    folder = tmp_path / DAY.isoformat()
    readers = set()
    gc.collect()
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        with ThreadPoolExecutor(8) as pool:   # reads land on different threads, as asyncio.to_thread does live
            for step in range(STEPS):
                write_tape(folder, LINES_PER_STEP, start=START + timedelta(microseconds=step * LINES_PER_STEP * STEP_US),
                           first=step * LINES_PER_STEP)
                for tape, basis in pool.map(lambda _: so.session_tape(DAY, [str(tmp_path)]), range(2)):
                    assert basis["status"] == "OK"
                    readers.add(id(tape))
        gc.collect()
        held = tracemalloc.get_traced_memory()[0] - base
    finally:
        tracemalloc.stop()
        so.clear_tape_cache()
    lines = 2 * STEPS * LINES_PER_STEP
    assert len(readers) == 1, f"{len(readers)} tape readers built for one growing session (old: one per read)"
    # index only: 16 B a line plus dict/array slack; the old reader kept every body (~3.4 KB a line, ~200 MiB here)
    assert held < lines * 64 + 2 * 2**20, f"tape reads hold {held / 2**20:.1f} MiB for {lines} lines"


def test_memory_growth_tape_writer_keeps_one_day_of_identities(tmp_path):
    tape = QuoteTape(tmp_path)
    for d in range(5):   # five sessions in one long-lived process, 300 different contracts a day
        moment = datetime(2026, 10, 19 + d, 10, 0, tzinfo=IST)
        for i in range(300):
            body = {"tradingsymbol": f"D{d}X{i}CE", "source": "KITE_WS_LIVE", "timestamp": moment.isoformat(),
                    "leg": {"lastPrice": 1.0 + i, "bidprice": 1.0, "askPrice": 1.1}}
            assert tape.record(body, received=moment)
    assert len(tape._last) == 300, f"writer keeps {len(tape._last)} contract identities (old: every day's, 1,500)"
    assert list(tape._lines) == ["2026-10-23"]
    # same day, unchanged quote: still de-duplicated
    assert not tape.record(body, received=moment)
