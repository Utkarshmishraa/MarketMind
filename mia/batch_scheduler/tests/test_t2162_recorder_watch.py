"""T-2162: a session recorder that stops writing in session raises ONE plain Operations incident (the shared
supervisor's worker_failing), cleared when it writes again; off-market, on a holiday or an UNKNOWN day nothing.
Old behaviour: the jobs loop only counted the recorder's starts, so a hung recorder or one out of restarts left a gap in
the session log that nobody was told about. Fixed clocks only."""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta

from batch_scheduler import loop
from batch_scheduler.jobs import IST
from market_observability.supervisor import Supervisor, SupervisorConfig

TUE = date(2026, 10, 27)          # a verified trading day: recorder window 08:50-15:40 IST
HOLIDAY = date(2026, 11, 10)      # NSE holiday
UNKNOWN = date(2027, 1, 4)        # no 2027 holiday list in the calendar


def ist(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


def test_a_silent_recorder_in_session_is_reported_with_a_plain_reason():
    silent = loop.recorder_silence(ist(TUE, 10, 30), ist(TUE, 10, 25))
    assert isinstance(silent, loop.RecorderSilent)
    assert "written nothing" in str(silent) and "10:25 IST" in str(silent)
    assert isinstance(loop.recorder_silence(ist(TUE, 10, 30), None), loop.RecorderSilent)   # never wrote today


def test_a_writing_recorder_and_the_window_edges_say_nothing():
    assert loop.recorder_silence(ist(TUE, 10, 30), ist(TUE, 10, 29)) is None       # fresh heartbeat
    assert loop.recorder_silence(ist(TUE, 8, 51), None) is None                    # just started
    assert loop.recorder_silence(ist(TUE, 15, 45), ist(TUE, 15, 40)) is None       # after its stop (off-market)
    assert loop.recorder_silence(ist(TUE, 7, 0), None) is None                     # before the window
    assert loop.recorder_silence(ist(HOLIDAY, 11, 0), None) is None                # holiday: no recorder
    assert loop.recorder_silence(ist(UNKNOWN, 11, 0), None) is None                # unverified day: no recorder


class FakeClock:
    def __init__(self, start: datetime):
        self.at = start

    def now(self) -> datetime:
        return self.at

    def monotonic(self) -> float:
        return self.at.timestamp()

    async def sleep(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


def test_a_silent_session_raises_one_incident_and_a_new_write_clears_it():
    clock = FakeClock(ist(TUE, 10, 0))
    recorded: list[tuple[str, dict]] = []
    sup = Supervisor(record=lambda event, data: recorded.append((event, data)), config=SupervisorConfig(), clock=clock)
    last_write = ist(TUE, 9, 55)
    for _ in range(30):                        # 15 min of 30 s ticks with no write
        clock.at += timedelta(seconds=30)
        sup.report(loop.RECORDER_WORKER, loop.recorder_silence(clock.at, last_write))
    failing = [d for e, d in recorded if e == "worker_failing"]
    assert len(failing) == 1 and failing[0]["worker"] == "session_recorder"
    assert "written nothing" in failing[0]["error"]
    clock.at += timedelta(seconds=30)
    sup.report(loop.RECORDER_WORKER, loop.recorder_silence(clock.at, clock.at))   # it writes again
    assert [e for e, _ in recorded][-1] == "worker_recovered"


def test_the_last_write_is_the_session_logs_modification_time(tmp_path, monkeypatch):
    from replay_lab.tools import live_session_recorder as rec
    monkeypatch.setattr(rec, "ROOT", tmp_path)
    assert loop.recorder_last_write(TUE) is None
    path = rec._log_path(TUE)
    assert path == rec.log_file(TUE)
    path.write_text("{}\n", encoding="utf-8")
    stamp = ist(TUE, 10, 25).timestamp()
    os.utime(path, (stamp, stamp))
    assert loop.recorder_last_write(TUE) == ist(TUE, 10, 25)
