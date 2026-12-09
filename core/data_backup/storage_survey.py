"""T-1516 (owner 23 Oct 2026: "we are not getting any details on how data storage is working, how many days of data is
being stored"): the read-only storage survey behind System > Storage. Standard library only (PyYAML is used when the
image has it, only to read a retention value).

Two halves, one module:

* ``survey`` runs INSIDE a throwaway container that mounts every data volume READ-ONLY under ``--root`` (the host
  watchdog starts it: deploy/docker/watchdog.py ``storage_step``). For each store of core/config/storage_stores.json it
  measures the size and file count, the first and last day held (from file names, the first/last bytes of JSON files,
  file times, or MIN/MAX of one column through a read-only SQLite connection), the bytes per dated day of the last
  week, and resolves the retention rule's value from core/config. Each store fails on its own with a reason; a store with
  nothing on disk is reported ``missing``. It never writes: databases are opened ``mode=ro`` (connect_db() would set WAL,
  which is a write; same rule as data_backup.snapshot).

      python -m data_backup.storage_survey --root /v --catalogue /opt/core/config/storage_stores.json \\
          --config-dir /opt/core/config

* ``backups`` / ``host_body`` run on the HOST (the watchdog loads this file by path): the last after-close copy,
  hourly safety copy, nightly snapshot and external-drive copy from local-data/volume-backup/copies.jsonl and
  local-data/snapshots/nightly.jsonl, the host disk, and one size sample per IST day (the growth history). The result is
  local-data/docker/watchdog/storage.json, which the decisions service reads read-only (GET /api/ideas/operations/storage).

Paths in the output are volume keys and paths inside a volume, never a host path. Secret file names are skipped.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "mm.storage_survey.v1"
IST = timezone(timedelta(hours=5, minutes=30))
BUSY_MS = 5_000
SECRET_PATTERNS = (".env", ".env.*", "*.env", "session.env", "*.key", "*.pem", "client-token", "session_token",
                   "service-token", ".kite-env-*", ".kite-session-*")
NAME_DATE = re.compile(r"(?<!\d)(20\d{2})-?(0[1-9]|1[0-2])-?(0[1-9]|[12]\d|3[01])(?!\d)")
TEXT_DATE = re.compile(r"(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
STAMP_DATE = re.compile(r"(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?=[T ]\d)")   # a candle / row time stamp
CONTENT_SUFFIXES = (".json", ".jsonl", ".ndjson", ".csv")
HEAD_BYTES, TAIL_BYTES = 700, 400
RECENT_DAYS = 8                       # bytes per dated day kept for the growth estimate (a week plus today)
HISTORY_KEEP = 14                     # daily size samples kept in storage.json
DATES_FROM = {"sqlite": "the database's own dates", "names": "the dates in the file names",
              "content": "the first and last candle in each file", "mtime": "when the files were last written",
              "none": "not dated"}


def is_secret(name: str) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in SECRET_PATTERNS)


def _day(y: str, m: str, d: str) -> str | None:
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return None


def name_day(rel: str) -> str | None:
    """The first valid calendar date written in a path ('2026-10-23', '20261023', 'date=2026-10-23')."""
    for m in NAME_DATE.finditer(rel):
        day = _day(*m.groups())
        if day:
            return day
    return None


def _text_days(text: str, pattern: re.Pattern = TEXT_DATE) -> list[str]:
    return [d for d in (_day(*m.groups()) for m in pattern.finditer(text)) if d]


def _stamp_days(text: str) -> list[str]:
    """Dates of time stamps first (a candle's '2026-10-23T09:15'); a bare date (an expiry in the file's header or
    footer) only when the text has no time stamp."""
    return _text_days(text, STAMP_DATE) or _text_days(text)


def value_day(value) -> str | None:
    """A database value as an IST calendar day: ISO text with or without a zone, a bare day, or epoch s / ms."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, timezone.utc).astimezone(IST).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text if _day(*text.split("-")) else None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        days = _text_days(text)
        return days[0] if days else None
    if parsed.tzinfo is None:
        return parsed.date().isoformat()
    return parsed.astimezone(IST).date().isoformat()


def _mtime_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(IST).date().isoformat()


def walk_volume(root: Path) -> list[tuple[str, int, float]]:
    """(relative posix path, bytes, mtime) of every file below root; secrets are left out, symlinks not followed."""
    out = []
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            if is_secret(name):
                continue
            full = os.path.join(dirpath, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            out.append((Path(full).relative_to(root).as_posix(), st.st_size, st.st_mtime))
    return out


def matches(rel: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(rel, p) for p in patterns or ())


def _content_days(path: Path) -> tuple[str | None, str | None]:
    try:
        with path.open("rb") as fh:
            head = fh.read(HEAD_BYTES)
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - TAIL_BYTES))
            tail = fh.read(TAIL_BYTES)
    except OSError:
        return None, None
    first = _stamp_days(head.decode("utf-8", "replace"))
    last = _stamp_days(tail.decode("utf-8", "replace"))
    return (min(first) if first else None), (max(last) if last else (max(first) if first else None))


def _sqlite_range(path: Path, table: str, column: str) -> tuple[str | None, str | None]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column):
        raise ValueError("table and column must be plain names")
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=BUSY_MS / 1000)
        try:
            low, high = conn.execute(f'SELECT MIN("{column}"), MAX("{column}") FROM "{table}"').fetchone()
        finally:
            conn.close()
    except sqlite3.OperationalError:
        # a read-only mount without the -shm side file cannot be opened in WAL mode: read the file as it is
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=BUSY_MS / 1000)
        try:
            low, high = conn.execute(f'SELECT MIN("{column}"), MAX("{column}") FROM "{table}"').fetchone()
        finally:
            conn.close()
    return value_day(low), value_day(high)


def _dig(data, dotted: str):
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(dotted)
        node = node[part]
    return node


def retention(spec: dict, config_dir: Path | None) -> dict:
    """{text, setting, value, forever, unit}: the rule in words, the setting that sets it and the unit of its value
    (days unless the registry says otherwise, e.g. a size cap in MB). T-2972: "day_basis": "utc" marks a store whose
    clean-up removes whole UTC days while its dates are read as IST days (the view allows that one day's spill)."""
    spec = spec or {}
    out = {**_retention(spec, config_dir), "unit": spec.get("unit") or "days",
           "day_basis": spec.get("day_basis") or "ist"}
    # T-3789 (19 Nov 2026): a store whose old day leaves in two steps holds that many sessions more by its own rule
    if isinstance(spec.get("pending_sessions"), int) and spec["pending_sessions"] > 0:
        out.update(pending_sessions=spec["pending_sessions"], pending_why=str(spec.get("pending_why") or ""))
    return out


def _retention(spec: dict, config_dir: Path | None) -> dict:
    if spec.get("kept") == "forever":
        return {"text": f"kept forever: {spec.get('why', 'nothing deletes it')}", "setting": None, "value": None, "forever": True}
    if spec.get("config"):
        setting = f"{spec['config']} {spec['key']}"
        try:
            import yaml  # noqa: PLC0415 - optional: the images have it; the host half never calls this
            data = yaml.safe_load((Path(config_dir or ".") / spec["config"]).read_text(encoding="utf-8"))
            value = _dig(data, spec["key"])
        except Exception as exc:  # noqa: BLE001 - an unreadable value is shown, never guessed
            return {"text": f"set by {setting} (value not read: {type(exc).__name__})", "setting": setting,
                    "value": None, "forever": False}
        return {"text": str(spec.get("rule", "{value}")).format(value=value), "setting": setting, "value": value,
                "forever": False}
    if spec.get("env"):
        default = spec.get("default")
        setting = f"{spec['env']} (container setting, code default {default})"
        if default == 0 and spec.get("zero"):
            return {"text": f"{spec['zero']} (code default; {spec['env']} sets a limit)", "setting": setting,
                    "value": default, "forever": True}
        return {"text": str(spec.get("rule", "{value}")).format(value=default) + " (code default)", "setting": setting,
                "value": default, "forever": False}
    return {"text": "no rule recorded", "setting": None, "value": None, "forever": False}


def _volumes(spec) -> list[str]:
    return list(spec) if isinstance(spec, list) else [spec]


def last_cleanup(spec: dict | None, root: Path, vols: list[str]) -> dict | None:
    """T-1551: the store's clean-up record (a small JSON file its owner writes after every run, e.g. the live-signals
    engine's spool/cleanup.json), read-only. None when the store declares no record; state 'none' when it is not there."""
    if not spec or not spec.get("file"):
        return None
    base = {"expected_hours": spec.get("expected_hours"), "by": spec.get("by")}
    if spec.get("verb"):   # T-1630: what the record's days mean for this store (the archive gains them: "archived")
        base["verb"] = str(spec["verb"])
    path = next((root / v / spec["file"] for v in vols if (root / v / spec["file"]).is_file()), None)
    if path is None:
        return {**base, "state": "none", "at": None}
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {**base, "state": "unreadable", "at": None, "error": type(exc).__name__}
    if not isinstance(body, dict):
        return {**base, "state": "unreadable", "at": None, "error": "not an object"}
    failed = body.get("failed") if isinstance(body.get("failed"), list) else []
    return {**base, "state": "ok" if body.get("ok") is True else "failed", "at": body.get("at"),
            "removed": len(body.get("removed") or []), "compacted_late": len(body.get("compacted_late") or []),
            "kept_uncompacted": list(body.get("kept_uncompacted") or [])[:20],
            # T-3962: the days a clean-up kept ON PURPOSE with the reason (the raw capture's retention.json ``kept``:
            # {day: reason}), so the page can say why the store holds more than its rule, never "may not be running"
            "kept": [{"day": str(d), "reason": str(r)[:160]} for d, r in sorted((body.get("kept") or {}).items())[:10]]
            if isinstance(body.get("kept"), dict) else [],
            "failed": [{"day": str(f.get("day")), "error": str(f.get("error"))[:160]} for f in failed[:10] if isinstance(f, dict)]}


def snapshot_rule(store: dict) -> dict:
    """T-1558: whether the nightly snapshot leaves this store out, from the store's own ``snapshot`` entry in the
    registry (the same entry data_backup/snapshot.py cache_exclusions reads; no second list): {excluded, why, shown}."""
    snap = store.get("snapshot") if isinstance(store.get("snapshot"), dict) else {}
    excluded = snap.get("excluded") is True
    return {"excluded": excluded, "why": str(snap.get("why") or "") if excluded else None,
            "shown": str(snap.get("shown") or "Not in the nightly backup") if excluded else None}


def measure_store(store: dict, root: Path, listing: dict[str, list], config_dir: Path | None, today: str) -> dict:
    vols = _volumes(store.get("volume"))
    out = {"id": store["id"], "name": store.get("name", store["id"]), "holds": store.get("holds", ""), "volumes": vols,
           "paths": store.get("paths", []), "dates_from": DATES_FROM.get((store.get("dates") or {}).get("kind", "none")),
           "snapshot": snapshot_rule(store), "class": store.get("class"), "refetch": store.get("refetch")}
    try:
        out["retention"] = retention(store.get("retention"), config_dir)
    except Exception as exc:  # noqa: BLE001
        out["retention"] = {"text": f"rule unreadable ({type(exc).__name__})", "setting": None, "value": None, "forever": False}
    if store.get("cleanup"):
        try:
            out["cleanup"] = last_cleanup(store.get("cleanup"), root, vols)
        except Exception as exc:  # noqa: BLE001 - the record's failure is shown, never the store's
            out["cleanup"] = {"state": "unreadable", "at": None, "error": type(exc).__name__}
    try:
        missing = [v for v in vols if listing.get(v) is None]
        if len(missing) == len(vols):
            return {**out, "state": "missing", "reason": f"volume {', '.join(missing)} is not mounted or does not exist"}
        files = []
        for v in vols:
            for rel, size, mtime in listing.get(v) or []:
                if matches(rel, store.get("paths")) and not matches(rel, store.get("exclude")):
                    files.append((v, rel, size, mtime))
        if not files and store.get("empty_ok"):
            # T-3809 (System page 17 Nov: "Raw capture spool: days unknown"): a store that is empty by design between
            # sessions is an empty store with its reason, not a missing one
            return {**out, "state": "ok", "bytes": 0, "files": 0, "first_day": None, "last_day": None, "span_days": None,
                    "days_with_data": 0, "recent_bytes_by_day": {}, "reason": str(store["empty_ok"]),
                    "empty_by_design": True}
        if not files:
            return {**out, "state": "missing", "bytes": 0, "files": 0,
                    "reason": f"nothing found at {', '.join(store.get('paths', []))} in {', '.join(vols)}"}
        dates = store.get("dates") or {"kind": "none"}
        kind = dates.get("kind", "none")
        first = last = None
        dated: dict[str, int] = {}
        days_with_data = None
        if kind == "sqlite":
            db = next((root / v / dates["file"] for v in vols if (root / v / dates["file"]).is_file()), None)
            if db is None:
                raise FileNotFoundError(f"{dates['file']} is not in {', '.join(vols)}")
            first, last = _sqlite_range(db, dates["table"], dates["column"])
        elif kind == "names":
            for _v, rel, size, _m in files:
                d = name_day(rel)
                if d:
                    dated[d] = dated.get(d, 0) + size
            if dated:
                first, last, days_with_data = min(dated), max(dated), len(dated)
        elif kind == "content":
            lows, highs = [], []
            for v, rel, _s, _m in files:
                if rel.lower().endswith(CONTENT_SUFFIXES):
                    lo, hi = _content_days(root / v / rel)
                    lows += [lo] if lo else []
                    highs += [hi] if hi else []
            first, last = (min(lows) if lows else None), (max(highs) if highs else None)
        elif kind == "mtime":
            days = [_mtime_day(m) for *_x, m in files]
            first, last = min(days), max(days)
        # nothing can be held from the future: a later date is a contract's expiry or a schedule, not data
        first = first if first and first <= today else None
        last = min(last, today) if last else None
        span = None
        if first and last:
            span = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        recent_from = (date.fromisoformat(today) - timedelta(days=RECENT_DAYS - 1)).isoformat()
        return {**out, "state": "ok", "bytes": sum(f[2] for f in files), "files": len(files),
                "first_day": first, "last_day": last, "span_days": span, "days_with_data": days_with_data,
                # T-3809: the dated days themselves (newest 60), so the view counts the sessions a store holds
                "dated_days": sorted(d for d in dated if d <= today)[-60:],
                "recent_bytes_by_day": {d: b for d, b in sorted(dated.items()) if d >= recent_from},
                "reason": None if first else ("not dated: its files carry no day, so only its size is measured"
                                              if kind == "none" else "no date could be read from this store")}
    except Exception as exc:  # noqa: BLE001 - one store's failure is that store's row, never the whole survey
        return {**out, "state": "failed", "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}


def survey(root: Path, catalogue: dict, config_dir: Path | None = None, now: datetime | None = None) -> dict:
    """Measure every store of the catalogue below ``root`` (one folder per volume key). Read-only."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date().isoformat()
    keys = sorted({v for s in catalogue.get("stores", []) for v in _volumes(s.get("volume"))})
    listing: dict[str, list | None] = {}
    volumes = {}
    for key in keys:
        path = root / key
        if not path.is_dir():
            listing[key] = None
            volumes[key] = {"state": "missing"}
            continue
        rows = walk_volume(path)
        listing[key] = rows
        volumes[key] = {"state": "ok", "bytes": sum(r[1] for r in rows), "files": len(rows)}
    disk = None
    for key in keys:
        if listing.get(key) is not None:
            usage = shutil.disk_usage(root / key)
            disk = {"total_bytes": usage.total, "free_bytes": usage.free, "measured_on": key}
            break
    stores = [measure_store(s, root, listing, config_dir, today) for s in catalogue.get("stores", [])]
    return {"schema": SCHEMA, "measured_at": now.astimezone(timezone.utc).isoformat(), "day": today,
            "stores": stores, "volumes": volumes, "disk": disk}


# ── host half: backup results, host disk, growth history ─────────────────────────────────────────────────────────────

def _jsonl(path: Path, limit: int = 2000) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


_HOST_PATH = re.compile(r"[A-Za-z]:\\[^\s:]*|/(?:mnt|home|opt|var|run)/[^\s:]*")


def _words(text, limit: int = 240) -> str:
    """A result line without host paths (the drive's folder is named in words), one line, bounded."""
    clean = _HOST_PATH.sub("the backup folder", " ".join(str(text or "").split()))
    return clean[:limit]


def _last(rows: list[dict], pick) -> tuple[dict | None, dict | None]:
    picked = [r for r in rows if pick(r)]
    last = picked[-1] if picked else None
    last_ok = next((r for r in reversed(picked) if r.get("ok") is True), None)
    return last, last_ok


def _kind_row(last: dict | None, last_ok: dict | None, **extra) -> dict:
    if not last:
        return {"state": "none", "at": None, "ok": None, "last_ok_at": None, "detail": "no run recorded", **extra}
    # 19 Nov 2026: a copy that waited (a database in use; its row says state "waiting", ok null) is not a failure
    state = "ok" if last.get("ok") is True else "waiting" if last.get("state") == "waiting" else "failed"
    return {"state": state, "at": last.get("at"), "ok": last.get("ok") is True,
            "seconds": last.get("seconds"), "last_ok_at": (last_ok or {}).get("at"),
            "detail": _words(last.get("detail")), **extra}


def backups(copies: Path, nightly: Path, now: datetime | None = None) -> dict:
    """The newest result of each copy kind (and the newest good one), from the two result files."""
    rows = _jsonl(copies)
    after, after_ok = _last(rows, lambda r: r.get("mode") == "after-close")
    safety, safety_ok = _last(rows, lambda r: r.get("mode") == "safety")
    snaps = _jsonl(nightly)
    snap, snap_ok = _last(snaps, lambda r: "ok" in r and r.get("event") is None)
    return {
        "after_close": _kind_row(after, after_ok, day=(after or {}).get("day"), files=(after or {}).get("files")),
        "safety": _kind_row(safety, safety_ok, databases=(safety or {}).get("databases")),
        "nightly": _kind_row(snap, snap_ok, snapshot=(snap or {}).get("snapshot")),
        "external": external_row(rows, snaps, now),
    }


# the steps that write to the external drive, each with its own row (16 Nov 2026: a failed external step used to fail
# the backup it copies, or was not shown at all): (where, how to pick its newest row, plain name)
EXTERNAL_STEPS = (
    ("copies", lambda r: r.get("mode") == "external-copy", "copy of the after-close backup"),
    ("nightly", lambda r: r.get("event") == "external_copy", "copy of the nightly snapshot"),
    ("nightly", lambda r: r.get("event") == "external_drill", "restore check of the copies on the drive"),
    ("nightly", lambda r: r.get("event") == "mirror", "market-data archive copy"),
)


def _step_state(row: dict) -> str:
    if row.get("state") in ("ok", "waiting", "failed"):
        return row["state"]
    text = str(row.get("detail", ""))
    if "not connected" in text or "not attached" in text or row.get("exit") == 2:
        return "waiting"
    return "ok" if row.get("exit") == 0 or row.get("ok") is True else "failed"


def _ist_clock(at) -> str:
    parsed = _parse_time(str(at or ""))
    return parsed.astimezone(IST).strftime("%d %b %H:%M") if parsed else "an unknown time"


# T-3809: the nightly task may run this long after its start (deploy/docker/Install-NightlySnapshot.ps1 limit 4 h 30 min)
NIGHTLY_RUN_HOURS = 4.5


def _newest_run_row(name: str, row: dict, run: dict | None, now: datetime) -> tuple[str, dict]:
    """T-3809 (System page 17 Nov 2026: the restore check and the archive copy read "failed" from 16 Nov while that
    night's run was still on its way to them): a nightly step's newest row older than the newest nightly run did not
    happen in that run, so the step is shown for the NEWEST run: still running (inside the task's time) or not reached
    (the run ended before it), with its earlier result named, never the old result as today's."""
    run_at = _parse_time(str((run or {}).get("at") or ""))
    row_at = _parse_time(str(row.get("at") or ""))
    if run_at is None or row_at is None or row_at >= run_at:
        return _step_state(row), row
    before = f"its previous result ({_ist_clock(row.get('at'))}) was {_step_state(row)}"
    if (now - run_at).total_seconds() < NIGHTLY_RUN_HOURS * 3600:
        return "running", {"at": run.get("at"), "detail": f"{name}: the nightly run that started "
                           f"{_ist_clock(run.get('at'))} IST has not reached it yet; {before}"}
    return "failed", {"at": run.get("at"), "detail": f"{name} did not run in the nightly run that started "
                      f"{_ist_clock(run.get('at'))} IST (the run ended before it); {before}"}


# Review 17 Nov (S2): how long a nightly step may go without a good result before its waiting is act now: the copies
# 48 h (owner: E: holds a backup at all times); the restore drill runs every EXTERNAL_DRILL_EVERY_DAYS (7) in a night
# with time, so 10 days
WAIT_LIMIT_HOURS = {"restore check of the copies on the drive": 240.0}
WAIT_LIMIT_DEFAULT_HOURS = 48.0


def _escalated(name: str, state: str, row: dict, history: list[dict], now: datetime) -> tuple[str, dict]:
    """A step that waited (the hold, the task's end, no time to finish) is failed once it waited two nights in a row or
    its last good result is older than its limit; else unchanged."""
    # an explicit wait (the hold, the task's end, no time) of any step; a drive not connected only for the drill (the
    # copies have their own act-now row when the watchdog finds the drive missing)
    if state != "waiting" or (row.get("state") != "waiting" and name not in WAIT_LIMIT_HOURS):
        return state, row
    limit = WAIT_LIMIT_HOURS.get(name, WAIT_LIMIT_DEFAULT_HOURS)
    # review 17 Nov (2nd): the drill waits by design on most weekday nights: only its age counts (as in the script)
    twice = name not in WAIT_LIMIT_HOURS and len(history) >= 2 and history[-2].get("state") == "waiting"
    good = next((r for r in reversed(history) if _step_state(r) == "ok"), None)
    good_at = _parse_time(str((good or {}).get("at") or ""))
    # 19 Nov 2026 (System page "External drive copy: Failed" at 06:52 while every copy on E: was good): a step that has
    # NEVER had a good result counts its age from its first try, not from nothing; the restore check had waited by design
    # (no night with time, the drive away) since 14 Nov and read "failed" on its first night of waiting
    first = next((_parse_time(str(r.get("at") or "")) for r in history), None)
    counted = good_at or first
    old = counted is None or (now - counted).total_seconds() > limit * 3600
    if not (twice or old):
        return state, row
    since = (f"its last good result is from {_ist_clock(good.get('at'))} IST" if good else
             f"it has no good result recorded since its first try on {_ist_clock(history[0].get('at'))} IST")
    why = "waited two nights in a row" if twice else "has not succeeded"
    return "failed", {**row, "detail": f"{name} {why}; {since} (limit {limit:g} h). Last: {row.get('detail') or ''}"}


def external_row(copies_rows: list[dict], nightly_rows: list[dict], now: datetime | None = None) -> dict:
    """The external drive's state from the newest row of each step that writes to it: failed when any step's newest row
    failed (named in plain words with the command to run it again), running while the newest nightly run has not
    reached a step, waiting when the drive was not attached, else ok."""
    now = now or datetime.now(timezone.utc)
    run = next((r for r in reversed(nightly_rows) if "ok" in r and r.get("event") is None), None)
    steps = []
    for where, pick, name in EXTERNAL_STEPS:
        history = [r for r in (copies_rows if where == "copies" else nightly_rows) if pick(r)]
        row = history[-1] if history else None
        if row:
            state, row = (_newest_run_row(name, row, run, now) if where == "nightly" else (_step_state(row), row))
            state, row = _escalated(name, state, row, history, now)
            steps.append((name, state, row))
    if not steps:
        return {"state": "none", "at": None, "detail": "no external-drive copy recorded"}
    failed = [s for s in steps if s[1] == "failed"]
    waiting = [s for s in steps if s[1] == "waiting"]
    at = max(str(r.get("at") or "") for _n, _s, r in steps) or None
    if failed:
        parts = []
        for name, _state, row in failed:
            why = _words(row.get("detail"), 160) or f"exit code {row.get('exit')}"
            rerun = f"; run it again: {row['rerun']}" if row.get("rerun") else ""
            parts.append(f"{name} failed: {why}{rerun}")
        return {"state": "failed", "at": at, "detail": _words("; ".join(parts), 480), "steps": _steps(steps)}
    running = [s for s in steps if s[1] == "running"]
    if running:
        return {"state": "running", "at": at, "detail": _words(running[0][2].get("detail"), 480), "steps": _steps(steps)}
    if waiting:
        return {"state": "waiting", "at": at, "detail": _words(waiting[-1][2].get("detail")), "steps": _steps(steps)}
    newest = max(steps, key=lambda s: str(s[2].get("at") or ""))
    return {"state": "ok", "at": at, "detail": _words(newest[2].get("detail")), "steps": _steps(steps)}


def _steps(steps) -> list[dict]:
    return [{"name": n, "state": s, "at": r.get("at")} for n, s, r in steps]


def _tail_text(path: Path, limit: int = 4096) -> str | None:
    """The end of a small host log in text: UTF-16 when PowerShell's ``*>>`` wrote it (BOM or NUL bytes), else UTF-8."""
    try:
        with path.open("rb") as fh:
            head = fh.read(2)
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - limit))
            raw = fh.read()
    except OSError:
        return None
    if head in (b"\xff\xfe", b"\xfe\xff") or raw.count(b"\x00") > len(raw) // 4:
        if (size - len(raw)) % 2:
            raw = raw[1:]
        return raw.decode("utf-16-le", errors="replace").lstrip("﻿")
    return raw.decode("utf-8", errors="replace")


# the disk files the daily clean-up record measures: (cleanup.jsonl key, plain name)
DISK_FILES = (("docker", "Docker disk file"), ("wsl", "WSL Ubuntu disk file"))


def disk_files(cleanup_log: Path, compact_last: Path, compact_log: Path, compact_spec: dict | None) -> dict:
    """T-3086: Docker's disk file (docker_data.vhdx) against the data it holds, and the weekly compact that gives the
    gap back to the drive. Read on the HOST from what the existing jobs already write, nothing measured here:

    * the newest local-data/cleanup/cleanup.jsonl record with ``docker.vhdx_gb`` (Daily-Cleanup.ps1 via
      DockerFootprint.ps1: the file size, ``held_gb`` = images + containers + volumes + build cache, and the slack);
    * local-data/compact-disks-last.txt (Compact-Disks.ps1 writes it only after a compact that succeeded);
    * the last line of local-data/compact-disks.log (the scheduled task's output: a refusal says why) and its time;
    * data-volumes.json ``compact`` (the weekly day, time and repeat).
    A part that is not there stays None (never a guessed size).
    T-3340: the same record's ``wsl`` key (DockerFootprint.ps1 Get-MmWslDiskFootprint) gives the second file, the WSL
    Ubuntu distro's ext4.vhdx against the data df counts inside it; read the same way, newest record that has it."""
    records = _jsonl(cleanup_log, limit=60)
    files = []
    for key, name in DISK_FILES:
        record = next((r for r in reversed(records)
                       if isinstance(r.get(key), dict) and r[key].get("vhdx_gb") is not None), None)
        part = (record or {}).get(key) or {}
        files.append({"id": key, "name": name, "state": "ok" if record else "none",
                      "measured_at": (record or {}).get("at"), "file_gb": part.get("vhdx_gb"),
                      "data_gb": part.get("held_gb"), "slack_gb": part.get("vhdx_slack_gb"),
                      "build_cache_gb": part.get("build_cache_gb"), "images_gb": part.get("images_gb"),
                      "volumes_gb": part.get("volumes_gb")})
    last_ok = None
    try:
        text = compact_last.read_text(encoding="utf-8-sig").strip()
        parsed = _parse_time(text)
        last_ok = parsed.astimezone(timezone.utc).isoformat() if parsed else None
    except OSError:
        pass
    attempt_at, attempt = None, None
    tail = _tail_text(compact_log)
    if tail is not None:
        lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
        attempt = _words(lines[-1]) if lines else None
        try:
            attempt_at = datetime.fromtimestamp(compact_log.stat().st_mtime, timezone.utc).isoformat()
        except OSError:
            attempt_at = None
    spec = compact_spec or {}
    return {"files": files,
            "compact": {"last_ok_at": last_ok, "last_attempt_at": attempt_at, "last_attempt": attempt,
                        "every_days": spec.get("every_days"), "day": spec.get("day"), "time_ist": spec.get("time_ist"),
                        "retry_minutes": spec.get("retry_minutes")}}


def _parse_time(text: str) -> datetime | None:
    """An ISO time, also PowerShell's round-trip 'o' format (seven fraction digits, which older Pythons refuse)."""
    text = re.sub(r"(\.\d{6})\d+", r"\1", text.replace("Z", "+00:00"))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def merge_history(history: list[dict], survey_body: dict | None, keep: int = HISTORY_KEEP) -> list[dict]:
    """One size sample per IST day: the day's newest survey replaces that day's earlier sample."""
    rows = [h for h in history or [] if isinstance(h, dict) and h.get("day")]
    if survey_body and survey_body.get("day"):
        sample = {"day": survey_body["day"], "at": survey_body.get("measured_at"),
                  "stores": {s["id"]: s["bytes"] for s in survey_body.get("stores", [])
                             if s.get("state") == "ok" and isinstance(s.get("bytes"), int)}}
        rows = [h for h in rows if h["day"] != sample["day"]] + [sample]
    return sorted(rows, key=lambda h: h["day"])[-keep:]


def host_body(previous: dict | None, survey_body: dict | None, survey_error: str | None, backup_rows: dict,
              host_disk: dict | None, policy: dict, now: datetime, disk_file_rows: dict | None = None) -> dict:
    """storage.json: the newest survey (kept from ``previous`` when this run took none), its error if the last attempt
    failed, the backups, the host (backup) disk, the copy policy, Docker's disk file and its compact (T-3086) and the
    daily size history."""
    prev = previous or {}
    body_survey = survey_body or prev.get("survey")
    return {"schema": "mm.storage_host.v1", "written_at": now.astimezone(timezone.utc).isoformat(),
            "survey": body_survey,
            # a run that took no survey keeps the last attempt's error; a good survey clears it
            "survey_error": None if survey_body else (survey_error if survey_error is not None else prev.get("survey_error")),
            "survey_attempt_at": now.astimezone(timezone.utc).isoformat() if (survey_body or survey_error) else prev.get("survey_attempt_at"),
            "backups": backup_rows, "backup_disk": host_disk, "policy": policy, "disk_files": disk_file_rows,
            "history": merge_history(prev.get("history") or [], survey_body)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--catalogue", required=True, type=Path)
    ap.add_argument("--config-dir", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        catalogue = json.loads(args.catalogue.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"schema": SCHEMA, "error": f"catalogue unreadable: {type(exc).__name__}"}))
        return 2
    print(json.dumps(survey(args.root, catalogue, args.config_dir or args.catalogue.parent)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
