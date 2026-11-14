"""T-3606: the after-close job fo_bhavcopy_fetch fetches the session's NSE UDiFF F&O bhavcopy into the inbox before fo_eod_load:
not a session = SKIPPED, an unverified day fails closed, the first request waits for NSE's publication (PUBLISH_FROM) and retries
with back-off until PUBLISH_BY, then FAILED with an incident line; a file already in the inbox is never requested nor replaced; jobs
is the inbox's one writer. Mocked HTTP and a fixed clock. Fails on the old code: ``nightly`` and the job did not exist, the inbox
was read-only in jobs and owned by ops, and a fetched file replaced one that appeared meanwhile.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import shared.session
from backtest.tools import fo_bhavcopy as fb

REPO = Path(__file__).resolve().parents[3]
FRI = date(2026, 11, 13)                       # a trading Friday (FO.close 15:40 IST)
IST = shared.session.IST
ZIP = b"PK\x03\x04 a day's file"


class Clock:
    """A fixed clock that moves only when the code under test sleeps."""

    def __init__(self, start: datetime) -> None:
        self.t, self.sleeps = start, []

    def now(self) -> datetime:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += timedelta(seconds=seconds)


class Nse:
    """Mocked NSE archive: the session's file is published at ``published`` (IST); every request is recorded with its time."""

    def __init__(self, clock: Clock, published: datetime | None, status: int = 200) -> None:
        self.clock, self.published, self.status, self.asked = clock, published, status, []

    def __call__(self, url: str) -> tuple[int, bytes]:
        self.asked.append((url, self.clock.now()))
        if self.published is None or self.clock.now() < self.published:
            return 404, b""
        return self.status, (ZIP if self.status == 200 else b"")


@pytest.fixture()
def inbox(tmp_path):
    """The inbox with the five earlier sessions' files already in (so only the session's file is asked for)."""
    sched = shared.session.load()
    day = FRI
    for _ in range(fb.GAP_SESSIONS):
        day = shared.session.previous_session(day, schedule=sched)
        (tmp_path / fb.file_url(day)[0]).write_bytes(b"PK earlier")
    return tmp_path


def run(inbox, clock, nse, session=FRI):
    return fb.nightly(session, inbox, get=nse, sleep=clock.sleep, now=clock.now)


def at(hh, mm, day=FRI):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def test_waits_for_publication_then_backs_off_until_the_file_is_there(inbox):
    clock = Clock(at(16, 5).astimezone(timezone.utc))            # the chain reaches the job at 16:05 IST
    nse = Nse(clock, published=at(18, 56))
    out = run(inbox, clock, nse)
    name = fb.file_url(FRI)[0]
    assert out["status"] == "FETCHED" and (inbox / name).read_bytes() == ZIP
    assert [u for u, _ in nse.asked] == [fb.file_url(FRI)[1]] * 4    # one file, four tries
    times = [t.astimezone(IST).strftime("%H:%M") for _, t in nse.asked]
    assert times == ["18:40", "18:45", "18:55", "19:15"]             # PUBLISH_FROM, then 5 / 10 / 20 min back-off
    assert out["tries"] == 4 and "incident" not in out


def test_not_published_by_the_deadline_fails_closed_with_an_incident(inbox):
    clock = Clock(at(16, 5))
    nse = Nse(clock, published=None)
    out = run(inbox, clock, nse)
    assert out["status"] == "FAILED" and "20:40" in out["incident"] and fb.file_url(FRI)[0] in out["incident"]
    assert nse.asked[-1][1].astimezone(IST) == at(20, 40)            # the last try at PUBLISH_BY, none after it
    assert len(nse.asked) == 7 and not (inbox / fb.file_url(FRI)[0]).exists()
    gaps = [b[1] - a[1] for a, b in zip(nse.asked, nse.asked[1:])]
    assert all(g >= timedelta(minutes=5) for g in gaps)              # never faster than the first back-off


def test_an_nse_refusal_stops_at_once(inbox):
    clock = Clock(at(19, 0))
    nse = Nse(clock, published=at(18, 0), status=403)
    out = run(inbox, clock, nse)
    assert out["status"] == "FAILED" and "403" in out["incident"] and len(nse.asked) == 1


def test_not_a_session_is_skipped_and_an_unverified_day_fails_closed(inbox):
    clock = Clock(at(19, 0, date(2026, 11, 14)))
    nse = Nse(clock, published=at(18, 0))
    assert run(inbox, clock, nse, session=date(2026, 11, 14))["status"] == "SKIPPED"        # Saturday
    unknown = date(2031, 1, 6)                                                                # a Monday no calendar covers
    assert shared.session.load().day_state(unknown) == shared.session.UNKNOWN
    out = run(inbox, clock, nse, session=unknown)
    assert out["status"] == "FAILED" and "not a verified session" in out["incident"]
    assert nse.asked == [] and clock.sleeps == []


def test_a_file_in_the_inbox_is_never_requested_nor_replaced(inbox):
    name = fb.file_url(FRI)[0]
    (inbox / name).write_bytes(b"PK loaded")
    clock = Clock(at(19, 30))
    nse = Nse(clock, published=at(18, 0))
    assert run(inbox, clock, nse)["status"] == "ALREADY"
    assert nse.asked == [] and (inbox / name).read_bytes() == b"PK loaded"


def test_a_file_that_appears_while_downloading_is_kept(tmp_path):
    name, _ = fb.file_url(FRI)

    def get(url):
        (tmp_path / name).write_bytes(b"PK first")      # another writer put the file there meanwhile
        return 200, ZIP

    out = fb.fetch(FRI, FRI, tmp_path, get=get, may_be_session=lambda d: True, now=at(19, 30))
    assert out["fetched"] == 0 and out["already"] == 1 and (tmp_path / name).read_bytes() == b"PK first"
    assert sorted(p.name for p in tmp_path.iterdir()) == [name]


def test_the_cli_exits_1_with_an_incident_line(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fb, "nightly", lambda session, inbox: {"status": "FAILED", "incident": "F&O bhavcopy X not fetched: y"})
    assert fb.main(["nightly", "--session", "2026-11-13", "--dir", str(tmp_path)]) == 1
    assert "INCIDENT: F&O bhavcopy X not fetched: y" in capsys.readouterr().err


def test_the_job_fetches_before_the_load_and_jobs_is_the_inbox_one_writer():
    import yaml
    jobs = yaml.safe_load((REPO / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    names = [j["name"] for j in jobs]
    job = jobs[names.index("fo_bhavcopy_fetch")]
    assert names.index("fo_bhavcopy_fetch") + 1 == names.index("fo_eod_load")
    assert job["module"] == "backtest.tools.fo_bhavcopy" and job["args"] == ["nightly", "--session", "{session}"]
    assert job["trading_days_only"] is True and not job.get("kite_heavy")
    compose = yaml.safe_load((REPO / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))["services"]
    target = compose["jobs"]["environment"]["MM_FO_BHAVCOPY_INBOX"]
    mounts = {(svc, m["target"]): m for svc, spec in compose.items() for m in spec.get("volumes") or []
              if isinstance(m, dict) and str(m.get("source", "")).endswith("/../bhavcopy-inbox/fo")}
    assert list(mounts) == [("jobs", target)] and mounts[("jobs", target)]["read_only"] is False
    owners = yaml.safe_load((REPO / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))
    assert owners["store_mounts"]["owners"]["../bhavcopy-inbox/fo"] == "jobs"
