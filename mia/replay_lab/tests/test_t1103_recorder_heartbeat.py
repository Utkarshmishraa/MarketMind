"""T-1103 (live 22 Oct 09:15): the session recorder wrote only on new inbox events, so a quiet morning looked like a
dead recorder. Every poll now appends a HEARTBEAT; event readers keep only type EVENT."""
import asyncio
import json
from datetime import date, time

from replay_lab.tools import live_session_recorder as rec


def test_every_poll_appends_a_heartbeat_even_with_no_new_events(tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "_log_path", lambda day: tmp_path / "session_log.jsonl")
    polls = iter([(0, 3), (0, 3)])

    async def poll(client, base_url, seen_ids, log_path):
        return next(polls)

    stops = iter([False, False, True])

    class Clock:
        def time(self):
            return time(15, 40) if next(stops) else time(9, 15)
        def isoformat(self):
            return "2026-10-22T09:15:00+05:30"
        def strftime(self, fmt):
            return "09:15:00 IST"

    monkeypatch.setattr(rec, "poll_once", poll)
    monkeypatch.setattr(rec, "_now_ist", lambda: Clock())

    async def no_sleep(_):
        return None

    monkeypatch.setattr(rec.asyncio, "sleep", no_sleep)
    asyncio.run(rec.run(date(2026, 10, 22), "http://decisions:8001", time(15, 35), 60))
    types = [json.loads(line)["type"] for line in (tmp_path / "session_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert types.count("HEARTBEAT") == 2 and types[-1] == "SESSION_END"
