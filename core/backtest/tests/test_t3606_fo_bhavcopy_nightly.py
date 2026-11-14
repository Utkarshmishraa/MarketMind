"""T-3606: the after-close job fo_bhavcopy_fetch fetches the session's NSE UDiFF F&O bhavcopy into the inbox as the chain's last job
before chain_summary, never waiting for NSE (the night rest starts when the chain ends): one request for the day's file, none before
PUBLISH_FROM; not there = PENDING, fetched the next night with up to GAP_SESSIONS earlier missing files. Not a session = SKIPPED, an
unverified day or an NSE refusal = FAILED with an incident line; a file in the inbox is never requested nor replaced; jobs is the
inbox's one writer. Mocked HTTP and a fixed clock. Fails on the old code: ``nightly`` and the job did not exist, the inbox was
read-only in jobs and owned by ops, and a fetched file replaced one that appeared meanwhile.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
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
    """Mocked NSE archive: every URL in ``published`` answers 200 (or ``status``), any other 404; requests recorded."""

    def __init__(self, published: set[str], status: int = 200) -> None:
        self.published, self.status, self.asked = published, status, []

    def __call__(self, url: str) -> tuple[int, bytes]:
        self.asked.append(url)
        if url not in self.published:
            return 404, b""
        return self.status, (ZIP if self.status == 200 else b"")


def earlier(n: int = fb.GAP_SESSIONS) -> list[date]:
    sched, day, out = shared.session.load(), FRI, []
    for _ in range(n):
        day = shared.session.previous_session(day, schedule=sched)
        out.append(day)
    return out


@pytest.fixture()
def inbox(tmp_path):
    """The inbox with the earlier sessions' files already in (so only the session's file is asked for)."""
    for day in earlier():
        (tmp_path / fb.file_url(day)[0]).write_bytes(b"PK earlier")
    return tmp_path


def run(inbox, clock, nse, session=FRI):
    return fb.nightly(session, inbox, get=nse, sleep=clock.sleep, now=clock.now)


def at(hh, mm, day=FRI):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def test_after_publication_the_file_is_fetched_with_one_request(inbox):
    clock, nse = Clock(at(19, 55)), Nse({fb.file_url(FRI)[1]})
    out = run(inbox, clock, nse)
    assert out["status"] == "FETCHED" and (inbox / fb.file_url(FRI)[0]).read_bytes() == ZIP
    assert nse.asked == [fb.file_url(FRI)[1]] and clock.sleeps == [] and "incident" not in out


def test_the_chain_never_waits_for_nse(inbox):
    clock, nse = Clock(at(17, 30)), Nse(set())                       # before PUBLISH_FROM (18:40): no request, no wait
    out = run(inbox, clock, nse)
    assert out["status"] == "PENDING" and "18:40" in out["reason"] and nse.asked == [] and clock.sleeps == []
    clock = Clock(at(19, 0))                                          # after it but NSE late: one request, no retry, no wait
    out = run(inbox, clock, nse)
    assert out["status"] == "PENDING" and nse.asked == [fb.file_url(FRI)[1]] and clock.sleeps == []
    assert not (inbox / fb.file_url(FRI)[0]).exists()


def test_a_missed_night_is_picked_up_the_next_night(tmp_path):
    days = earlier(2)
    for day in earlier()[2:]:
        (tmp_path / fb.file_url(day)[0]).write_bytes(b"PK earlier")
    clock, nse = Clock(at(17, 30)), Nse({fb.file_url(d)[1] for d in days})
    out = run(tmp_path, clock, nse)
    assert out["status"] == "PENDING" and out["earlier"]["fetched"] == 2
    assert all((tmp_path / fb.file_url(d)[0]).read_bytes() == ZIP for d in days)
    assert clock.sleeps == [fb.PAUSE_SECONDS]                         # polite gap between the two NSE requests


def test_an_nse_refusal_fails_with_an_incident(inbox):
    clock, nse = Clock(at(19, 55)), Nse({fb.file_url(FRI)[1]}, status=403)
    out = run(inbox, clock, nse)
    assert out["status"] == "FAILED" and "403" in out["incident"] and len(nse.asked) == 1


def test_not_a_session_is_skipped_and_an_unverified_day_fails_closed(inbox):
    clock, nse = Clock(at(19, 55, date(2026, 11, 14))), Nse(set())
    assert run(inbox, clock, nse, session=date(2026, 11, 14))["status"] == "SKIPPED"        # Saturday
    unknown = date(2031, 1, 6)                                                                # a Monday no calendar covers
    assert shared.session.load().day_state(unknown) == shared.session.UNKNOWN
    out = run(inbox, clock, nse, session=unknown)
    assert out["status"] == "FAILED" and "not a verified session" in out["incident"]
    assert nse.asked == [] and clock.sleeps == []


def test_a_file_in_the_inbox_is_never_requested_nor_replaced(inbox):
    name = fb.file_url(FRI)[0]
    (inbox / name).write_bytes(b"PK loaded")
    clock, nse = Clock(at(19, 55)), Nse({fb.file_url(FRI)[1]})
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


def test_the_cli_exits_1_with_an_incident_line_and_0_when_pending(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fb, "nightly", lambda session, inbox: {"status": "FAILED", "incident": "F&O bhavcopy X not fetched: y"})
    assert fb.main(["nightly", "--session", "2026-11-13", "--dir", str(tmp_path)]) == 1
    assert "INCIDENT: F&O bhavcopy X not fetched: y" in capsys.readouterr().err
    monkeypatch.setattr(fb, "nightly", lambda session, inbox: {"status": "PENDING", "reason": "later"})
    assert fb.main(["nightly", "--session", "2026-11-13", "--dir", str(tmp_path)]) == 0


def test_the_fetch_is_the_chain_last_job_and_jobs_is_the_inbox_one_writer():
    import yaml
    jobs = yaml.safe_load((REPO / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    names = [j["name"] for j in jobs]
    job = jobs[names.index("fo_bhavcopy_fetch")]
    assert names[-2:] == ["fo_bhavcopy_fetch", "chain_summary"]
    assert names.index("fo_eod_load") < names.index("research_rules")
    assert job["module"] == "backtest.tools.fo_bhavcopy" and job["args"] == ["nightly", "--session", "{session}"]
    assert job["trading_days_only"] is True and not job.get("kite_heavy") and job["timeout_seconds"] <= 600
    compose = yaml.safe_load((REPO / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))["services"]
    target = compose["jobs"]["environment"]["MM_FO_BHAVCOPY_INBOX"]
    mounts = {(svc, m["target"]): m for svc, spec in compose.items() for m in spec.get("volumes") or []
              if isinstance(m, dict) and str(m.get("source", "")).endswith("/../bhavcopy-inbox/fo")}
    assert list(mounts) == [("jobs", target)] and mounts[("jobs", target)]["read_only"] is False
    owners = yaml.safe_load((REPO / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))
    assert owners["store_mounts"]["owners"]["../bhavcopy-inbox/fo"] == "jobs"
