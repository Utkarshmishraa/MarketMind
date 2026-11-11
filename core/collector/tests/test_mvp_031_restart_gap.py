"""MVP 031 (owner 12 Nov 2026): a collector restarted mid-session records the minutes it was down.

The raw capture's "minutes with no update" counted from the first packet of THIS process, so after a restart the minutes
the collector was down were never counted: a data gap looked like a clean day. Now the first packet after a restart
counts from the earlier process's last write to today's spool (its newest file's modification time, no file read), so
every session minute between that write and the restart with no packet is a missing minute, and the health block names
the restart. A first start of the day counts from its own first packet, as before. SIMULATED packets, a fixed clock.
"""
from __future__ import annotations

import os

from collector.capture_pool import RawCapture
from collector.raw_capture import RawSpool

try:
    from .fake_ticker import ist
    from .test_mvp_raw_capture import Clock, full_packet
except ImportError:   # run from the collector folder
    from fake_ticker import ist
    from test_mvp_raw_capture import Clock, full_packet

OPEN, CLOSE = ist(2026, 11, 10, 9, 15).timestamp(), ist(2026, 11, 10, 15, 30).timestamp()


def in_session(epoch: float) -> bool:
    return OPEN <= epoch < CLOSE


def _first_process(root, minutes: int) -> float:
    """The process before the restart: one packet a minute from 09:15, then it stops (crash or restart)."""
    clock = Clock(OPEN)
    raw = RawCapture(root, clock=clock, in_session=in_session)
    for m in range(minutes):
        clock.t = OPEN + 60 * m + 1
        raw.record([(clock.t, [full_packet(11, ts=ist(2026, 11, 10, 9, 15 + m, 1))])])
    raw.spool.close()
    last = OPEN + 60 * (minutes - 1) + 1
    for path in raw.spool.day_dir(ist(2026, 11, 10, 9, 15).date()).glob("raw-*.ndjson.gz"):
        os.utime(path, (last, last))   # the file's last write = its last packet (fsynced every second)
    return last


def test_a_restart_counts_the_minutes_the_collector_was_down(tmp_path):
    last = _first_process(tmp_path, 5)                       # 09:15..09:19 captured, then down
    clock = Clock(OPEN + 25 * 60 + 1)                      # back at 09:40:01
    raw = RawCapture(tmp_path, clock=clock, in_session=in_session)
    for m in (25, 26):
        clock.t = OPEN + 60 * m + 1
        raw.record([(clock.t, [full_packet(11, ts=ist(2026, 11, 10, 9, 15 + m, 1))])])
    clock.t = OPEN + 26 * 60 + 10                          # 09:41:10: the newest update is 9 s old
    raw.step(clock.t, "connected", {11})
    view = raw.stats(clock.t)
    missing = view["missing_minutes"]
    assert missing["count"] == 20                          # 09:20..09:39: every minute it was down
    assert missing["sample"][0] == "09:20" and missing["sample"][-1] == "09:39"
    assert view["level"] == "check"
    gap = view["restart_gap"]
    assert gap["from"] == "09:19:01" and gap["to"] == "09:40:01" and gap["down_s"] == 1260.0
    assert gap["last_write_epoch"] == last
    assert any(c.startswith("restarted: nothing captured from 09:19:01 to 09:40:01") for c in view["checks"])


def test_a_first_start_of_the_day_counts_from_its_own_first_packet(tmp_path):
    clock = Clock(OPEN + 25 * 60 + 1)                      # nothing written today before this process
    raw = RawCapture(tmp_path, clock=clock, in_session=in_session)
    raw.record([(clock.t, [full_packet(11, ts=ist(2026, 11, 10, 9, 40, 1))])])
    clock.t = OPEN + 26 * 60 + 5
    raw.step(clock.t, "connected", {11})
    view = raw.stats(clock.t)
    assert view["missing_minutes"]["count"] == 0 and "restart_gap" not in view
    assert raw.since == OPEN + 25 * 60 + 1


def test_an_earlier_write_is_only_another_writers_file_of_that_day(tmp_path):
    day = ist(2026, 11, 10, 9, 15).date()
    spool = RawSpool(tmp_path, clock=lambda: OPEN)
    assert spool.earlier_write(day) is None                # no folder yet
    spool.append(OPEN + 1, 0, [full_packet(11)])
    assert spool.earlier_write(day) is None                # its own open file is not an earlier writer
    spool.close()
    assert spool.earlier_write(day) is not None
    assert spool.earlier_write(ist(2026, 11, 11, 9, 15).date()) is None   # another day
