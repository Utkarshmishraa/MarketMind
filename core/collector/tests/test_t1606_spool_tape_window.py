"""T-1606: the tick spool is written only inside the day's tick-tape window from the session calendar and schedule:
no spool folder on a weekend or holiday, no ``ticks-00`` / ``ticks-22`` file at night. Before, every tick the socket
delivered was spooled (live: folders for Sat 17 / Sun 18 Oct and files for 00-01 h and 22-23 h)."""
from __future__ import annotations

from datetime import date, time as dtime
from pathlib import Path

import pytest

from collector import bars
from collector.collector import Collector
from collector.spool import SpoolWriter, day_dir, read_ack, replay_spool, tape_open, tape_window

try:
    from .fake_ticker import FakeTicker, ist, kite_tick
    from .test_collector import UNI, drain_now, make_cfg
except ImportError:                                                     # pragma: no cover
    from fake_ticker import FakeTicker, ist, kite_tick
    from test_collector import UNI, drain_now, make_cfg

MONDAY = date(2026, 10, 5)          # an NSE trading day (CAS era)
SATURDAY, SUNDAY = date(2026, 10, 17), date(2026, 10, 18)


@pytest.fixture(autouse=True)
def real_schedule():
    bars.use_schedule(None)                    # the real config/session_schedule.yaml + market calendar
    yield
    bars.use_schedule(None)


def test_weekends_have_no_tape_window_and_a_trading_day_runs_pre_open_to_post_close():
    assert tape_window(SATURDAY) is None and tape_window(SUNDAY) is None
    assert tape_window(MONDAY) == (dtime(9, 0), dtime(16, 0))


@pytest.mark.parametrize("h,m,expected", [(0, 30, False), (8, 59, False), (9, 0, True), (9, 5, True), (12, 0, True),
                                          (15, 55, True), (16, 0, False), (22, 30, False)])
def test_tape_open_follows_the_window_on_a_trading_day(h, m, expected):
    assert tape_open(ist(2026, 10, 5, h, m).timestamp()) is expected


def test_tape_open_is_false_all_weekend():
    assert not any(tape_open(ist(2026, 10, d, h, 0).timestamp()) for d in (17, 18) for h in range(24))


def _collector(tmp_path: Path, clock):
    spool = SpoolWriter(tmp_path, fsync_every_s=0)
    c = Collector(make_cfg(), FakeTicker(), spool, UNI, clock=lambda: clock[0], credentials=lambda: ("k", "t"),
                  in_session=lambda e: True)
    return c, spool


def test_weekend_and_night_ticks_are_not_spooled_but_still_reach_the_sink(tmp_path):
    clock = [ist(2026, 10, 17, 11, 0).timestamp()]                   # Saturday
    c, spool = _collector(tmp_path, clock)
    got = []
    c._on_tick([kite_tick(11, ist(2026, 10, 17, 11, 0), 100.0, 1)])
    assert drain_now(c, got.append) == 1 and len(got) == 1          # the sink still sees it (display price)
    assert not day_dir(tmp_path, SATURDAY).exists()                   # no weekend spool folder
    clock[0] = ist(2026, 10, 5, 22, 30).timestamp()                   # Monday night
    c._on_tick([kite_tick(11, ist(2026, 10, 5, 22, 30), 101.0, 2)])
    drain_now(c, got.append)
    assert not (day_dir(tmp_path, MONDAY) / "ticks-22.ndjson").exists()
    assert c.off_tape_ticks == 2 and c.stats()["off_tape_ticks"] == 2 and spool.last_seq == 0


def test_session_ticks_are_spooled_and_acked_in_a_mixed_batch(tmp_path):
    clock = [ist(2026, 10, 5, 15, 59, 59).timestamp()]
    c, spool = _collector(tmp_path, clock)
    got = []
    c._on_tick([kite_tick(11, ist(2026, 10, 5, 15, 59, 59), 100.0, 1)])
    clock[0] = ist(2026, 10, 5, 16, 0, 1).timestamp()
    c._on_tick([kite_tick(22, ist(2026, 10, 5, 16, 0, 1), 50.0, 1)])
    assert drain_now(c, got.append) == 2 and len(got) == 2
    files = sorted(p.name for p in day_dir(tmp_path, MONDAY).glob("ticks-*.ndjson"))
    assert files == ["ticks-15.ndjson"]
    assert [t.symbol for t in replay_spool(tmp_path, MONDAY)] == ["AAA"]
    assert read_ack(tmp_path, MONDAY) == spool.last_seq == 1 and c.off_tape_ticks == 1
