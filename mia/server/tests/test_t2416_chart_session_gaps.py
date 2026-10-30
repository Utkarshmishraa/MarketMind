"""T-2416 (owner 30 Oct 2026 15:15: "NIFTY chart is missing data from 10:30 to 12:30"; live 15:18-15:22 the server's
NIFTY store held only today's bars from 14:30 (15-minute) and 14:40 (5-minute), 29 Oct complete).

Root cause, failing on the old code:
1. A chart read whose tail top-up was still running answered with the bars final at the last tail read and wrote that
   cut-down list into ``cached``, the variable its background top-up merged into. The top-up then laid the new tail
   over the cut list and wrote it over the file. After a restart the last tail read is the previous evening's kept one
   (chart_tail_state.json), so every bar of today was cut from the answer AND from the file (the 14:45 watchdog
   restart: the bars from the newest bar on disk, 14:30 / 14:40, were all that was left). Day candles the same way
   (complete_days may answer with none: the day file was rewritten with the fresh days only).
2. Nothing checked the cache inside its range: only the head before the first bar and the tail after the newest were
   read, so a hole in today's session stayed for good. The read now starts at the first bar missing between the
   session open (market_schedule, never a fixed 09:15) and the newest bar.
Every candle is SIMULATED; no Kite, no network; a fixed clock."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from src.services import chart_history_service as svc
from src.services import market_state_service as ms
from tests.test_t1660_chart_history_read_budget import _Resp
from tests.test_t1675_chart_tail_final import _seed_day

IST = svc.IST
THU, FRI = date(2026, 10, 29), date(2026, 10, 30)
NOW = datetime(2026, 10, 30, 14, 46, 30, tzinfo=IST)          # Fri in session: the 14:45 bar is forming
EVENING_BEFORE = datetime(2026, 10, 29, 16, 0, tzinfo=IST)     # Thu's final tail read, kept across the restart


def _reset():
    for table in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS,
                  svc._GAP_CHECKED, svc._FILE_WRITTEN):
        table.clear()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    _reset()
    yield
    _reset()


def _bar(day: date, hh: int, mm: int, price: float = 25000.0) -> dict:
    t = datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)
    return {"time": int(t.timestamp()), "date": t.isoformat(), "open": price, "high": price + 5, "low": price - 5,
            "close": price + 1, "volume": 0}


def _session(day: date, step: int = 15, until: tuple[int, int] = (15, 15)) -> list[dict]:
    """SIMULATED bars of one session on the 09:15 grid up to ``until`` (inclusive)."""
    out, t = [], datetime(day.year, day.month, day.day, 9, 15)
    while (t.hour, t.minute) <= until:
        out.append(_bar(day, t.hour, t.minute, 25000.0 + len(out)))
        t += timedelta(minutes=step)
    return out


def _hhmm(rows: list[dict], day: date = FRI) -> list[str]:
    return [datetime.fromtimestamp(c["time"], IST).strftime("%H:%M") for c in rows
            if datetime.fromtimestamp(c["time"], IST).date() == day]


def _write(base, interval: str, rows: list[dict]) -> None:
    base.mkdir(parents=True, exist_ok=True)
    svc.cache_path("NIFTY", interval, base).write_text(json.dumps(rows), encoding="utf-8")


class Kite:
    """market-data's history answer from a SIMULATED truth: the bars of the asked window. ``hold`` keeps every answer
    until released (Kite queued behind the shared limiter)."""

    def __init__(self, truth: list[dict], hold: bool = False):
        self.truth, self.asked, self.release = truth, [], asyncio.Event()
        if not hold:
            self.release.set()

    async def get(self, url, headers=None, params=None):
        self.asked.append((url.rsplit("/", 1)[-1], params["from"], params["to"]))
        await self.release.wait()
        lo = datetime.fromisoformat(params["from"]).replace(tzinfo=IST).timestamp()
        hi = datetime.fromisoformat(params["to"]).replace(tzinfo=IST).timestamp()
        rows = [[c["date"], c["open"], c["high"], c["low"], c["close"], c["volume"]] for c in self.truth
                if lo <= c["time"] <= hi]
        return _Resp({"provider": "KITE", "candles": rows})

    async def aclose(self):
        pass


def _get(base, kite, interval="15minute", now=NOW):
    since = datetime.combine(THU, datetime.min.time(), IST)
    return svc.get_candles("NIFTY", interval, since.astimezone(timezone.utc), now.astimezone(timezone.utc),
                           client_factory=lambda: kite, cache_base=base, now=now.astimezone(timezone.utc),
                           tail_wait_seconds=svc.TAIL_WAIT_SECONDS)


def test_a_hole_inside_today_is_read_from_its_first_missing_bar(tmp_path):
    truth = _session(THU) + _session(FRI, until=(14, 45))
    held = [c for c in truth if not (datetime(2026, 10, 30, 10, 30, tzinfo=IST).timestamp() <= c["time"]
                                     < datetime(2026, 10, 30, 12, 30, tzinfo=IST).timestamp())]
    held = held[:-1]                                            # the newest stored bar is 14:30
    _write(tmp_path, "15minute", held)
    kite = Kite(truth)
    body = asyncio.run(_get(tmp_path, kite))
    # old code: only the tail from the newest bar (14:30) was asked; 10:30-12:15 stayed missing
    assert kite.asked[0][1] == "2026-10-30 10:30:00", kite.asked
    whole_day = _hhmm(_session(FRI, until=(14, 45)))
    assert _hhmm(body["candles"]) == whole_day
    assert _hhmm(svc.load_cache("NIFTY", "15minute", tmp_path)) == whole_day
    again = asyncio.run(_get(tmp_path, Kite(truth)))
    assert _hhmm(again["candles"]) == whole_day


def test_a_store_with_only_the_last_bars_of_today_reads_from_the_session_open(tmp_path):
    truth = _session(THU) + _session(FRI, until=(14, 45))
    _write(tmp_path, "15minute", _session(THU) + [_bar(FRI, 14, 30), _bar(FRI, 14, 45)])
    kite = Kite(truth)
    body = asyncio.run(_get(tmp_path, kite))
    assert kite.asked[0][1] == "2026-10-30 09:15:00", kite.asked   # old code: from 14:45, the newest bar
    assert _hhmm(body["candles"]) == _hhmm(_session(FRI, until=(14, 45)))


def test_the_session_open_comes_from_the_schedule(monkeypatch):
    """A special session (Muhurat 8 Nov 2026 opens at 14:20): the gap check starts at that day's own open."""
    opened = datetime(2026, 10, 30, 10, 0, tzinfo=IST)
    monkeypatch.setattr(ms, "session_open_at", lambda day, segment="CM_CAS": opened)
    rows = [_bar(FRI, 9, 15)] + [_bar(FRI, 10, 15), _bar(FRI, 10, 30)]   # 10:00 missing; 09:15 is before this open
    assert svc.session_gap(rows, "15minute") == opened.astimezone(timezone.utc)
    monkeypatch.setattr(ms, "session_open_at", lambda day, segment="CM_CAS": None)   # a day the calendar cannot say
    assert svc.session_gap(rows, "15minute") is None


def test_a_bar_kite_does_not_have_is_asked_once_per_process(tmp_path):
    """An illiquid stock has no bar for a minute without trades: the gap read asks Kite once, then the tail only."""
    truth = [c for c in _session(THU) + _session(FRI, until=(14, 45)) if c["date"][11:16] != "11:00"]
    _write(tmp_path, "15minute", truth[:-1])
    first = Kite(truth)
    asyncio.run(_get(tmp_path, first))
    assert first.asked[0][1] == "2026-10-30 11:00:00"
    later = Kite(truth)
    asyncio.run(_get(tmp_path, later, now=NOW + timedelta(minutes=1)))
    assert all(asked[1] >= "2026-10-30 14:45:00" for asked in later.asked), later.asked


def test_a_restart_never_cuts_todays_bars_from_the_answer_or_the_file(tmp_path):
    """The live 14:45 watchdog restart: the file holds today to 14:30, the kept tail read is Thu evening's, and the
    tail top-up is still queued when the read answers."""
    truth = _session(THU) + _session(FRI, until=(14, 45))
    _write(tmp_path, "15minute", truth[:-1])                   # stored to 14:30 (it was forming when stored)
    svc.keep_tail_state(str(tmp_path), "NIFTY", "15minute", tail_at=EVENING_BEFORE.astimezone(timezone.utc).isoformat())
    svc._TAIL_STATE.clear()                                    # a new process reads the kept state from the file

    async def scenario():
        kite = Kite(truth, hold=True)
        body = await asyncio.wait_for(_get(tmp_path, kite), timeout=2)
        assert body["tail_pending"] is True
        # old code: no bar of today at all (only bars closed before Thu 16:00 were kept)
        assert _hhmm(body["candles"]) == _hhmm(_session(FRI, until=(14, 15))), "only the newest stored bar may be cut"
        kite.release.set()
        await svc._TAIL_TASKS[(str(tmp_path), "NIFTY", "15minute")]
        stored = svc.load_cache("NIFTY", "15minute", tmp_path)
        assert _hhmm(stored) == _hhmm(_session(FRI, until=(14, 45))), "the top-up wrote the cut answer over the file"
        assert json.loads(svc.cache_path("NIFTY", "15minute", tmp_path).read_text("utf-8"))[0]["date"][:10] == "2026-10-29"

    asyncio.run(scenario())


def test_a_queued_day_top_up_never_rewrites_the_day_file_with_the_fresh_days_only(tmp_path):
    """complete_days may answer with no day at all (the newest stored day was forming); the background top-up must
    still merge into the whole day file, not into that empty answer."""
    _seed_day(tmp_path)                                        # 420 calendar days to Fri 23 Oct
    before = len(svc.load_cache("NIFTY", "day", tmp_path))
    fri_forming = datetime(2026, 10, 23, 15, 27, tzinfo=IST)
    mon_open = datetime(2026, 10, 26, 9, 30, tzinfo=IST)
    key = (str(tmp_path), "NIFTY", "day")
    truth = [{**_bar(date(2026, 10, d), 0, 0), "date": f"2026-10-{d}T00:00:00+05:30"} for d in (23, 26)]

    async def scenario():
        svc._TAIL_FETCHED[key] = (-1e18, fri_forming.astimezone(timezone.utc))   # Fri stored while forming
        kite = Kite(truth, hold=True)
        body = await asyncio.wait_for(svc.get_candles(
            "NIFTY", "day", (mon_open - timedelta(days=400)).astimezone(timezone.utc), mon_open.astimezone(timezone.utc),
            client_factory=lambda: kite, cache_base=tmp_path, now=mon_open.astimezone(timezone.utc),
            tail_wait_seconds=svc.TAIL_WAIT_SECONDS), timeout=2)
        assert body["candles"] == [] and body["tail_pending"] is True
        kite.release.set()
        await svc._TAIL_TASKS[key]
        stored = svc.load_cache("NIFTY", "day", tmp_path)
        assert len(stored) == before + 1, "old code: the day file was rewritten with the two fresh days only"
        assert stored[-1]["date"][:10] == "2026-10-26"

    asyncio.run(scenario())
