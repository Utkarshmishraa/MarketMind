"""T-2286: ``shared.session.load()`` reads the schedule file only when its key (path, mtimes) misses.

Profiling the T-568 + T-267 passes: ~75k ``load()`` calls (session_open_at, resolve_time, fetch_start, quiet_since),
each re-reading the whole schedule text before the cache lookup (~3.8 ms each from /mnt/d, 286 of 404 s). Unchanged
files are now only stat-ed; an edited schedule or calendar still applies on the very next call.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import date, datetime, time
from pathlib import Path

import shared.session as ms

CORE = Path(__file__).resolve().parents[2]
IST = ms.IST


def _copy(tmp_path: Path) -> tuple[Path, Path]:
    folder = tmp_path / "cfg"
    folder.mkdir()
    sched = folder / "session_schedule.yaml"
    cal = folder / "market_calendar.json"
    shutil.copy(CORE / "config/session_schedule.yaml", sched)
    shutil.copy(CORE / "config/market_calendar.json", cal)
    return sched, cal


def _count_reads(monkeypatch, target: Path) -> list:
    reads: list = []
    real = Path.read_text

    def counting(self, *args, **kwargs):
        if Path(self) == target:
            reads.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting)
    return reads


def _bump(path: Path) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def test_unchanged_schedule_is_read_once_for_many_session_opens(tmp_path, monkeypatch):
    sched, _ = _copy(tmp_path)
    monkeypatch.setenv(ms.SCHEDULE_ENV, str(sched))
    ms.unpin()
    ms._CACHE.clear()
    reads = _count_reads(monkeypatch, sched)
    day = date(2026, 10, 29)
    opens = {ms.session_open_at(day, seg) for _ in range(200) for seg in ("CM_CAS", "FO")}
    assert opens == {datetime.combine(day, time(9, 15), IST)}
    for _ in range(200):
        ms.fetch_start(day)
        ms.resolve_time("CM_CAS.close-30m", day)
    assert len(reads) == 1        # old behaviour: one full read per call (1000)


def test_edited_calendar_and_schedule_apply_on_the_next_call(tmp_path, monkeypatch):
    sched, cal = _copy(tmp_path)
    monkeypatch.setenv(ms.SCHEDULE_ENV, str(sched))
    ms.unpin()
    ms._CACHE.clear()
    day = date(2026, 10, 29)                                   # a regular Thursday session
    assert ms.session_open_at(day) is not None
    raw = json.loads(cal.read_text(encoding="utf-8"))
    raw["holidays"] = sorted(set(raw.get("holidays") or []) | {day.isoformat()})
    cal.write_text(json.dumps(raw), encoding="utf-8")
    _bump(cal)
    assert ms.load().day_state(day) == ms.HOLIDAY
    assert ms.session_open_at(day) is None                     # the edited calendar applies at once
    sched.write_text("schema_version: 2\n", encoding="utf-8")
    _bump(sched)
    assert ms.load().day_state(day) == ms.UNKNOWN              # an edited (broken) schedule applies at once too
    ms._CACHE.clear()


def test_missing_schedule_still_fails_closed(tmp_path):
    missing = ms.load(tmp_path / "nope.yaml")
    assert missing.day_state(date(2026, 10, 29)) == ms.UNKNOWN
    assert any("unreadable" in e for e in missing.errors)
