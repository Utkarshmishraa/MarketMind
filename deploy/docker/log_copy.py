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

T-3537 (review 14 Nov 2026):
* Line identity, never a duplicate and never a skip: the cursor is the last copied time AND the identities (a hash of
  Docker's own line text) of every line at that time (``same``). The next copy takes the lines at that time it has not
  copied yet (several lines can share one timestamp; a strict ``ns > cursor`` skipped the later ones) and every later
  line. A crash between the hour-part write and the cursor save no longer duplicates: each container's new parts go to a
  journal (<state>/log-copy.journal.json: the target cursor, each part's size before and its bytes) BEFORE they are
  written; the cursor is saved right after them and the journal removed. A journal left by a crash is finished first on
  the next copy (a part already holding its bytes is not written again).
* A byte budget (deploy/ops.conf LOG_COPY_MAX_MB): when the copy is larger, the oldest hour parts of earlier days are
  cut to their error lines (ERROR_LINE), oldest first, until it fits; today and every error line stay (``over_budget``
  says when even that does not fit).
* Personal data: after the shared redaction, ``redact_pii`` replaces e-mail addresses, Indian mobile numbers and the
  values of user / client / account id fields at this copy boundary.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LOGS_DIRNAME = "logs"              # <data root>/logs (local-data/docker/logs on the host)
STATE_FILE = "log-copy.json"       # the cursors, in the watchdog state folder
LOCK_FILE = "log-copy.lock"        # one copy at a time (the watchdog run and a deploy's copy)
LOCK_STALE_S = 600                 # a lock older than this was left by a copy that died
KEEP_DAYS_DEFAULT = 14             # deploy/ops.conf LOG_COPY_KEEP_DAYS when missing or unreadable
MAX_MB_DEFAULT = 4096              # deploy/ops.conf LOG_COPY_MAX_MB when missing or unreadable (T-3537)
JOURNAL_FILE = "log-copy.journal.json"   # T-3537: one container's parts before they are written (crash recovery)
# kept when the budget cuts an hour. T-3807: the services' console says WARN / ALERT (an ERROR prints as one of them)
ERROR_LINE = re.compile(r"(?i:\b(?:error|critical|fatal|exception|traceback)\b)|(?:^|\s)(?:WARN|ALERT) ")
# T-3537: personal data at the copy boundary (after the shared credential redaction)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w.+-])(?:\+?91[\s-]?)?[6-9]\d{9}(?![\w.])")
_IDS = re.compile(r"(?i)\b(user_?id|client_?id|account_?id|user_?name|ucc|pan)(\s*[=:]\s*|\"\s*:\s*\")[\"']?"
                  r"[^\s\"',&}]+")
DOCKER_TIMEOUT_S = 120             # one container's `docker logs` (a first copy reads up to its 30 MB)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$")
NS = 1_000_000_000


def keep_days(conf: dict) -> int:
    try:
        return max(1, int(str(conf.get("LOG_COPY_KEEP_DAYS", KEEP_DAYS_DEFAULT)).strip()))
    except ValueError:
        return KEEP_DAYS_DEFAULT


def max_bytes(conf: dict) -> int:
    """T-3537: the copy's byte budget (deploy/ops.conf LOG_COPY_MAX_MB, MB)."""
    try:
        return max(1, int(str(conf.get("LOG_COPY_MAX_MB", MAX_MB_DEFAULT)).strip())) * 1_048_576
    except ValueError:
        return MAX_MB_DEFAULT * 1_048_576


def redact_pii(text: str) -> str:
    """T-3537: e-mail addresses, Indian mobile numbers and user / client / account id values out of one line."""
    text = _EMAIL.sub("[EMAIL]", text)
    text = _IDS.sub(lambda m: m.group(1) + m.group(2) + "[REDACTED]", text)
    return _PHONE.sub("[PHONE]", text)


def line_id(text: str) -> str:
    """T-3537: one line's identity at its timestamp (a hash of Docker's own text, before any redaction)."""
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]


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


def _replace_bytes(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(body)
    os.replace(tmp, path)


def journal_parts(logs_root: Path, service: str, parts: dict[tuple[str, str], list[str]]) -> list[dict]:
    """T-3537: each hour part to add: {rel, prior (its size now), data}."""
    out = []
    for (day, hour), lines in sorted(parts.items()):
        rel = f"{day}/{service}/{hour}.log"
        path = logs_root / rel
        out.append({"rel": rel, "prior": path.stat().st_size if path.exists() else 0, "data": "".join(lines)})
    return out


def apply_parts(logs_root: Path, parts: list[dict]) -> int:
    """Add each journalled part to its hour file (whole-file rewrite, see the module doc). Idempotent (T-3537): a part
    whose bytes already stand at its recorded size is not written again. Returns the bytes added."""
    added = 0
    for part in parts:
        path = logs_root / part["rel"]
        new = str(part["data"]).encode("utf-8", "replace")
        prior = int(part.get("prior") or 0)
        old = path.read_bytes() if path.exists() else b""
        if new and old[prior:prior + len(new)] == new:
            continue                                   # written before a crash: never twice
        _replace_bytes(path, old[:prior] + new + old[prior:] if len(old) >= prior else old + new)
        added += len(new)
    return added


def write_parts(logs_root: Path, service: str, parts: dict[tuple[str, str], list[str]]) -> int:
    """Add the lines to each hour part (whole-file rewrite, see the module doc). Returns the bytes added."""
    return apply_parts(logs_root, journal_parts(logs_root, service, parts))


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


def budget_prune(logs_root: Path, today: date, budget: int) -> dict:
    """T-3537: while the copy is larger than ``budget`` bytes, cut the oldest hour parts of days before ``today`` to
    their error lines (ERROR_LINE), oldest hour first; a part with none is deleted. Today and every error line stay.
    {trimmed: [rel], freed: bytes, over_budget: still larger}."""
    total, _days = folder_size(logs_root)
    out = {"trimmed": [], "freed": 0, "over_budget": False}
    if total <= budget:
        return out
    hours = []
    for child in logs_root.iterdir():
        if not child.is_dir() or not _DAY.match(child.name) or child.name >= today.isoformat():
            continue
        hours += [(child.name, p.stem, p) for p in child.glob("*/*.log")]
    for _day, _hour, path in sorted(hours, key=lambda h: (h[0], h[1], str(h[2]))):
        if total <= budget:
            break
        try:
            body = path.read_bytes()
        except OSError:
            continue
        kept = b"".join(line for line in body.splitlines(keepends=True)
                        if ERROR_LINE.search(line.decode("utf-8", "replace")))
        if len(kept) == len(body):
            continue                                   # errors only already
        if kept:
            _replace_bytes(path, kept)
        else:
            path.unlink()
        total -= len(body) - len(kept)
        out["freed"] += len(body) - len(kept)
        out["trimmed"].append(path.relative_to(logs_root).as_posix())
    out["over_budget"] = total > budget
    return out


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


def _write_journal(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, path)


def _finish_journal(state_dir: Path, logs_root: Path, cursors: dict) -> dict | None:
    """T-3537: a journal left by a copy that died between its write and its cursor save: add whatever of its parts is
    not on disk yet (never twice), then take its cursor. Returns {id, lines_bytes} or None."""
    path = state_dir / JOURNAL_FILE
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None
    except ValueError:                                # a journal cut short: its parts were never written
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("cursor"), dict) or not body.get("id"):
        path.unlink(missing_ok=True)
        return None
    added = apply_parts(logs_root, [p for p in body.get("parts") or [] if isinstance(p, dict) and p.get("rel")])
    cursors[str(body["id"])] = body["cursor"]
    return {"id": body["id"], "bytes_added": added}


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


def new_rows(rows: list[tuple[int, str]], cursor: dict) -> tuple[list[tuple[int, str]], dict | None]:
    """T-3537: the lines of ``rows`` (time order, Docker's raw text) not copied yet under ``cursor`` ({ns, same}), and
    the cursor after them (None: nothing read). Lines at the cursor's own time are told apart by their identity
    (``line_id``, counted, so two equal lines at one time are two lines); a cursor written before T-3537 has no
    ``same``: every line at its time was copied then."""
    last = cursor.get("ns") if isinstance(cursor.get("ns"), int) else None
    same = cursor.get("same") if isinstance(cursor.get("same"), list) else None
    seen = Counter(same or [])
    fresh = []
    for ns, raw in rows:
        if last is not None and ns < last:
            continue
        if last is not None and ns == last:
            if same is None:
                continue
            ident = line_id(raw)
            if seen[ident] > 0:
                seen[ident] -= 1
                continue
        fresh.append((ns, raw))
    if not rows:
        return fresh, None
    top = max(rows[-1][0], last) if last is not None else rows[-1][0]
    # every line Docker gave at the newest time is copied now (before or in this copy): Docker's --since keeps the
    # lines AT that time, so the next copy sees them again and skips exactly these
    return fresh, {"ns": top, "same": [line_id(raw) for ns, raw in rows if ns == top]}


def copy_step(inspect: list[dict] | None, state_dir: Path, logs_root: Path, now: float, *, docker, redactor, tz,
              keep: int = KEEP_DAYS_DEFAULT, dry_run: bool = False, budget: int | None = None) -> dict:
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
        recovered = _finish_journal(state_dir, logs_root, cursors)   # T-3537: a copy that died mid-write
        if recovered is not None:
            note["recovered"] = recovered
            _write_state(state_path, {**state, "cursors": cursors})
            (state_dir / JOURNAL_FILE).unlink(missing_ok=True)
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
            fresh, moved = new_rows(rows, cursor)
            if moved is None:
                if cursor:
                    kept[c["id"]] = cursor
                continue
            moved = {"service": c["service"], "name": c["name"], **moved}
            if fresh:
                lines = [(ns, redact_pii(redactor(text))) for ns, text in fresh]
                parts = journal_parts(logs_root, c["service"], part_rows(lines, tz))
                journal = state_dir / JOURNAL_FILE           # T-3537: written before the parts, removed after the cursor
                _write_journal(journal, {"id": c["id"], "cursor": moved, "parts": parts})
                added = apply_parts(logs_root, parts)
                kept[c["id"]] = moved
                _write_state(state_path, {**state, "cursors": {**cursors, **kept}})
                journal.unlink(missing_ok=True)
                note["lines"] += len(fresh)
                note["bytes_added"] += added
                note["services"][c["service"]] = note["services"].get(c["service"], 0) + len(fresh)
            kept[c["id"]] = moved
        today = datetime.fromtimestamp(now, tz).date()
        pruned_day = state.get("pruned_day")
        if pruned_day != today.isoformat():
            note["removed_days"] = prune(logs_root, today, keep)
            pruned_day = today.isoformat()
        if budget is not None:                                # T-3537: the byte ceiling, oldest hours first
            note["budget"] = {"max_bytes": budget, **budget_prune(logs_root, today, budget)}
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
            "skipped": note.get("skipped"), "errors": note.get("errors") or [],
            "max_bytes": (note.get("budget") or {}).get("max_bytes"),
            "over_budget": bool((note.get("budget") or {}).get("over_budget")),
            "trimmed_last_copy": len((note.get("budget") or {}).get("trimmed") or [])}
