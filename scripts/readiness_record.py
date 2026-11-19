#!/usr/bin/env python3
"""T-3754 (production gate record, slice): the readiness checklist's status from live reads, one dated table a day.

The roadmap (local-data/reviews/2026-11-17-roadmap.md, committee section 8) names six gates for "production ready":
Data, Alerts, Operations, Security, Recovery, Evidence labelling. Each is PASS only with dated evidence. This script reads
what is ALREADY recorded and states each criterion as one of

  PASS      the recorded value meets the criterion (evidence: the value and where it was read);
  FAIL      the recorded value does not (evidence says what was seen);
  UNKNOWN   the source is missing, unreadable or says "not measured": never a guess, never a PASS;
  NOT READ  the criterion has no automatic read yet (listed so the gate cannot read PASS without it).

A gate is FAIL when any criterion FAILs, PASS only when every criterion of the gate PASSes (so a gate with a NOT READ
line cannot be PASS), otherwise PARTIAL (nothing failed, something is still unread or unknown). Reads: the live app's
GET /api/ideas/operations/reliability (read-only), and the host's own records (the watchdog's status.json, the deploy
log, the volume-copy and drill records, the image-scan record, the market calendar). No Kite call, no write to the live
app. Output: local-data/reviews/readiness-<day>.md (the dated table) and one row a day in
local-data/reviews/readiness-history.jsonl; ``streak`` there is the count of days in a row with no FAIL (the roadmap's "two
clean weeks" needs 10 session days; the silent-failure and alert-timing parts stay NOT READ until they are recorded).

    python scripts/readiness_record.py [--day YYYY-MM-DD] [--offline]       (--offline: no read of the live app)

First values (the limits below) are UNCALIBRATED: chosen from the roadmap's wording, to be reviewed by the owner.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))
LOCAL = Path("local-data")
WATCHDOG_STATUS = LOCAL / "docker" / "watchdog" / "status.json"
DEPLOY_LOG = LOCAL / "deploy-smoke" / "deploy-log.tsv"
VOLUME_COPIES = LOCAL / "volume-backup" / "copies.jsonl"
SNAPSHOT_LOG = LOCAL / "snapshots" / "nightly.jsonl"
IMAGE_SCANS = LOCAL / "image-scan" / "scans.jsonl"
CALENDAR = Path("core") / "config" / "market_calendar.json"
REVIEWS = LOCAL / "reviews"
STATES = ("PASS", "FAIL", "UNKNOWN", "NOT READ")

# UNCALIBRATED first values (roadmap wording; the owner reviews them)
WATCHDOG_STALE_INTERVALS = 3        # a watchdog record older than this many of its own intervals is not "running"
COPY_MAX_AGE_H = 36                 # the nightly external volume copy
DRILL_MAX_AGE_DAYS = 8              # "restore from E: proven, then weekly"
SCAN_MAX_AGE_DAYS = 8               # the image scan, weekly
IN_SESSION_DEPLOYS_PER_DAY = 1      # roadmap: "at most one in-session deploy a day"
DEPLOY_DAYS = 10                    # the two clean weeks' session days


@dataclass
class Row:
    gate: str
    name: str
    state: str
    evidence: str
    source: str = ""


@dataclass
class Sources:
    """Where the reads come from; tests point these at fixtures."""
    root: Path = REPO
    get: object = None            # callable(path) -> parsed JSON or None; None = no live read (offline)
    now: datetime = field(default_factory=lambda: datetime.now(IST))

    def file(self, rel: Path) -> Path:
        return self.root / rel


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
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


def _time(text) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", str(text).replace("Z", "+00:00")))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def _age_h(moment: datetime | None, now: datetime) -> float | None:
    return None if moment is None else (now - moment).total_seconds() / 3600


# ---------------------------------------------------------------------------------------------------- the criteria
def measure(reliability, measure_id: str) -> dict | None:
    for m in (reliability or {}).get("measures") or []:
        if isinstance(m, dict) and m.get("id") == measure_id:
            return m
    return None


def from_measure(gate: str, name: str, reliability, measure_id: str, words: str) -> Row:
    """A reliability measure: info = PASS, watch = FAIL (the page's own limit was crossed), anything unmeasured = UNKNOWN."""
    source = f"GET /api/ideas/operations/reliability: {measure_id}"
    m = measure(reliability, measure_id)
    if m is None:
        return Row(gate, name, "UNKNOWN", "the live read is not available (or the measure is missing)", source)
    if m.get("status") != "measured":
        return Row(gate, name, "UNKNOWN", f"{measure_id} says {m.get('status')}: {str(m.get('why') or m.get('what_would_record') or '')[:140]}", source)
    if m.get("level") == "watch":
        return Row(gate, name, "FAIL", f"{words}: the page's own limit is crossed ({str(m.get('why') or 'level watch')[:140]})", source)
    return Row(gate, name, "PASS", f"{words}: measured today, within its limit (level {m.get('level')})", source)


def calendar_row(src: Sources) -> Row:
    body = _json(src.file(CALENDAR))
    source = str(CALENDAR).replace("\\", "/")
    if not isinstance(body, dict):
        return Row("Data", "2027 exchange calendar verified", "UNKNOWN", "the calendar file is unreadable", source)
    years = [y for y in body.get("years") or [] if isinstance(y, dict)]
    if body.get("year"):
        years.append(body)
    for y in years:
        if y.get("year") == 2027:
            ok = bool(y.get("sources")) and bool(y.get("holidays"))
            return Row("Data", "2027 exchange calendar verified", "PASS" if ok else "FAIL",
                       f"2027 has {len(y.get('holidays') or [])} holidays and {len(y.get('sources') or [])} source(s)", source)
    return Row("Data", "2027 exchange calendar verified", "FAIL", "the calendar has no 2027 section", source)


def watchdog_rows(src: Sources) -> list[Row]:
    status = _json(src.file(WATCHDOG_STATUS))
    source = str(WATCHDOG_STATUS).replace("\\", "/")
    if not isinstance(status, dict):
        return [Row("Operations", "host watchdog running", "UNKNOWN", "status.json is missing or unreadable", source),
                Row("Operations", "disk space above its warning line", "UNKNOWN", "status.json is missing", source),
                Row("Operations", "every required service healthy", "UNKNOWN", "status.json is missing", source)]
    checked = _time(status.get("checked_at"))
    interval = status.get("interval_seconds") if isinstance(status.get("interval_seconds"), (int, float)) else 60
    age = None if checked is None else (src.now - checked).total_seconds()
    if age is None:
        running = Row("Operations", "host watchdog running", "UNKNOWN", "status.json has no check time", source)
    elif age <= WATCHDOG_STALE_INTERVALS * interval:
        running = Row("Operations", "host watchdog running", "PASS", f"last check {int(age)} s ago (interval {int(interval)} s)", source)
    else:
        running = Row("Operations", "host watchdog running", "FAIL", f"last check {int(age // 60)} min ago (interval {int(interval)} s)", source)
    disk = status.get("disk") if isinstance(status.get("disk"), dict) else {}
    level = status.get("disk") if isinstance(status.get("disk"), str) else disk.get("level")
    disk_row = Row("Operations", "disk space above its warning line", "UNKNOWN" if level is None else "PASS" if level == "ok" else "FAIL",
                   f"disk level {level}" + (f", {disk['free_gb']} GB free" if "free_gb" in disk else ""), source)
    failing = status.get("required_failing")
    services = Row("Operations", "every required service healthy", "UNKNOWN" if failing is None else "PASS" if not failing else "FAIL",
                   "none failing" if failing == [] else f"failing: {', '.join(map(str, failing))[:140]}" if failing else "not recorded", source)
    return [running, disk_row, services]


def in_session_deploys(src: Sources) -> Row:
    """Days (IST) of the last DEPLOY_DAYS with more than IN_SESSION_DEPLOYS_PER_DAY in-session deploys in deploy-log.tsv."""
    path = src.file(DEPLOY_LOG)
    source = str(DEPLOY_LOG).replace("\\", "/")
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return Row("Operations", "at most one in-session deploy a day", "UNKNOWN", "the deploy log is unreadable", source)
    per_day: dict[str, int] = {}
    for line in lines:
        cols = line.split("\t")
        when = _time(cols[0]) if cols else None
        if when is None or len(cols) < 6 or "in-session" not in cols[5] or not cols[3].startswith(("DEPLOYED", "PARTIAL")):
            continue
        per_day[when.astimezone(IST).date().isoformat()] = per_day.get(when.astimezone(IST).date().isoformat(), 0) + 1
    since = (src.now - timedelta(days=DEPLOY_DAYS)).date().isoformat()
    over = {d: n for d, n in per_day.items() if d >= since and n > IN_SESSION_DEPLOYS_PER_DAY}
    if over:
        return Row("Operations", "at most one in-session deploy a day", "FAIL",
                   "more than one in-session deploy on " + ", ".join(f"{d} ({n})" for d, n in sorted(over.items())), source)
    return Row("Operations", "at most one in-session deploy a day", "PASS",
               f"{sum(n for d, n in per_day.items() if d >= since)} in-session deploy(s) in the last {DEPLOY_DAYS} days, never two on one day", source)


def recovery_rows(src: Sources) -> list[Row]:
    out = []
    copies = [r for r in _jsonl(src.file(VOLUME_COPIES)) if r.get("mode") == "external-copy"]
    source = str(VOLUME_COPIES).replace("\\", "/")
    if not copies:
        out.append(Row("Recovery", "nightly volume copy verified on the external drive", "UNKNOWN", "no external copy recorded", source))
    else:
        last = max(copies, key=lambda r: str(r.get("at")))
        age = _age_h(_time(last.get("at")), src.now)
        ok = bool(last.get("ok")) and age is not None and age <= COPY_MAX_AGE_H
        out.append(Row("Recovery", "nightly volume copy verified on the external drive", "PASS" if ok else "FAIL",
                       f"newest {last.get('day')}: ok {last.get('ok')}, {'unknown' if age is None else f'{age:.0f}'} h old (limit {COPY_MAX_AGE_H} h)", source))
    drills = [r for r in _jsonl(src.file(SNAPSHOT_LOG)) if r.get("event") == "external_drill"]
    source = str(SNAPSHOT_LOG).replace("\\", "/")
    passed = [r for r in drills if r.get("exit") == 0]
    if not drills:
        out.append(Row("Recovery", "restore from the external drive proven weekly", "UNKNOWN", "no restore drill recorded", source))
    elif passed:
        last = max(passed, key=lambda r: str(r.get("at")))
        age = _age_h(_time(last.get("at")), src.now)
        ok = age is not None and age <= DRILL_MAX_AGE_DAYS * 24
        out.append(Row("Recovery", "restore from the external drive proven weekly", "PASS" if ok else "FAIL",
                       f"newest passed drill {'unknown' if age is None else f'{age / 24:.1f}'} days ago (limit {DRILL_MAX_AGE_DAYS})", source))
    else:
        newest = max(drills, key=lambda r: str(r.get("at")))
        out.append(Row("Recovery", "restore from the external drive proven weekly", "FAIL",
                       f"no drill has passed; newest: {str(newest.get('detail'))[:140]}", source))
    return out


def scan_row(src: Sources) -> Row:
    scans = _jsonl(src.file(IMAGE_SCANS))
    source = str(IMAGE_SCANS).replace("\\", "/")
    if not scans:
        return Row("Security", "image and dependency scan working", "UNKNOWN", "no scan recorded", source)
    newest_at = max(str(s.get("at")) for s in scans)
    latest = [s for s in scans if str(s.get("at")) == newest_at]
    age = _age_h(_time(newest_at), src.now)
    bad = [s for s in latest if s.get("status") != "OK" or s.get("critical") not in (0, None)]
    if age is None or age > SCAN_MAX_AGE_DAYS * 24:
        return Row("Security", "image and dependency scan working", "FAIL",
                   f"the newest scan is {'of unknown age' if age is None else f'{age / 24:.1f} days old'} (limit {SCAN_MAX_AGE_DAYS})", source)
    if bad:
        return Row("Security", "image and dependency scan working", "FAIL",
                   "newest scan not OK: " + "; ".join(f"{s.get('image')}: {s.get('status')}" for s in bad)[:200], source)
    return Row("Security", "image and dependency scan working", "PASS", f"{len(latest)} image(s) scanned {newest_at[:10]}, status OK, no critical", source)


# the roadmap's criteria that have no automatic read yet: listed so a gate cannot read PASS without them
NOT_READ = {
    "Data": ["all 9 index ticks stored and watched", "a data-quality SLA per root"],
    "Alerts": ["time from the close to the sound within 10 s (20 s hard)", "failing lane and failed send raise alerts",
               "alerts reach the owner with no Chrome tab open"],
    "Operations": ["phone push and an external heartbeat", "dev work cannot fill the disk"],
    "Security": ["service token on private reads", "git history scanned once", "branch rules or a private repository"],
    "Recovery": [],
    "Evidence labelling": ["AI predictions hidden while they have no measured skill", "one meaning of SMALL EDGE"],
}
GATES = ("Data", "Alerts", "Operations", "Security", "Recovery", "Evidence labelling")


def build(src: Sources) -> list[Row]:
    reliability = src.get("/api/ideas/operations/reliability") if callable(src.get) else None
    rows = [calendar_row(src),
            from_measure("Data", "capture complete against the session minutes", reliability, "capture", "market-data capture"),
            from_measure("Data", "no decision on a stale quote", reliability, "freshness", "quote age at decision"),
            from_measure("Alerts", "alerts recorded and judged today", reliability, "alerts", "alert firings"),
            *watchdog_rows(src), in_session_deploys(src),
            scan_row(src), *recovery_rows(src)]
    for gate, names in NOT_READ.items():
        rows += [Row(gate, name, "NOT READ", "no automatic read yet", "") for name in names]
    return rows


def gate_states(rows: list[Row]) -> dict[str, str]:
    out = {}
    for gate in GATES:
        states = [r.state for r in rows if r.gate == gate]
        out[gate] = ("UNKNOWN" if not states else "FAIL" if "FAIL" in states else "PASS" if all(s == "PASS" for s in states)
                     else "PARTIAL")
    return out


def render(rows: list[Row], day: date, now: datetime) -> str:
    verdict = gate_states(rows)
    lines = [f"# Readiness record {day.isoformat()} (generated by scripts/readiness_record.py at {now:%H:%M} IST; do not edit)", "",
             "Production ready = every gate PASS with dated evidence, two clean weeks (roadmap, committee section 8). "
             "A gate with an unread or unknown criterion is PARTIAL, never PASS. First limits are UNCALIBRATED.", "",
             "| Gate | State |", "|---|---|", *[f"| {g} | {verdict[g]} |" for g in GATES], ""]
    for gate in GATES:
        lines += [f"## {gate}: {verdict[gate]}", "", "| Criterion | State | Evidence | Read from |", "|---|---|---|---|"]
        lines += [f"| {r.name} | {r.state} | {r.evidence.replace('|', '/')} | {r.source} |" for r in rows if r.gate == gate]
        lines.append("")
    return "\n".join(lines)


def streak(history: list[dict], day: str, verdict: dict[str, str]) -> int:
    """Days in a row (the newest first, this day included) whose gates show no FAIL."""
    by_day = {h["day"]: h for h in history if isinstance(h, dict) and h.get("day") and h["day"] != day}
    by_day[day] = {"day": day, "gates": verdict}
    count = 0
    for d in sorted(by_day, reverse=True):
        if "FAIL" in (by_day[d].get("gates") or {}).values() or not by_day[d].get("gates"):
            break
        count += 1
    return count


def record(src: Sources, day: date) -> tuple[Path, dict]:
    rows = build(src)
    out_dir = src.file(REVIEWS)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"readiness-{day.isoformat()}.md"
    path.write_text(render(rows, day, src.now), encoding="utf-8")
    history_path = out_dir / "readiness-history.jsonl"
    history = _jsonl(history_path)
    verdict = gate_states(rows)
    row = {"day": day.isoformat(), "at": src.now.isoformat(timespec="seconds"), "gates": verdict,
           "criteria": {r.name: r.state for r in rows}, "streak": streak(history, day.isoformat(), verdict)}
    kept = [h for h in history if h.get("day") != row["day"]] + [row]   # one row a day: a later run replaces it
    tmp = history_path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(h, ensure_ascii=False) + "\n" for h in kept), encoding="utf-8")
    tmp.replace(history_path)
    return path, row


def app_url(root: Path) -> str:
    """The live app's address from the one environments file (deploy/docker/environments.json, the prod port)."""
    env = json.loads((root / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))
    return f"http://127.0.0.1:{int(env['environments']['prod']['port'])}"


def live_get(base: str, timeout: float = 20.0):
    def get(path: str):
        try:
            with urllib.request.urlopen(base + path, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError):
            return None
    return get


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="readiness_record.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", help="the IST day to record (default: today)")
    ap.add_argument("--offline", action="store_true", help="read no live app (the live criteria say UNKNOWN)")
    ap.add_argument("--base", help="the live app's address (default: the production port of deploy/docker/environments.json)")
    ap.add_argument("--root", default=str(REPO))
    a = ap.parse_args(argv)
    now = datetime.now(IST)
    day = date.fromisoformat(a.day) if a.day else now.date()
    path, row = record(Sources(root=Path(a.root), get=None if a.offline else live_get(a.base or app_url(Path(a.root))), now=now), day)
    print(f"{path}: " + ", ".join(f"{g} {s}" for g, s in row["gates"].items()) + f"; days without a FAIL in a row: {row['streak']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
