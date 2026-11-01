"""T-2457 part 2: the engine's day spool keeps a per-IST-minute count of the ticks it took and the 1-minute bars the engine
closed (spool/<day>/minutes.json), so the daily reliability read can say which session minutes had no tick or no bar.
Before: ticks and bars were kept per day only. SIMULATED ticks, a fake monotonic clock; no Kite, no network, no sleeps.
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import httpx

from collector import service
from collector.bars import IST
from collector.spool import MINUTES_WRITE_EVERY_S, MinuteCounts, SpoolWriter, read_minutes
from collector.types import Tick

UTC = timezone.utc
DAY = date(2026, 11, 2)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def tick(h, m, s, symbol="X"):
    ts = datetime(2026, 11, 2, h, m, s, tzinfo=IST).astimezone(UTC)
    return Tick(5, symbol, ts, ts + timedelta(milliseconds=3), 100.0, 1000, 5, None)


def test_the_spool_counts_ticks_per_receive_minute_and_bars_per_bar_minute(tmp_path):
    clock = Clock()
    counts = MinuteCounts(tmp_path, clock=clock)
    w = SpoolWriter(tmp_path, fsync_every_s=0, counts=counts)
    w.append_many([tick(9, 15, 1), tick(9, 15, 40), tick(9, 16, 2)])
    counts.add(datetime(2026, 11, 2, 9, 15, tzinfo=IST), "bars", 2)    # two symbols closed their 09:15 bar
    assert read_minutes(tmp_path, DAY) == {}                            # not written before MINUTES_WRITE_EVERY_S
    clock.t += MINUTES_WRITE_EVERY_S
    w.append_many([tick(9, 17, 0)])                                     # the next append writes the file
    assert read_minutes(tmp_path, DAY) == {"09:15": {"ticks": 2, "bars": 2}, "09:16": {"ticks": 1, "bars": 0},
                                           "09:17": {"ticks": 1, "bars": 0}}
    w.close()


def test_a_restart_continues_the_days_counts_from_the_file(tmp_path):
    first = MinuteCounts(tmp_path, clock=Clock())
    first.add(datetime(2026, 11, 2, 9, 20, tzinfo=IST), "ticks", 5)
    first.flush()
    again = MinuteCounts(tmp_path, clock=Clock())                       # a new process the same day
    again.add(datetime(2026, 11, 2, 9, 20, 30, tzinfo=IST), "ticks", 1)
    again.add(datetime(2026, 11, 2, 9, 20, tzinfo=IST), "bars")
    again.flush()
    assert read_minutes(tmp_path, DAY)["09:20"] == {"ticks": 6, "bars": 1}


def test_a_failed_write_is_counted_never_raised(tmp_path):
    blocker = tmp_path / "spool"
    blocker.write_text("not a folder", encoding="utf-8")               # the day folder cannot be made
    counts = MinuteCounts(tmp_path, clock=Clock())
    counts.add(datetime(2026, 11, 2, 9, 20, tzinfo=IST), "ticks")
    counts.flush()
    assert counts.write_errors == 1


def test_the_route_serves_the_days_counts(tmp_path):
    counts = MinuteCounts(tmp_path, clock=Clock())
    counts.add(datetime(2026, 11, 2, 9, 30, tzinfo=IST), "ticks", 3)
    engine = SimpleNamespace(minute_counts=counts, cfg=SimpleNamespace(data_root=tmp_path))

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service.create_app(engine)),
                                     base_url="http://t") as client:
            return (await client.get("/capture/minutes", params={"date": DAY.isoformat()})).json()

    body = asyncio.run(go())
    assert body["kept"] is True and body["minutes"] == {"09:30": {"ticks": 3, "bars": 0}}   # flushed before the read
