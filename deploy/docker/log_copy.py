"""T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): the whole-day
copy of every container's docker log. Standard library only; loaded by file by deploy/docker/watchdog.py (like
rest_cycle.py), never imported by a container.

Docker keeps a container's log only while the container exists (every deploy, hotfix and the night rest's
`compose down` removes it) and at most 3 x 10 MB (compose.yaml logging). Each watchdog run (every
WIN_WATCHDOG_INTERVAL_MINUTES) and Run-Docker.ps1 right before it recreates or removes containers
(`watchdog.py --copy-logs`) copy each container's NEW lines, both compose projects (the collector's too):

  docker logs --timestamps [--since <the last copied line's time>] <container>

into <data root>/logs/<IST date>/<service>/<IST hour>.log, one line ``HH:MM:SS.mmm <text>`` each, redacted by the ONE
redaction (core/shared/observability/redact.py, loaded by the watchdog; without it nothing is copied and the cursor
stays, so the lines are copied once it loads). The cursor is per container id, in <state>/log-copy.json: a new
container (a recreate) starts from its first line, a removed one's cursor is dropped, a line at or before the cursor
is never written twice. An hour part is rewritten whole (temp file + os.replace), never appended in place: ideas reads
these files through Docker Desktop's Windows bind mount, which served a cached copy of a file appended in place (T-2926).
A date folder older than LOG_COPY_KEEP_DAYS (deploy/ops.conf) is deleted once per IST day; the copy time and the
folder's size go to storage.json (watchdog storage_step). ideas reads the folder read-only for the Logs page's
"Whole day" view (core/ideas/operations_logs.py day_read).
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LOGS_DIRNAME = "logs"              # <data root>/logs (local-data/docker/logs on the host)
STATE_FILE = "log-copy.json"       # the cursors, in the watchdog state folder
LOCK_FILE = "log-copy.lock"        # one copy at a time (the watchdog run and a deploy's copy)
LOCK_STALE_S = 600                 # a lock older than this was left by a copy that died
KEEP_DAYS_DEFAULT = 14             # deploy/ops.conf LOG_COPY_KEEP_DAYS when missing or unreadable
DOCKER_TIMEOUT_S = 120             # one container's `docker logs` (a first copy reads up to its 30 MB)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$")
NS = 1_000_000_000


def keep_days(conf: dict) -> int:
    try:
        return max(1, int(str(conf.get("LOG_COPY_KEEP_DAYS", KEEP_DAYS_DEFAULT)).strip()))
    except ValueError:
        return KEEP_DAYS_DEFAULT


def stamp_ns(stamp: str) -> int | None:
    """Docker's RFC3339Nano time ('2026-11-13T17:27:07.123456789Z', trailing zeros trimmed) as epoch nanoseconds."""
    match = _STAMP.match(stamp)
    if not match:
        return None
    head, frac, zone = match.groups()
    zone = "+00:00" if zone == "Z" else zone
    try:
        seconds = int(datetime.fromisoformat(head + zone).timestamp())
    except ValueError:
        return None
    return seconds * NS + int((frac or "0").ljust(9, "0"))


def parse_lines(text: str) -> list[tuple[int, str]]:
    """`docker logs --timestamps` output -> [(ns, text)]; a line without a readable time is kept with the time before it
    (a multi-line message's continuation never carries one of its own in Docker's output, but be safe)."""
    out: list[tuple[int, str]] = []
    for raw in (text or "").splitlines():
        stamp, _, rest = raw.partition(" ")
        ns = stamp_ns(stamp)
        if ns is None:
            if out:
                out.append((out[-1][0], raw.rstrip("\r")))
            continue
        out.append((ns, rest.rstrip("\r")))
    return out


def since_arg(ns: int) -> str:
    """The cursor as Docker's --since value (Unix seconds with nanoseconds: Docker keeps lines AT that time too)."""
    return f"{ns // NS}.{ns % NS:09d}"


def targets(inspect: list[dict] | None) -> list[dict]:
    """The compose-made service containers of both projects that have a log ({id, name, service}); one-off runs and
    never-started (created) containers are skipped."""
    out = []
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        service = labels.get("com.docker.compose.service", "")
        state = (c.get("State") or {}).get("Status")
        if not service or str(labels.get("com.docker.compose.oneoff", "")).lower() == "true" or state in (None, "created"):
            continue
        if "com.docker.compose.container-number" not in labels:   # watchdog.compose_made: not a plain `docker run`
            continue
        out.append({"id": str(c.get("Id", "")), "name": str(c.get("Name", "")).lstrip("/"), "service": service})
    return out


def part_rows(rows: list[tuple[int, str]], tz) -> dict[tuple[str, str], list[str]]:
    """(IST date, IST hour) -> the lines ``HH:MM:SS.mmm text`` of that hour, in time order."""
    parts: dict[tuple[str, str], list[str]] = {}
    for ns, text in rows:
        at = datetime.fromtimestamp(ns / NS, tz)
        key = (at.date().isoformat(), f"{at.hour:02d}")
        parts.setdefault(key, []).append(f"{at.strftime('%H:%M:%S')}.{(ns // 1_000_000) % 1000:03d} {text}\n")
    return parts


def write_parts(logs_root: Path, service: str, parts: dict[tuple[str, str], list[str]]) -> int:
    """Add the lines to each hour part (whole-file rewrite, see the module doc). Returns the bytes added."""
    added = 0
    for (day, hour), lines in sorted(parts.items()):
        folder = logs_root / day / service
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{hour}.log"
        new = "".join(lines).encode("utf-8", "replace")
        old = path.read_bytes() if path.exists() else b""
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(old + new)
        os.replace(tmp, path)
        added += len(new)
    return added


def prune(logs_root: Path, today: date, keep: int) -> list[str]:
    """Delete the date folders older than ``keep`` days (today counts as one). Only folders named YYYY-MM-DD."""
    removed = []
    if not logs_root.is_dir():
        return removed
    oldest = today - timedelta(days=keep - 1)
    for child in logs_root.iterdir():
        if not child.is_dir() or not _DAY.match(child.name):
            continue
        try:
            day = date.fromisoformat(child.name)
        except ValueError:
            continue
        if day < oldest:
            shutil.rmtree(child, ignore_errors=True)
            removed.append(child.name)
    return sorted(removed)


def folder_size(logs_root: Path) -> tuple[int, int]:
    """(bytes, date folders) of the copy."""
    total, days = 0, 0
    if not logs_root.is_dir():
        return 0, 0
    for child in logs_root.iterdir():
        if child.is_dir() and _DAY.match(child.name):
            days += 1
            for path in child.rglob("*.log"):
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
    return total, days


def _read_state(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return body if isinstance(body, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _take_lock(path: Path, now: float) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.exists() and now - path.stat().st_mtime > LOCK_STALE_S:
            path.unlink()
    except OSError:
        pass
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"pid": os.getpid(), "at": now}))
    return True


def copy_step(inspect: list[dict] | None, state_dir: Path, logs_root: Path, now: float, *, docker, redactor, tz,
              keep: int = KEEP_DAYS_DEFAULT, dry_run: bool = False) -> dict:
    """One copy of every container's new lines (module doc). ``docker(*args, timeout=)`` -> CompletedProcess (text);
    ``redactor(text) -> text`` or None (then nothing is copied). Returns the note for the watchdog report and
    storage.json: copied_at, lines, bytes added, per service, errors, removed day folders, folder bytes and days."""
    note: dict = {"copied_at": datetime.fromtimestamp(now, timezone.utc).isoformat(), "lines": 0, "bytes_added": 0,
                  "services": {}, "errors": [], "removed_days": [], "keep_days": keep}
    if inspect is None:
        note["skipped"] = "Docker is not answering"
        return note
    if redactor is None:
        note["skipped"] = "the shared redaction could not be loaded: nothing copied (the cursors stay)"
        return note
    if dry_run:
        note["skipped"] = "dry run"
        return note
    lock = state_dir / LOCK_FILE
    if not _take_lock(lock, now):
        note["skipped"] = "another copy is running"
        return note
    try:
        state_path = state_dir / STATE_FILE
        state = _read_state(state_path)
        cursors = state.get("cursors") if isinstance(state.get("cursors"), dict) else {}
        kept: dict = {}
        for c in targets(inspect):
            cursor = cursors.get(c["id"]) or {}
            last = cursor.get("ns") if isinstance(cursor.get("ns"), int) else None
            args = ["logs", "--timestamps"] + (["--since", since_arg(last)] if last is not None else []) + [c["id"]]
            try:
                done = docker(*args, timeout=DOCKER_TIMEOUT_S)
            except Exception as exc:   # noqa: BLE001 - one container's failure never stops the others
                note["errors"].append(f"{c['service']}: {type(exc).__name__}")
                if cursor:
                    kept[c["id"]] = cursor
                continue
            if done.returncode != 0 and not (done.stdout or done.stderr):
                note["errors"].append(f"{c['service']}: docker logs exit {done.returncode}")
                if cursor:
                    kept[c["id"]] = cursor
                continue
            rows = sorted(parse_lines(done.stdout) + parse_lines(done.stderr), key=lambda r: r[0])   # stable: same-time order kept
            rows = [(ns, redactor(text)) for ns, text in rows if last is None or ns > last]
            if rows:
                added = write_parts(logs_root, c["service"], part_rows(rows, tz))
                note["lines"] += len(rows)
                note["bytes_added"] += added
                note["services"][c["service"]] = note["services"].get(c["service"], 0) + len(rows)
                last = rows[-1][0]
            if last is not None:
                kept[c["id"]] = {"service": c["service"], "name": c["name"], "ns": last}
        today = datetime.fromtimestamp(now, tz).date()
        pruned_day = state.get("pruned_day")
        if pruned_day != today.isoformat():
            note["removed_days"] = prune(logs_root, today, keep)
            pruned_day = today.isoformat()
        _write_state(state_path, {"cursors": kept, "pruned_day": pruned_day, "copied_at": note["copied_at"]})
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
    note["folder_bytes"], note["days"] = folder_size(logs_root)
    return note


def storage_body(note: dict) -> dict:
    """The day-log block of storage.json: the copy time, the folder's size and days, the kept days."""
    return {"copied_at": note.get("copied_at"), "bytes": note.get("folder_bytes"), "days": note.get("days"),
            "keep_days": note.get("keep_days"), "bytes_added_last_copy": note.get("bytes_added"),
            "skipped": note.get("skipped"), "errors": note.get("errors") or []}
