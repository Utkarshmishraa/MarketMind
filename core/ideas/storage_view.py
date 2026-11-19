"""T-1516 (owner 23 Oct 2026: "we are not getting any details on how data storage is working, how many days of data is
being stored, all those details are missing on System"): GET /api/ideas/operations/storage, the read model of System > Storage.

Where the facts come from (read-only, nothing here writes):
  * the host watchdog (deploy/docker/watchdog.py storage_step) runs core/data_backup/storage_survey.py in a throwaway
    container with every data volume mounted READ-ONLY (sizes, first / last day held, retention values), adds the last
    after-close copy, hourly safety copy, nightly snapshot and external-drive copy, the backup drive's free space and one
    size sample per day, and writes local-data/docker/watchdog/storage.json; that folder is mounted read-only into this
    service at MARKETMIND_STATE_DIR (the same mount as the watchdog status card); T-3086: the same file carries
    ``disk_files``, Docker's disk file against its data (the daily clean-up's record) and the weekly compact's result;
  * core/config/storage_stores.json `thresholds`: when a backup is old and how many days of disk headroom are low;
  * the session schedule (core/shared/session.py, T-2597): the after-close copy is due once per SESSION, so it is
    "current" when it was taken after the close of the most recent session whose due time (``after_close_due``, a
    schedule anchor) has passed; a weekend or holiday never makes it old, an unverified calendar day reads "cannot
    tell". The hourly safety copy is expected only inside its window on a verified trading day (unverified: cannot
    tell). The nightly snapshot runs every night, weekends too, so clock hours are its honest rule.

This module turns them into rows with growth per day (last 7 days), days of disk headroom at that growth and one
urgency per row, ``act`` (act now: a failed or old backup, low disk headroom), ``check`` (a store that could not be
measured or holds more days than its rule, a store whose recorded clean-up failed, never ran or is older than a day
and a half (T-1551), a stale survey, the external drive waiting) or ``ok``, most urgent first.
Ages are computed at serve time, so an old copy turns ``act`` without a new survey. The file read and the build run in
a worker thread; the answer is cached for ``ttl`` seconds and concurrent requests share one build. A part that cannot
be read is that part's row with a reason, never a failed page.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

import shared.session
from ideas.clock import IST
from ideas.clock import parse_iso_utc

SCHEMA = "mm.storage_view.v1"
CATALOGUE = Path(__file__).resolve().parents[1] / "config" / "storage_stores.json"
LEVELS = ("act", "check", "ok")
GIB = 2 ** 30
DEFAULT_THRESHOLDS = {"headroom_act_days": 14, "headroom_check_days": 60, "after_close_due": "FO.close+150m",
                      "nightly_old_hours": 30, "safety_old_hours": 2, "safety_window_ist": ["10:00", "16:00"],
                      "survey_old_hours": 26, "disk_file_old_hours": 36,
                      # T-3889: a disk file holding this many GB more than it uses is a check (the compaction gives it back)
                      "disk_file_slack_check_gb": 20}
DRIVE_CONSUMERS_SHOWN = 8   # T-3889: the biggest consumers named on the data drive's row; the rest are summed as one
COMPACT_AT_REST = "can be given back by the compaction: it needs the stack at rest"
BACKUP_KINDS = (
    ("after_close", "After-close copy", None,
     "every volume copied and verified to the backup drive after the close (16:10 IST)"),
    ("nightly", "Nightly snapshot", "nightly_old_hours",
     "a consistent snapshot of all data with a restore drill (04:30 IST)"),
    ("safety", "Hourly safety copy", "safety_old_hours",
     "an hourly copy of every database inside Docker during the session (09:00-16:00 IST, trading days)"),
    ("external", "External drive copy", None, "the nightly archive copied to the external drive"),
)


def _hours(now: datetime, at: datetime | None) -> float | None:
    return None if at is None else max(0.0, (now - at).total_seconds() / 3600)


def _ist_text(at: datetime | None) -> str | None:
    return None if at is None else at.astimezone(IST).strftime("%d %b %H:%M")


def _size(n: float | int | None) -> str:
    if n is None:
        return "unknown"
    n = float(n)
    for unit, step in (("GB", GIB), ("MB", 2 ** 20), ("KB", 2 ** 10)):
        if abs(n) >= step:
            return f"{n / step:.1f} {unit}"
    return f"{int(n)} B"


def thresholds(catalogue: Path = CATALOGUE) -> dict:
    try:
        body = json.loads(catalogue.read_text(encoding="utf-8"))
        return {**DEFAULT_THRESHOLDS, **(body.get("thresholds") or {})}
    except (OSError, ValueError):
        return dict(DEFAULT_THRESHOLDS)


def store_growth(store_id: str, history: list[dict], recent: dict | None, today: str) -> tuple[float | None, str]:
    """Bytes per day over the last 7 days: the daily size samples when two days apart exist, else the dated files of
    the last 7 complete days, else unknown (never a guess)."""
    since = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    pts = [(h["day"], h["stores"][store_id]) for h in history
           if h.get("day", "") >= since and isinstance((h.get("stores") or {}).get(store_id), int)]
    if len(pts) >= 2:
        (d0, b0), (d1, b1) = pts[0], pts[-1]
        days = (date.fromisoformat(d1) - date.fromisoformat(d0)).days
        if days >= 1:
            return (b1 - b0) / days, f"measured: {_size(b1 - b0)} in {days} day{'s' if days != 1 else ''}"
    window = [b for d, b in (recent or {}).items() if since <= d < today]
    if window:
        return sum(window) / 7, "estimated from the dated files of the last 7 days"
    return None, "needs two days of measurements"


def _cleanup(raw: dict | None, now: datetime) -> tuple[dict | None, str | None]:
    """T-1551: the store's last clean-up in words, and the reason it needs a check (never run, failed, or older than
    its expected hours), from the survey's ``cleanup`` record. (None, None) for a store that declares none."""
    if not isinstance(raw, dict):
        return None, None
    at = parse_iso_utc(raw.get("at"))
    when = _ist_text(at)
    state = raw.get("state")
    verb = raw.get("verb") or "removed"   # T-1630: the Operations archive gains the days it records ("archived")
    out = {"at": raw.get("at"), "state": state, "by": raw.get("by"), "removed": raw.get("removed"),
           "compacted_late": raw.get("compacted_late"), "failed": raw.get("failed") or [],
           "kept_uncompacted": raw.get("kept_uncompacted") or [], "kept": raw.get("kept") or []}
    if state == "none" or at is None:
        if state == "unreadable":
            return {**out, "text": f"record unreadable ({raw.get('error') or 'no reason'})"}, "its clean-up record could not be read"
        return {**out, "text": "never recorded"}, "no clean-up has been recorded"
    text = f"{when}: {raw.get('removed') or 0} day(s) {verb}"
    if raw.get("compacted_late"):
        text += f", {raw['compacted_late']} late day(s) turned into bars first"
    kinds = {_kept_kind(str(f.get("error") or "")) for f in out["failed"]}
    if state == "failed" and out["failed"] and kinds <= {"archive", "copy"}:
        # T-3809: the clean-up did not fail: it kept old days on purpose until their copies exist (T-3028). Review S6/S7:
        # said only for a missing copy, and which one: the archive on D: (the after-close Kite archive job builds it)
        # or the external drive (the nightly archive copy); a data fault keeps the failed words below
        days = ", ".join(f.get("day", "?") for f in out["failed"])
        wait = " and ".join(w for k, w in (("archive", "their archive on D: (the after-close Kite archive job builds it)"),
                                           ("copy", "their copy on the external drive (the nightly archive copy)")) if k in kinds)
        return {**out, "text": f"{text}; kept {days}, waiting for {wait}"}, f"the clean-up ({when}) kept {days}, waiting for {wait}"
    if state == "failed":
        days = ", ".join(f.get("day", "?") for f in out["failed"]) or "some days"
        return {**out, "text": f"{text}; failed for {days}"}, f"the last clean-up ({when}) failed for {days}"
    limit = raw.get("expected_hours")
    age = _hours(now, at)
    if isinstance(limit, (int, float)) and age is not None and age > limit:
        return {**out, "text": text}, f"the last clean-up was {age:.0f} h ago ({when}); it runs once a day"
    return {**out, "text": text}, None


def _snapshot_fields(snap: Any) -> dict:
    """T-1558: the survey's snapshot rule (storage_survey.snapshot_rule, from the store registry) as the row's
    ``in_nightly_snapshot`` (False: left out on purpose; None: an older survey that did not say) and its words."""
    if not isinstance(snap, dict) or not isinstance(snap.get("excluded"), bool):
        return {"in_nightly_snapshot": None, "snapshot_note": None, "snapshot_why": None}
    if not snap["excluded"]:
        return {"in_nightly_snapshot": True, "snapshot_note": None, "snapshot_why": None}
    return {"in_nightly_snapshot": False, "snapshot_note": snap.get("shown") or "Not in the nightly backup",
            "snapshot_why": snap.get("why") or None}


def _kept(ret: dict) -> int | None:
    """The retention value when it is a positive whole number and not "kept forever"; its unit is ret['unit'] (days
    unless the survey says otherwise; T-2627: the history cache is capped in MB, which is not a number of days)."""
    value = ret.get("value")
    ok = isinstance(value, int) and not isinstance(value, bool) and value > 0 and not ret.get("forever")
    return value if ok else None


def _counts_as_session(day: date, schedule: shared.session.Schedule) -> bool:
    # review S5: a day the schedule cannot vouch for counts as a possible session, never as none
    known = schedule.is_trading_day(day)
    return bool(known) if known is not None else bool(shared.session.may_be_session(day, schedule=schedule))


def sessions_since_cleanup(raw: dict, cleanup: dict | None, schedule: shared.session.Schedule) -> int:
    """T-4164 (live 19 Nov: 'Option chain snapshots holds 7 sessions; its rule keeps 5 before today plus today: the
    clean-up may not be running' 12 h after its once-a-day clean-up ran): a clean-up that ran OK keeps N sessions before
    its own day plus that day; each session since then is on its way out at the next run, not a clean-up that is not
    running. The sessions after the clean-up's IST day up to the store's newest day; 0 without a clean-up that ran OK."""
    at = parse_iso_utc((cleanup or {}).get("at")) if (cleanup or {}).get("state") == "ok" else None
    last = raw.get("last_day")
    if at is None or not last:
        return 0
    try:
        day, end = at.astimezone(IST).date() + timedelta(days=1), date.fromisoformat(str(last))
    except ValueError:
        return 0
    count = 0
    while day <= end:
        count += 1 if _counts_as_session(day, schedule) else 0
        day += timedelta(days=1)
    return count


def sessions_held(raw: dict, schedule: shared.session.Schedule) -> int | None:
    """T-3809 (System page 17 Nov: "Option chain snapshots 9 days held, kept 5" while it held exactly its 5 sessions plus
    the Muhurat session): the sessions a trading-day store holds: its dated days that were sessions when the survey
    names them (``days_with_data`` counts only days with files), else the sessions from its first to its last day."""
    def counts(day: date) -> bool:
        return _counts_as_session(day, schedule)

    dated = raw.get("dated_days")
    if isinstance(dated, list) and dated:
        try:
            return sum(1 for d in dated if counts(date.fromisoformat(str(d))))
        except ValueError:
            return None
    first, last = raw.get("first_day"), raw.get("last_day")
    if not first or not last:
        return None
    try:
        day, end = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError:
        return None
    count = 0
    while day <= end:
        if counts(day):
            count += 1
        day += timedelta(days=1)
    return count


CAP_CEILING = 1.5   # review S6, UNCALIBRATED: a size-capped store's file may exceed its cap by index and free pages up to this


def _in_session(at: datetime, schedule: shared.session.Schedule) -> bool:
    """True when `at` is inside its day's trading window on a verified trading day (the one session owner)."""
    day = at.astimezone(IST).date()
    if not schedule.is_trading_day(day):
        return False
    window = schedule.trading_window(day)
    return bool(window) and schedule.at(day, window[0]) <= at <= schedule.at(day, window[1])


def _kept_kind(error: str) -> str:
    """Review S6/S7: why a clean-up kept a day (shared.contracts.archive_copy / market_data.archive words): 'archive' (no
    archive of the day on D: yet), 'copy' (no verified external-drive copy yet), else 'fault' (the archive holds fewer
    rows, a file is missing or does not match: a real data fault)."""
    if "no archive of" in error:
        return "archive"
    if any(k in error for k in ("external-drive copy", "not recorded as verified", "Mirror-Archive")):
        return "copy"
    return "fault"


def _kept_reason(cleanup: dict | None) -> str | None:
    """T-3809: the first reason a clean-up kept an old day (the owner's own words: "kept: ..."), for the row's why."""
    for f in (cleanup or {}).get("failed") or []:
        error = str(f.get("error") or "")
        if error.startswith("kept: "):
            return f"{f.get('day')}: {error[len('kept: '):]}"
    for k in (cleanup or {}).get("kept") or []:   # T-3962: a clean-up that ran ok and kept a day on purpose (raw capture)
        if isinstance(k, dict) and k.get("day"):
            return f"{k['day']}: {str(k.get('reason') or 'no reason recorded')}"
    return None


def _store_row(raw: dict, history: list[dict], today: str, now: datetime,
               schedule: shared.session.Schedule | None = None, measured: datetime | None = None) -> dict:
    ret = raw.get("retention") or {}
    # T-3809 (17 Nov: "Operations log: the last clean-up was 5 h ago" for an hourly clean-up that ran 9 min before the
    # 6-hourly survey): a clean-up's age is judged at the time the survey read its record, not at serve time (an old
    # survey is its own problem line)
    cleanup, cleanup_why = _cleanup(raw.get("cleanup"), measured or now)
    row = {"id": raw.get("id"), "name": raw.get("name") or raw.get("id"), "holds": raw.get("holds", ""),
           "where": raw.get("volumes") or [], "paths": raw.get("paths") or [], "state": raw.get("state"),
           "bytes": raw.get("bytes"), "files": raw.get("files"), "first_day": raw.get("first_day"),
           "last_day": raw.get("last_day"), "span_days": raw.get("span_days"),
           "days_with_data": raw.get("days_with_data"), "dates_from": raw.get("dates_from"),
           "retention": ret.get("text") or "no rule recorded", "retention_setting": ret.get("setting"),
           "kept_forever": bool(ret.get("forever")),
           "kept_days": _kept(ret) if (ret.get("unit") or "days") == "days" else None,
           "kept_limit": f"{_kept(ret)} {ret['unit']}" if (ret.get("unit") or "days") != "days" and _kept(ret) else None,
           "last_cleanup": cleanup, **_snapshot_fields(raw.get("snapshot"))}
    growth, basis = store_growth(row["id"], history, raw.get("recent_bytes_by_day"), today) \
        if raw.get("state") == "ok" else (None, "unknown: the store was not read")
    row["growth_bytes_per_day"], row["growth_basis"] = (round(growth) if growth is not None else None), basis
    if raw.get("state") == "missing":
        return {**row, "level": "check", "why": f"not found: {raw.get('reason') or 'nothing on disk'}"}
    if raw.get("state") != "ok":
        return {**row, "level": "check", "why": f"could not be read: {raw.get('reason') or 'no reason given'}"}
    keep = row["kept_days"]
    kept = _kept_reason(raw.get("cleanup"))
    if kept and cleanup_why:
        cleanup_why = f"{cleanup_why}; kept {kept}"
    elif kept:   # T-3962: it ran ok and kept an old day on purpose: that is the answer, not "may not be running"
        cleanup_why = f"the last clean-up kept {kept}"
    if raw.get("empty_by_design"):   # the survey's empty_ok
        # review S6: empty by design only off-session; in session the store should be filling
        if measured is not None and schedule is not None and _in_session(measured, schedule):
            return {**row, "held_text": "empty", "level": "check",
                    "why": f"empty during the session ({_ist_text(measured)}): it should be filling now"}
        return {**row, "held_text": "empty", "level": "ok", "why": raw.get("reason")}
    # T-3809: a trading-day rule keeps N sessions before today plus today: held and kept are both said in sessions
    session_keep = _kept(ret) if ret.get("unit") == "trading days" else None
    if session_keep and schedule is not None:
        held = sessions_held(raw, schedule)
        dated = raw.get("dated_days") if isinstance(raw.get("dated_days"), list) else []
        off = len(dated) - held if held is not None and dated else 0
        row = {**row, "sessions_held": held, "kept_text": f"{session_keep} sessions + today",
               "held_text": None if held is None else f"{held} session{'s' if held != 1 else ''}"
               + (f" + {off} other day{'s' if off != 1 else ''}" if off > 0 else "")}
        # T-3789 (19 Nov 2026: "Raw market capture holds 5 sessions; its rule keeps 3 ... the clean-up may not be
        # running" while the clean-up ran every day): a store whose old day leaves in two steps (the raw capture: the
        # day is reduced first, its originals go at the next run, once the reduced copy is verified on the external
        # drive) holds that many sessions more by its own rule (the catalogue's pending_sessions): said, not flagged
        pending = ret.get("pending_sessions") if isinstance(ret.get("pending_sessions"), int) else 0
        since = sessions_since_cleanup(raw, cleanup, schedule)
        if held is not None and held > session_keep + 1 + max(pending, 0) + since:
            return {**row, "level": "check",
                    "why": f"holds {held} sessions; its rule keeps {session_keep} before today plus today"
                    + (f" and {pending} on the way out" if pending > 0 else "")
                    + (f"; {cleanup_why}" if cleanup_why else ": the clean-up may not be running")}
        if held is not None and held > session_keep + 1 and not cleanup_why:
            return {**row, "level": "ok",
                    "why": f"holds {held} sessions: {session_keep} before today plus today, and {held - session_keep - 1} "
                           f"older on the way out ({ret.get('pending_why') or 'removed at the next clean-up'})"}
    # a rule of N whole days keeps N days plus today (N + 1 dates). T-2972 root cause (16 Nov 01:11 survey: "holds 9
    # days but its rule keeps 7" on a correct prune): a store cleaned by whole UTC days, read as IST dates, spans one
    # date more (its newest rows after 18:30 UTC are already tomorrow in IST; the nightly survey runs then).
    allowed = (keep + 2 if ret.get("day_basis") == "utc" else keep + 1) if keep else None
    if keep:
        row = {**row, "kept_text": f"{keep} days + today" + (" (UTC days)" if ret.get("day_basis") == "utc" else "")}
    if keep and isinstance(row["span_days"], int) and row["span_days"] > allowed:
        return {**row, "level": "check",
                "why": f"holds {row['span_days']} days but its rule keeps {keep}: the clean-up may not be running"
                + (f"; {cleanup_why}" if cleanup_why else "")}
    if cleanup_why:
        return {**row, "level": "check", "why": cleanup_why}
    limit_mb = _kept(ret) if ret.get("unit") == "MB" else None
    if limit_mb and isinstance(row["bytes"], int) and row["bytes"] > CAP_CEILING * limit_mb * 2 ** 20:
        # review S6: far above its cap the file is not just index and free pages: the trim may not be running
        return {**row, "level": "check",
                "why": f"the file is {_size(row['bytes'])}, over {CAP_CEILING:g} times its {limit_mb} MB cap: the trim "
                       "of the least recently used pieces may not be running"}
    if limit_mb and isinstance(row["bytes"], int) and row["bytes"] > limit_mb * 2 ** 20:
        # T-3809 (17 Nov: "history cache 288 MB, kept up to 256 MB"): the cap counts the cached pieces (decimal MB),
        # the survey measures the database file, which also holds its index and free pages
        return {**row, "level": "ok",
                "why": f"the file is {_size(row['bytes'])}: the {limit_mb} MB cap counts the cached candles inside it "
                       "(the file also holds the database's index and freed pages, which it reuses before it grows)"}
    return {**row, "level": "ok", "why": raw.get("reason")}


def _day_text(day: date) -> str:
    return day.strftime("%a %d %b")


def _safety_window(now: datetime, window: list[str], schedule: shared.session.Schedule) -> bool | None:
    """True inside the hourly safety copy's window on a verified trading day (a special session counts), False
    outside it or on a weekend / holiday, None when the day is not verified (fail closed: cannot tell)."""
    local = now.astimezone(IST)
    start, end = (datetime.strptime(x, "%H:%M").time() for x in window)
    if not start <= local.time() <= end:
        return False
    return schedule.is_trading_day(local.date())


def after_close_expected(now: datetime, due: str, schedule: shared.session.Schedule
                         ) -> tuple[date | None, datetime | None, str | None]:
    """T-2597: the session whose after-close copy must exist at ``now`` and the earliest moment a copy of it counts
    (that session's last close: the end of its trading window), or (None, None, why) when it cannot be told. Walks back from today over the ONE trading-day
    answer (``Schedule.day_state``): a weekend, a holiday or a special session with pending times has no copy and is
    skipped; a session whose due time (``due``, a schedule anchor such as 'FO.close+150m') has not passed yet is
    skipped; an UNKNOWN day (no verified calendar) fails closed."""
    day = now.astimezone(IST).date()
    for _ in range(shared.session._SESSION_SEARCH_DAYS):
        state = schedule.day_state(day)
        if state == shared.session.UNKNOWN:
            return None, None, f"the market calendar for {_day_text(day)} is not verified"
        if state == shared.session.OPEN:
            due_t = shared.session.resolve_time(due, day, schedule)
            window = schedule.trading_window(day)   # the day's last close (FO 15:40 under CAS)
            close = schedule.at(day, window[1]) if window else None
            if due_t is None or close is None:
                return None, None, f"no session times for {_day_text(day)}"
            if datetime.combine(day, due_t, IST) <= now:
                return day, close, None
        day -= timedelta(days=1)
    return None, None, "no session found in the last two weeks"


def _after_close_row(row: dict, now: datetime, th: dict, schedule: shared.session.Schedule,
                     good: datetime | None) -> dict:
    session, close, why = after_close_expected(now, th["after_close_due"], schedule)
    last = f"last good copy {_ist_text(good)}" if good else "no good copy recorded"
    if session is None:
        return {**row, "level": "check", "word": "Cannot tell", "why": f"{last}; {why}"}
    row = {**row, "expected_session": session.isoformat()}
    if good is not None and good >= close:
        return {**row, "level": "ok", "word": "Done", "why": f"{last} (after the {_day_text(session)} close)"}
    if good is None:
        return {**row, "level": "act", "word": "Never", "why": f"no run recorded; the {_day_text(session)} copy is due"}
    return {**row, "level": "act", "word": "Old",
            "why": f"{last}; the copy after the {_day_text(session)} close is missing"}


def _backup_row(kind: str, name: str, limit_key: str | None, what: str, raw: dict | None, now: datetime,
                th: dict, schedule: shared.session.Schedule) -> dict:
    raw = raw or {}
    at, ok_at = parse_iso_utc(raw.get("at")), parse_iso_utc(raw.get("last_ok_at"))
    row = {"id": kind, "name": name, "what": what, "state": raw.get("state") or "none", "at": raw.get("at"),
           "last_ok_at": raw.get("last_ok_at"), "detail": raw.get("detail") or "", "limit_hours": th.get(limit_key) if limit_key else None}
    when = _ist_text(at)
    if kind == "external":
        if row["state"] == "ok":
            return {**row, "level": "ok", "word": "Copied", "why": f"last copy {when}"}
        if row["state"] == "failed":   # review 17 Nov: a failed copy step said "Never", as if it had never been tried
            good = f"; last good {_ist_text(ok_at)}" if ok_at else "; no good copy recorded"
            return {**row, "level": "act", "word": "Failed",
                    "why": row["detail"] or f"the last copy at {when} failed{good}"}
        if row["state"] == "running":   # T-3809: the newest nightly run has not reached a step yet (not a fault)
            return {**row, "level": "ok", "word": "Running", "why": row["detail"] or "the nightly run is still on its way"}
        return {**row, "level": "check", "word": "Waiting" if row["state"] == "waiting" else "Never",
                "why": row["detail"] or "no external-drive copy recorded"}
    if row["state"] == "failed":
        good = f"; last good {_ist_text(ok_at)}" if ok_at else "; no good copy recorded"
        return {**row, "level": "act", "word": "Failed", "why": f"the last run at {when} failed{good}"}
    if kind == "after_close":
        return _after_close_row(row, now, th, schedule, None if row["state"] == "none" else (ok_at or at))
    if kind == "safety":
        expected = _safety_window(now, th["safety_window_ist"], schedule)
        if expected is None:
            return {**row, "level": "check", "word": "Cannot tell",
                    "why": f"the market calendar for {_day_text(now.astimezone(IST).date())} is not verified"}
        if not expected:
            if row["state"] == "none":
                return {**row, "level": "ok", "word": "Not run yet", "why": "runs only during the session"}
            return {**row, "level": "ok", "word": "Done", "why": f"last copy {_ist_text(ok_at or at)}; runs only during the session"}
    if row["state"] == "none":
        return {**row, "level": "act" if kind != "safety" else "check", "word": "Never", "why": "no run recorded"}
    age = _hours(now, ok_at or at)
    limit = float(th[limit_key])
    if age is not None and age > limit:
        return {**row, "level": "act", "word": "Old",
                "why": f"the last good copy is {age:.0f} h old ({_ist_text(ok_at or at)}); expected within {limit:g} h"}
    if row["state"] == "waiting":   # 19 Nov 2026: a copy that waited is not a failure; the last good one is still in time
        good = f"last good copy {_ist_text(ok_at)}" if ok_at else "no good copy recorded yet"
        return {**row, "level": "check", "word": "Waiting",
                "why": f"the {when} copy is waiting: {row['detail'] or 'a database was in use'}; {good}"}
    return {**row, "level": "ok", "word": "Done", "why": f"last good copy {_ist_text(ok_at or at)}"}


def external_drive_row(row: dict, drive: dict | None) -> dict:
    """T-3353 (owner 12 Nov 2026: the E: drive must hold a backup at all times): the external-copy row says in plain
    words when the watchdog finds the drive not attached (storage.json ``external_drive``); otherwise unchanged."""
    if not isinstance(drive, dict) or drive.get("attached") is not False:
        return row
    since = _ist_text(parse_iso_utc(drive.get("missing_since")))
    letter = drive.get("drive") or "The backup drive"
    return {**row, "level": "act", "word": "Drive missing",
            "why": f"{letter} is not attached{f' (since {since})' if since else ''}: no copy can reach it; plug it in"}


def _disk_row(did: str, name: str, disk: dict | None, growth: float | None, basis: str, th: dict,
              warn_gb: float | None, watch_gb: float | None = None) -> dict:
    if not disk or not isinstance(disk.get("free_bytes"), (int, float)):
        return {"id": did, "name": name, "level": "check", "free_bytes": None, "total_bytes": None, "headroom_days": None,
                "growth_bytes_per_day": growth, "basis": basis, "why": "free space unknown"}
    free = disk["free_bytes"]
    days = None if not growth or growth <= 0 else round(free / growth, 1)
    row = {"id": did, "name": name, "free_bytes": free, "total_bytes": disk.get("total_bytes"),
           "growth_bytes_per_day": None if growth is None else round(growth), "headroom_days": days, "basis": basis}
    if warn_gb is not None and free < warn_gb * GIB:
        return {**row, "level": "act", "why": f"only {_size(free)} free (the disk guard warns below {warn_gb:g} GB)"}
    if days is not None and days < th["headroom_act_days"]:
        return {**row, "level": "act", "why": f"full in about {days:.0f} days at the current growth"}
    if days is not None and days < th["headroom_check_days"]:
        return {**row, "level": "check", "why": f"full in about {days:.0f} days at the current growth"}
    if watch_gb is not None and free < watch_gb * GIB:   # owner 16 Nov 2026: the drive should keep this much free
        return {**row, "level": "check", "why": f"{_size(free)} free, under the {watch_gb:g} GB this drive should keep free"}
    if days is None:
        return {**row, "level": "ok", "why": f"{_size(free)} free; growth {'unknown yet' if growth is None else 'none'}"}
    return {**row, "level": "ok", "why": f"{_size(free)} free, about {days:.0f} days at the current growth"}


def _gb(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


COMPACT_ONCE = ("It tries every hour and runs only with every container stopped and no tests in WSL, which on a trading "
                "day leaves almost no time; it runs by itself when the stack rests on a day off. To run it once: "
                "scripts\\mm.ps1 rest, then in a PowerShell opened as administrator: powershell -NoProfile -ExecutionPolicy "
                "Bypass -File D:\\MarketMind\\deploy\\docker\\Compact-Disks.ps1, then scripts\\mm.ps1 start")


def _disk_file_rows(raw: dict | None, now: datetime, th: dict) -> list[dict]:
    """T-3086: Docker's disk file on the drive (docker_data.vhdx) against the data it holds, and the weekly compact
    that gives the gap back. Sizes in GB as measured (decimal, DockerFootprint.ps1). No rows from a storage file
    written before T-3086 (no ``disk_files``). ``check`` when it was never measured or the measurement is older than
    ``disk_file_old_hours``, when the file holds ``disk_file_slack_check_gb`` or more than it uses (T-3889: the
    compaction gives it back with the stack at rest), or when no compact succeeded within its weekly repeat plus a
    day; else ``ok``."""
    if not isinstance(raw, dict):   # a storage file from before T-3086: nothing to show, not a problem
        return []
    rows = []
    for f in raw.get("files") or []:
        if not isinstance(f, dict):
            continue
        size, data, slack = _gb(f.get("file_gb")), _gb(f.get("data_gb")), _gb(f.get("slack_gb"))
        at = parse_iso_utc(f.get("measured_at"))
        row = {"id": f"{f.get('id') or 'disk'}_file", "name": f.get("name") or "Disk file", "file_gb": size,
               "data_gb": data, "slack_gb": slack, "measured_at": f.get("measured_at"),
               "build_cache_gb": _gb(f.get("build_cache_gb")), "images_gb": _gb(f.get("images_gb")),
               "volumes_gb": _gb(f.get("volumes_gb"))}
        if size is None or at is None:
            rows.append({**row, "level": "check", "why": "not measured yet: the daily clean-up records it"})
            continue
        text = f"{size:.1f} GB on the drive for {data:.1f} GB of data" if data is not None else f"{size:.1f} GB on the drive"
        if slack is not None:   # T-3340: the reclaimable gap; every line stays under 100 characters
            text += f"; {slack:.1f} GB a compact gives back"
        age = _hours(now, at)
        if age is not None and age > th["disk_file_old_hours"]:
            rows.append({**row, "level": "check", "why": f"{text} ({age:.0f} h old, {_ist_text(at)})"})
            continue
        if slack is not None and slack >= float(th["disk_file_slack_check_gb"]):   # T-3889: say the gap and its one step
            rows.append({**row, "level": "check", "why": f"{slack:.0f} GB {COMPACT_AT_REST} ({_ist_text(at)})"})
            continue
        rows.append({**row, "level": "ok", "why": f"{text} ({_ist_text(at)})"})
    compact = raw.get("compact") if isinstance(raw.get("compact"), dict) else {}
    every = compact.get("every_days")
    when = " ".join(x for x in (f"every {every} days" if every else None,
                                f"from {compact['day']} {compact.get('time_ist') or ''} IST".rstrip() if compact.get("day") else None) if x)
    ok_at, tried_at = parse_iso_utc(compact.get("last_ok_at")), parse_iso_utc(compact.get("last_attempt_at"))
    tried = f"; last try {_ist_text(tried_at)}: {compact['last_attempt']}" if tried_at and compact.get("last_attempt") else ""
    row = {"id": "compact", "name": "Disk file compact", "last_ok_at": compact.get("last_ok_at"),
           "last_attempt_at": compact.get("last_attempt_at"), "last_attempt": compact.get("last_attempt"),
           "every_days": every, "schedule": when or None}
    age = _hours(now, ok_at)
    if ok_at is None:
        # T-3809 (System page 17 Nov: "Disk file compact: Never" with 52 GB to give back): the hourly try is refused
        # whenever anything runs; on a trading day its only window is the night rest before the 04:30 snapshot's gap,
        # so it runs when the stack rests on a day off, or once by hand. The one step is said in words.
        rows.append({**row, "level": "check", "why": f"no compact has succeeded yet ({when or 'no schedule recorded'}){tried}. "
                     + COMPACT_ONCE})
    elif isinstance(every, (int, float)) and age is not None and age > (every + 1) * 24:
        rows.append({**row, "level": "check",
                     "why": f"the last compact was {age / 24:.0f} days ago ({_ist_text(ok_at)}); it runs {when}{tried}"})
    else:
        rows.append({**row, "level": "ok", "why": f"last compact {_ist_text(ok_at)}" + (f"; runs {when}" if when else "")})
    return rows


def drive_consumers(facts: dict | None, disk_files: dict | None, *, shown: int = DRIVE_CONSUMERS_SHOWN) -> list[dict]:
    """T-3889: the big consumers of the data drive, biggest first, in decimal GB like the disk file measurement
    (DockerFootprint.ps1): the Docker and WSL disk files (the daily clean-up's record) and each local-data folder
    (the watchdog's newest daily folder sizes, ``host_drive.folders``). Only measured sizes; past ``shown`` the rest
    are one "other folders" line. Pure."""
    out = []
    for f in (disk_files or {}).get("files") or [] if isinstance(disk_files, dict) else []:
        size = _gb(f.get("file_gb")) if isinstance(f, dict) else None
        if size is not None:
            out.append({"name": f.get("name") or "Disk file", "gb": round(size, 1), "kind": "disk_file",
                        "measured_at": f.get("measured_at")})
    day = (facts or {}).get("folders_day")
    for name, size in ((facts or {}).get("folders") or {}).items():
        if isinstance(size, int) and not isinstance(size, bool):
            out.append({"name": f"{name} folder", "gb": round(size / 1e9, 1), "kind": "folder", "measured_on": day})
    out.sort(key=lambda c: -c["gb"])
    if len(out) > shown:
        rest = out[shown - 1:]
        out = out[:shown - 1] + [{"name": f"{len(rest)} other folders", "gb": round(sum(c["gb"] for c in rest), 1),
                                  "kind": "folder", "measured_on": day}]
    return out


def _drive_row(body: dict, store_growth: float | None, grown: str, th: dict, warn_gb, watch_gb) -> dict:
    """T-3889 (17 Nov 2026: "Docker data disk 951.7 GB free, about 568 days" while D: had 109 GB): the drive that holds
    local-data and the Docker and WSL disk files, read on the host (storage.json ``host_drive``, the watchdog's
    reading), never the survey's own disk (the VM's virtual disk). A storage file written before T-3889 falls back to
    ``backup_disk``, which the watchdog measures on the same local-data folder. Growth a day = the local-data folders'
    measured trend (clean-ups count, so never below 0 in sum) plus the stores' growth inside Docker's disk file. The
    reason says what the compaction can give back when the disk files were measured."""
    facts = body.get("host_drive") if isinstance(body.get("host_drive"), dict) else None
    disk = facts or body.get("backup_disk")
    letter = str((facts or {}).get("drive") or "").strip()
    folders = _gb((facts or {}).get("folders_growth_bytes_per_day"))
    parts = [g for g in (folders, store_growth) if g is not None]
    growth = max(0.0, sum(parts)) if parts else None
    folder_text = (f"local-data's folders over the last {facts.get('folders_trend_days')} days"
                   if folders is not None else "local-data's folders: trend not measured yet (needs two daily sizes)")
    basis = f"{folder_text}, plus the stores inside Docker's disk file ({grown})"
    if not facts and disk:
        basis += "; read with the backup copies' free space (the watchdog has not written the drive's own reading yet)"
    th_row = _disk_row("drive", f"Data drive {letter}".strip(), disk, growth, basis, th, warn_gb, watch_gb)
    files = [f for f in ((body.get("disk_files") or {}).get("files") or []) if isinstance(f, dict)] \
        if isinstance(body.get("disk_files"), dict) else []
    slacks = [s for s in (_gb(f.get("slack_gb")) for f in files) if s is not None]
    slack = round(sum(slacks), 1) if slacks else None
    row = {**th_row, "drive": letter or None, "measured_at": (facts or {}).get("measured_at"),
           "consumers": drive_consumers(facts, body.get("disk_files")), "slack_gb": slack}
    if slack and th_row.get("free_bytes") is not None:
        row["why"] = f"{th_row['why']}; {slack:.0f} GB {COMPACT_AT_REST}"
    return row


def same_drive(host_drive: Any, backup_disk: Any) -> bool:
    """T-4083 (4): the backup copies are measured on the drive that holds them; when that is the drive that holds local-data
    (same total size, both measured on the host) they are one drive."""
    totals = [d.get("total_bytes") if isinstance(d, dict) else None for d in (host_drive, backup_disk)]
    return all(isinstance(t, int) and not isinstance(t, bool) and t > 0 for t in totals) and totals[0] == totals[1]


def _by_level(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: LEVELS.index(r.get("level", "check")))   # stable: catalogue order within a level


def build_view(body: dict | None, now: datetime, *, th: dict | None = None,
               schedule: shared.session.Schedule | None = None, body_error: str | None = None,
               host_disk_facts: str | None = None) -> dict:
    """The page body from the host's storage.json (``body``; None when it is missing or unreadable: ``body_error``).
    ``schedule``: the session schedule (default ``shared.session.load()``, which never raises: an unreadable one is
    UNVERIFIED, so the session-bound copies read "cannot tell"). ``host_disk_facts``: the watchdog's status.json line
    when it could not write D:'s free space for the raw capture's disk guard (T-3788; None = written): a check row."""
    th = {**DEFAULT_THRESHOLDS, **(th or {})}
    schedule = schedule or shared.session.load()
    body = body or {}
    survey = body.get("survey") or {}
    measured = parse_iso_utc(survey.get("measured_at"))
    today = now.astimezone(IST).date().isoformat()
    history = [h for h in body.get("history") or [] if isinstance(h, dict)]
    stores = [_store_row(s, history, today, now, schedule, measured) for s in survey.get("stores") or [] if isinstance(s, dict)]
    problems = []
    if not body:
        problems.append({"level": "check", "text": f"the storage survey file is not there: {body_error or 'not written yet'}"})
    elif not survey:
        problems.append({"level": "check", "text": f"no storage survey yet{': ' + body['survey_error'] if body.get('survey_error') else ''}"})
    else:
        age = _hours(now, measured)
        if age is not None and age > th["survey_old_hours"]:
            problems.append({"level": "check", "text": f"the sizes were measured {age:.0f} h ago ({_ist_text(measured)})"})
        if body.get("survey_error"):
            problems.append({"level": "check", "text": f"the last survey failed: {body['survey_error']}"})
    if host_disk_facts:   # T-3788: else the raw capture's D: guard could be off with nothing on screen
        problems.append({"level": "check", "id": "host_disk_facts", "text": str(host_disk_facts)})
    backups = body.get("backups") or {}
    backup_rows = [_backup_row(k, n, lim, what, backups.get(k), now, th, schedule) for k, n, lim, what in BACKUP_KINDS]
    if not backups:   # nothing read: unknown, not "never ran"
        backup_rows = [{**r, "level": "check", "word": "Unknown", "why": "the backup results were not read"} for r in backup_rows]
    backup_rows = [external_drive_row(r, body.get("external_drive")) if r["id"] == "external" else r for r in backup_rows]
    policy = body.get("policy") or {}
    growths = [s["growth_bytes_per_day"] for s in stores if s.get("growth_bytes_per_day") is not None]
    docker_growth = sum(max(0, g) for g in growths) if growths else None
    copies = int(policy.get("after_close_keep_days") or 0) + int(policy.get("snapshot_keep") or 0)
    warn_gb = policy.get("disk_warn_gb")
    watch_gb = policy.get("disk_watch_gb")   # owner 16 Nov 2026: the drive that holds local-data (D:) keeps this free
    watch_gb = watch_gb if isinstance(watch_gb, (int, float)) and not isinstance(watch_gb, bool) else None
    grown = f"{len(growths)} of {len(stores)} stores have a measured growth so far" if stores else "no store measured"
    # T-3889: the host drive, never survey["disk"] (statvfs inside the survey container = the VM's virtual disk)
    drive = _drive_row(body, docker_growth, grown, th, warn_gb, watch_gb)
    backup = _disk_row("backup", "Backup drive", body.get("backup_disk"),
                       None if docker_growth is None or not copies else docker_growth * copies,
                       f"{copies} copies on this drive ({policy.get('after_close_keep_days', '?')} after-close days and "
                       f"{policy.get('snapshot_keep', '?')} nightly snapshot) each grow with the data; {grown}", th, warn_gb,
                       watch_gb)
    if same_drive(body.get("host_drive"), body.get("backup_disk")):
        # T-4083 (4): the backup copies sit under local-data, so on this machine the "Backup drive" row only repeated the data
        # drive's free space. One row per drive: the data drive's, with the copies named in its basis.
        disks = [{**drive, "basis": f"{drive['basis']}; the {copies} backup copies on this drive grow with the data"}]
    else:
        disks = [drive, backup]
    disk_files = _disk_file_rows(body.get("disk_files"), now, th) if body else []
    all_rows = backup_rows + disks + disk_files + stores + problems
    level = next((lv for lv in LEVELS if any(r.get("level") == lv for r in all_rows)), "ok")
    act = [r for r in backup_rows + disks + stores if r.get("level") == "act"]
    headline = ("Act now: " + "; ".join(f"{r['name']}: {r['why']}" for r in act)) if act else \
        ("Check: " + "; ".join([p["text"] for p in problems] + [f"{r['name']}: {r['why']}" for r in backup_rows + disks + disk_files + stores
                                                                if r.get("level") == "check"])) if level == "check" else \
        "All copies are current and the disks have room."
    total = sum(s["bytes"] for s in stores if isinstance(s.get("bytes"), int))
    return {"schema": SCHEMA, "computed_at": now.astimezone(timezone.utc).isoformat(), "level": level, "headline": headline,
            "measured_at": survey.get("measured_at"), "written_at": body.get("written_at"),
            "backups": _by_level(backup_rows), "disks": _by_level(disks), "disk_files": disk_files,
            "stores": _by_level(stores),
            "problems": problems, "volumes": survey.get("volumes") or {}, "total_bytes": total if stores else None,
            "read_only": True}


class StorageView:
    """Cached, single-flight, off-loop build of the view."""

    def __init__(self, path: Path, *, ttl: float = 60.0, th: dict | None = None,
                 schedule: shared.session.Schedule | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 monotonic: Callable[[], float] = time.monotonic):
        self.path, self.ttl, self.th, self.schedule = path, ttl, th, schedule
        self._now, self._monotonic = now, monotonic
        self._lock = asyncio.Lock()
        self._cached: tuple[float, dict] | None = None
        self.builds = 0

    def _build(self) -> dict:
        self.builds += 1
        body, error = None, None
        try:
            body = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            error = "the watchdog has not written it on this machine"
        except (OSError, ValueError) as exc:
            error = f"unreadable ({type(exc).__name__})"
        return build_view(body if isinstance(body, dict) else None, self._now(), th=self.th or thresholds(),
                          schedule=self.schedule, body_error=error, host_disk_facts=self._host_disk_facts())

    def _host_disk_facts(self) -> str | None:
        """T-3788: the watchdog's ``host_disk_facts`` line in status.json beside storage.json (its card's file); an
        unreadable status file is the watchdog card's problem (system_status), not this view's: None."""
        try:
            line = json.loads((self.path.parent / "status.json").read_text(encoding="utf-8")).get("host_disk_facts")
        except (OSError, ValueError, AttributeError):
            return None
        return line if isinstance(line, str) and line.strip() else None

    async def get(self) -> dict:
        cached = self._cached
        if cached and self._monotonic() - cached[0] < self.ttl:
            return {**cached[1], "cache_age_seconds": round(self._monotonic() - cached[0], 1)}
        async with self._lock:
            cached = self._cached
            if cached and self._monotonic() - cached[0] < self.ttl:
                return {**cached[1], "cache_age_seconds": round(self._monotonic() - cached[0], 1)}
            view = await asyncio.to_thread(self._build)
            self._cached = (self._monotonic(), view)
            return {**view, "cache_age_seconds": 0.0}


def build_router(view: StorageView | None = None) -> APIRouter:
    router = APIRouter()
    state_dir = Path(os.getenv("MARKETMIND_STATE_DIR", "/var/lib/marketmind"))
    storage = view or StorageView(state_dir / "storage.json")

    @router.get("/api/ideas/operations/storage")
    async def get_storage() -> dict[str, Any]:
        """T-1516: what each data store holds, how many days, size, growth, retention, the copies and disk headroom."""
        return await storage.get()

    router.storage_view = storage
    return router
