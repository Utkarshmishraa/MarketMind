#!/usr/bin/env python3
"""After-market study report (T-230): aggregate one imported session study into REPORT.md + summary.json.

    marketmind session report <study-dir|study-name|latest> [--out DIR] [--no-live] [--no-scoreboard]

Reads ONLY the imported study copy made by `marketmind session import` (<study root>/<host>-<date>/ with db/,
files/, logs/, manifest.json). Databases are opened read-only (sqlite URI mode=ro&immutable=1), never the live ones.
Default output folder: <study>/report/. The last lines printed are STUDY=<name> and OUT=<dir> (for the one-click
Windows script).

Optional, clearly labelled "live at <time>": when the report runs on the machine that recorded the session (same
hostname) it adds read-only facts of this machine: `marketmind verify` summary + readiness warnings, `perms check`,
`health`, `data status`, systemd start time/restart count of the mia-* units and the backtest_fetch batch state.
The scoreboard runs on a temporary copy of the study's orchestrator database with this machine's replay data.

PRIVACY: aggregates only. Personal trades appear as counts; no quantities, prices, P&L, account ids or tokens.
Personal tradingsymbols are scrubbed from any free text (journal, incident summaries). MIA idea ids and MIA idea
symbols are MIA's own recommendations and may appear. `assert_private` refuses to write a report whose summary
holds a forbidden field name.

Test overrides (no root needed): SESSION_STUDY_ROOT, SESSION_MIA_DIR, SESSION_MIA_PYTHON, SESSION_MARKETMIND_BIN,
SESSION_OWNER, SESSION_LIVE=0|1, SESSION_NOW (ISO time used for the "live at" label).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
HERE = Path(__file__).resolve().parent
# Field names that must never appear anywhere in summary.json (personal rows are counts only).
FORBIDDEN_KEYS = {"quantity", "qty", "avg_price", "average_price", "price", "pnl", "pnl_pct", "ltp", "realised",
                  "broker_realised", "exit_price", "account", "account_id", "user_id", "client_id", "token",
                  "access_token", "api_key", "api_secret", "tradingsymbol"}
BATCH_ALERT_EVENTS = ("batch_job_failed", "market_events_source_unavailable", "market_events_ban_push_failed")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
REDACT = re.compile(r"(?i)\b(access_token|request_token|refresh_token|enctoken|api_secret|api_key|[A-Z_]*TOKEN|"
                    r"password|authorization)(\s*[=:]\s*|\"\s*:\s*\")(bearer\s+)?[^\s\"',&]+")
JOURNAL = re.compile(r"^(\S+)\s+\S+\s+([^\s:\[]+)(?:\[\d+\])?:\s?(.*)$")
ERRORISH = re.compile(r"\b(ERROR|CRITICAL|FATAL|Traceback|Exception|[A-Za-z]+Error)\b")
UNIT = r"((?:mia|aiad|marketmind)-[A-Za-z0-9_.@-]+?)\.(?:service|timer)"
# Per-unit systemd lines carry the unit name; "Started/Stopped <Description>" (systemd 249) only the description.
SYSTEMD = {
    "deactivated": re.compile(r"^" + UNIT + r": Deactivated successfully"),
    "failed": re.compile(r"^" + UNIT + r": Failed with result"),
    "exit_nonzero": re.compile(r"^" + UNIT + r": Main process exited, code=(?!exited, status=0/)"),
    "auto_restart": re.compile(r"^" + UNIT + r": Scheduled restart job"),
    "sigkill": re.compile(r"^" + UNIT + r": Killing process .* with signal SIGKILL"),
}
STARTED = re.compile(r"^Started (.+?)\.?$")


def die(msg: str, code: int = 1) -> None:
    print(f"session report: {msg}", file=sys.stderr)
    sys.exit(code)


# ── helpers ──────────────────────────────────────────────────────────────────
def parse_ts(value) -> datetime | None:
    """Stored times are ISO strings, mostly UTC with offset; a naive value is read as UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def ist_day(value) -> str | None:
    dt = parse_ts(value)
    return dt.astimezone(IST).date().isoformat() if dt else None


def ist_hm(value) -> str | None:
    dt = parse_ts(value)
    return dt.astimezone(IST).strftime("%H:%M") if dt else None


def loads(text) -> dict:
    try:
        value = json.loads(text) if text else {}
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def ro(path: Path) -> sqlite3.Connection | None:
    """Read-only, immutable: never writes, never creates -wal/-shm next to the study copy."""
    if not path.is_file():
        return None
    conn = sqlite3.connect("file:" + urllib.parse.quote(str(path)) + "?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def tables(conn: sqlite3.Connection | None) -> set[str]:
    if conn is None:
        return set()
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def nested(counter_pairs) -> dict:
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for (a, b), n in sorted(counter_pairs.items()):
        out[a][b] = n
    return dict(out)


def study_root() -> Path:
    return Path(os.getenv("SESSION_STUDY_ROOT", "/var/lib/mia/study"))


def resolve_study(arg: str) -> Path:
    if arg == "latest":
        root = study_root()
        try:
            found = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")
                     and (p / "manifest.json").is_file()]
        except FileNotFoundError:
            found = []
        except PermissionError:
            die(f"cannot read {root}: run as root (wsl -u root -- marketmind session report latest)")
        if not found:
            die(f"no imported study in {root}; run `marketmind session import <file.tgz>` first")

        def imported(p: Path) -> str:
            return str(loads((p / "import.json").read_text(encoding="utf-8")).get("imported_at", "")) \
                if (p / "import.json").is_file() else ""
        return max(found, key=lambda p: (imported(p), p.stat().st_mtime))
    path = Path(arg)
    if not path.is_absolute() and not path.exists():
        path = study_root() / arg
    if not (path / "manifest.json").is_file():
        die(f"{path} is not an imported study (no manifest.json)")
    return path.resolve()


# ── privacy ──────────────────────────────────────────────────────────────────
class Scrubber:
    """Masks the user's personal tradingsymbols (and credential-looking values) in free text."""

    def __init__(self, terms: set[str]) -> None:
        terms = {t for t in terms if t and len(t) >= 4}
        self.pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I) \
            if terms else None

    def __call__(self, text: str) -> str:
        text = REDACT.sub(lambda m: m.group(1) + m.group(2) + "<redacted>", text)
        return self.pattern.sub("<personal>", text) if self.pattern else text


def personal_terms(orch: sqlite3.Connection | None, tracker: sqlite3.Connection | None) -> set[str]:
    terms: set[str] = set()
    if tracker is not None and "personal_positions" in tables(tracker):
        for (body,) in tracker.execute("SELECT payload FROM personal_positions"):
            p = loads(body)
            terms.update(str(p.get(k) or "") for k in ("tradingsymbol", "display_name", "position_key"))
    if orch is not None and "notification_inbox" in tables(orch):
        for (body,) in orch.execute("SELECT payload_json FROM notification_inbox WHERE category='PERSONAL_TRADE'"):
            terms.add(str(loads(body).get("tradingsymbol") or ""))
    return terms


def assert_private(summary: dict) -> None:
    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() in FORBIDDEN_KEYS:
                    raise ValueError(f"forbidden field {path}.{key} in the report")
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{path}[{i}]")
    walk(summary, "summary")


# ── sections ─────────────────────────────────────────────────────────────────
def inbox_section(orch, day: str, families: dict[str, str]) -> dict:
    if "notification_inbox" not in tables(orch):
        return {"available": False}
    all_time, today, pending_old, approvals, personal_all, personal_today = (Counter() for _ in range(6))
    overrides = Counter()
    risk_stored = Counter()
    rows = orch.execute("SELECT event_id, received_at, event_at, category, status, decided_at, decision_note, "
                        "payload_json FROM notification_inbox").fetchall()
    for r in rows:
        d = ist_day(r["event_at"] or r["received_at"])
        payload = loads(r["payload_json"])
        all_time[(r["category"], r["status"])] += 1
        if d == day:
            today[(r["category"], r["status"])] += 1
        if r["status"] == "PENDING_APPROVAL" and d and d < day:
            pending_old[r["category"]] += 1
        if r["status"] == "APPROVED" and ist_day(r["decided_at"]) == day:
            family = "personal" if r["category"] == "PERSONAL_TRADE" else families.get(str(payload.get("idea_id")), "—")
            approvals[(r["category"], family)] += 1
        if r["category"] == "PERSONAL_TRADE":
            kind = str(payload.get("event_type") or "?")
            personal_all[kind] += 1
            if d == day:
                personal_today[kind] += 1
        note = r["decision_note"] or ""
        for label, prefix in (("risk_gate_block", "OVERRIDE of risk gate BLOCK"),
                              ("backtest_gate_hold", "OVERRIDE of backtest gate HOLD")):
            if note.startswith(prefix):
                overrides[label] += 1
        gate = payload.get("risk_gate")
        if isinstance(gate, dict) and d == day:
            risk_stored[str(gate.get("verdict"))] += 1
    return {"available": True, "total": len(rows), "by_category_status_today": nested(today),
            "by_category_status_all_time": nested(all_time),
            "pending_older_than_today": dict(sorted(pending_old.items())),
            "approvals_today": [{"category": c, "family": f, "count": n} for (c, f), n in sorted(approvals.items())],
            "personal_trade_events_today": dict(sorted(personal_today.items())),
            "personal_trade_events_all_time": dict(sorted(personal_all.items())),
            "gate_overrides_all_time": dict(overrides), "risk_gate_verdicts_stored_today": dict(risk_stored)}


# Entry trigger per family (session study 2026-10-05, Finding 2). Staged ideas (STAGED_*) are posted early and enter
# on ACTIVATED; every other family (equity BREAKOUT / PULLBACK, intraday option INTRADAY_BREAKOUT / _BREAKDOWN) is
# only opened when its trigger fires, so its NEW_IDEA *is* the entry: orchestrator/ideas/simulate.py open_idea(...,
# entry_at=trigger bar). Same rule as replay_lab/tools/scoreboard.py (STAGED_ENTRY / DIRECT_ENTRY), config/risk.yaml
# and config/selection.yaml activation_events, and orchestrator/ideas/monitor.py ACTIVATION_EVENTS.
STAGED_ENTRY, DIRECT_ENTRY = "ACTIVATED", "NEW_IDEA"
OUTCOME_EVENTS = {"STOP_HIT", "TRAILING_STOP_HIT", "TARGET_HIT"}


def entry_event_type(family: str) -> str:
    return STAGED_ENTRY if str(family).startswith("STAGED") else DIRECT_ENTRY


def is_outcome(etype: str) -> bool:
    return etype in OUTCOME_EVENTS or (etype.startswith("TARGET_") and etype.endswith("HIT"))


def ideas_section(orch, day: str) -> tuple[dict, dict, dict[str, str]]:
    have = tables(orch)
    if "ideas" not in have or "idea_events" not in have:
        return {"available": False}, {"available": False}, {}
    ideas = {r["idea_id"]: r for r in orch.execute(
        "SELECT idea_id, mode, kind, family, status, opened_session, payload_json FROM ideas")}
    families = {i: (r["family"] or "?") for i, r in ideas.items()}
    voidable = "void_reason" in {r[1] for r in orch.execute("PRAGMA table_info(idea_events)")}   # T-229 batch 1
    events = orch.execute("SELECT rowid AS seq, idea_id, type, at, detail_json"
                          + (", void_reason" if voidable else ", NULL AS void_reason")
                          + " FROM idea_events ORDER BY rowid").fetchall()
    voided = Counter(e["type"] for e in events if e["void_reason"])
    groups = {"new": {"IDEA", "NEW_IDEA"}, "entered": "ENTRY", "activated": {"ACTIVATED"},
              "expired": {"IDEA_EXPIRED", "EXPIRED"}, "target": None, "stop": {"STOP_HIT", "TRAILING_STOP_HIT"}}
    seen: dict[tuple[str, str], set[str]] = defaultdict(set)
    seq: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    gate_verdict, gate_code, gate_mode = Counter(), Counter(), Counter()
    for e in events:
        etype = e["type"]
        seq[e["idea_id"]][etype].append(e["seq"])
        if ist_day(e["at"]) != day:
            continue
        family = families.get(e["idea_id"], "?")
        for name, kinds in groups.items():
            if kinds == "ENTRY":
                hit = etype == entry_event_type(family)
            else:
                hit = (kinds is None and etype.startswith("TARGET_") and etype.endswith("HIT")) or bool(kinds and etype in kinds)
            if hit:
                seen[(family, name)].add(e["idea_id"])
        gate = loads(e["detail_json"]).get("backtest_gate")
        if isinstance(gate, dict):
            gate_verdict[str(gate.get("verdict"))] += 1
            gate_code[f"{gate.get('verdict')} {gate.get('code')}"] += 1
            gate_mode[str(gate.get("mode"))] += 1
    by_family: dict[str, dict[str, int]] = {}
    for fam in sorted({f for f, _ in seen}):
        by_family[fam] = {name: len(seen.get((fam, name), ())) for name in groups}

    def opened_today(i: str) -> bool:
        return str(ideas[i]["opened_session"]) == day if i in ideas else False
    # An outcome (target/stop) without the family's entry event would be a lifecycle bug: report it.
    no_entry = sorted(i for i, s in seq.items()
                      if any(is_outcome(t) for t in s) and not s.get(entry_event_type(families.get(i, "?"))))
    both = [i for i, s in seq.items() if s.get("IDEA_EXPIRED") and s.get("ACTIVATED")]
    later = [i for i in both if min(s for s in seq[i]["IDEA_EXPIRED"]) < max(seq[i]["ACTIVATED"])]
    later.sort(key=lambda i: (not opened_today(i), i))
    expired_active = []
    for i, r in ideas.items():
        expiry = (loads(r["payload_json"]).get("contract") or {}).get("expiry")
        if r["status"] == "ACTIVE" and expiry and str(expiry)[:10] < day:
            expired_active.append(i)
    statuses = Counter((r["kind"] or "?", r["status"] or "?") for r in ideas.values()
                       if str(r["opened_session"]) == day)
    ideas_out = {
        "available": True, "ideas_total": len(ideas), "ideas_opened_today": sum(statuses.values()),
        "status_of_today_ideas_by_kind": nested(statuses),
        "today_by_family": by_family,
        "premature_expiry": {
            "both_events_all_time": len(both), "activated_recorded_after_expired_all_time": len(later),
            "activated_recorded_after_expired_today": sum(opened_today(i) for i in later),
            "example_idea_ids": later[:3]},
        "contract_expired_but_active": {"count": len(expired_active), "example_idea_ids": sorted(expired_active)[:3]},
        "outcome_without_entry_all_time": {"count": len(no_entry), "example_idea_ids": no_entry[:3]},
        "voided_events_all_time": dict(voided) if voidable else None,
    }
    gate_out = {"available": True, "events_with_verdict_today": sum(gate_verdict.values()),
                "by_verdict": dict(sorted(gate_verdict.items())), "by_verdict_code": dict(gate_code.most_common()),
                "mode": dict(gate_mode)}
    return ideas_out, gate_out, families


def provenance_section(orch, day: str) -> dict:
    """T-365: how many of the day's stored records each (code_commit, config_id) produced, and how many idea events
    are quarantined as REPLAYED_INTO_LIVE. Rows written before T-365 count as 'unstamped'."""
    have = tables(orch)
    out: dict = {"available": False, "by_stamp": {}, "unstamped": 0, "replayed_into_live": 0}
    sources = []
    if "idea_events" in have:
        cols = {r[1] for r in orch.execute("PRAGMA table_info(idea_events)")}
        if {"code_commit", "config_id"} <= cols:
            sources.append(("idea_events", "COALESCE(bar_time, at)",
                            "provenance" if "provenance" in cols else "NULL"))
    if "engine_signals" in have and {"code_commit", "config_id"} <= {r[1] for r in orch.execute(
            "PRAGMA table_info(engine_signals)")}:
        sources.append(("engine_signals", "received_at", "NULL"))
    if not sources:
        return out
    counts: Counter = Counter()
    for table_name, at, prov in sources:
        for r in orch.execute(f"SELECT {at} AS at, code_commit, config_id, {prov} AS prov FROM {table_name}"):
            if ist_day(r["at"]) != day:
                continue
            if r["prov"] == "REPLAYED_INTO_LIVE":
                out["replayed_into_live"] += 1
            if not r["code_commit"] and not r["config_id"]:
                out["unstamped"] += 1
                continue
            counts[f"{r['code_commit'] or 'unknown'} / {(r['config_id'] or 'unknown')[:12]}"] += 1
    if "decisions" in have:
        for r in orch.execute("SELECT created_at, payload_json FROM decisions"):
            if ist_day(r["created_at"]) != day:
                continue
            d = loads(r["payload_json"])
            if d.get("code_commit") or d.get("config_id"):
                counts[f"{d.get('code_commit') or 'unknown'} / {(d.get('config_id') or 'unknown')[:12]}"] += 1
            else:
                out["unstamped"] += 1
    out.update(available=True, by_stamp=dict(counts.most_common()))
    return out


def personal_section(tracker, day: str) -> dict:
    have = tables(tracker)
    if "personal_positions" not in have:
        return {"available": False}
    opened = closed = open_at_export = 0
    for r in tracker.execute("SELECT status, opened_at, first_seen, closed_at FROM personal_positions"):
        opened += ist_day(r["opened_at"] or r["first_seen"]) == day
        closed += ist_day(r["closed_at"]) == day
        open_at_export += r["status"] == "OPEN"
    today, all_time = Counter(), Counter()
    if "personal_events" in have:
        for r in tracker.execute("SELECT type, at FROM personal_events"):
            all_time[r["type"]] += 1
            if ist_day(r["at"]) == day:
                today[r["type"]] += 1
    return {"available": True, "positions_opened_today": opened, "positions_closed_today": closed,
            "positions_open_at_export": open_at_export, "events_today": dict(sorted(today.items())),
            "events_all_time": dict(sorted(all_time.items()))}


def operations_section(orch, day: str) -> dict:
    if "operational_events" not in tables(orch):
        return {"available": False}
    start = datetime.combine(date.fromisoformat(day), datetime.min.time(), IST).astimezone(timezone.utc)
    lo, hi = start.isoformat()[:19], (start + timedelta(days=1)).isoformat()[:19]
    incidents: dict[tuple[str, str], dict] = {}
    batch, kite, by_service = Counter(), Counter(), Counter()
    backtest_fetch = []
    for r in orch.execute("SELECT timestamp, service, event, payload FROM operational_events "
                          "WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp", (lo, hi)):
        by_service[r["service"]] += 1
        data = loads(r["payload"]).get("data") or {}
        level = str(data.get("level") or "").upper()
        if level in ("ERROR", "CRITICAL"):
            item = incidents.setdefault((r["service"], r["event"]), {"count": 0, "first": ist_hm(r["timestamp"])})
            item["count"] += 1
            item["last"] = ist_hm(r["timestamp"])
        if r["event"] in BATCH_ALERT_EVENTS:
            batch[r["event"]] += 1
        if re.search(r"kite|token|login|session_expired", r["event"], re.I):
            kite[r["event"]] += 1
        fields = data.get("fields") or {}
        if fields.get("job") == "backtest_fetch":
            backtest_fetch.append({"time": ist_hm(r["timestamp"]), "event": r["event"],
                                   **{k: fields.get(k) for k in ("session", "status", "attempt") if k in fields}})
    return {"available": True, "events_today_by_service": dict(sorted(by_service.items())),
            "incidents_today": [{"service": s, "event": e, **v} for (s, e), v in
                                sorted(incidents.items(), key=lambda kv: (kv[1]["first"] or "", kv[0]))],
            "batch_alerts_today": dict(batch), "kite_token_events_today": dict(kite),
            "backtest_fetch_events_today": backtest_fetch[-10:]}


def journal_section(path: Path, scrub: Scrubber) -> dict:
    if not path.is_file():
        return {"available": False}
    units: dict[str, Counter] = defaultdict(Counter)
    errors: Counter = Counter()
    starts: Counter = Counter()
    lines = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            lines += 1
            m = JOURNAL.match(raw.rstrip("\n"))
            if not m:
                continue
            ident, msg = m.group(2), m.group(3)
            if ident == "systemd":
                for kind, pat in SYSTEMD.items():
                    hit = pat.match(msg)
                    if hit:
                        units[hit.group(1)][kind] += 1
                hit = STARTED.match(msg)
                if hit:
                    starts[hit.group(1)[:100]] += 1
                continue
            if ERRORISH.search(msg):
                key = re.sub(r"\d+(?:\.\d+)?", "#", scrub(msg)).strip()[:160]
                errors[f"{ident}: {key}"] += 1
    return {"available": True, "lines": lines,
            "units": {u: dict(c) for u, c in sorted(units.items())},
            "starts_by_description": dict(starts.most_common(20)),
            "distinct_errors": len(errors),
            "errors": [{"first_line": k, "count": n} for k, n in errors.most_common(25)]}


def files_section(study: Path, day: str, scrub: Scrubber) -> dict:
    out: dict = {}
    log = study / "files" / "recorder" / day / "session_log.jsonl"
    if log.is_file():
        kinds, rows = Counter(), 0
        with open(log, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                rows += 1
                kinds[str(loads(line).get("type") or "?")] += 1
        out["recorder"] = {"rows": rows, "by_type": dict(kinds.most_common(15))}
    else:
        out["recorder"] = {"rows": 0, "note": "no recorder log in the study"}
    arch = study / "files" / "insight_archive" / day
    out["insight_archive"] = {"files": sum(1 for p in arch.rglob("*") if p.is_file()) if arch.is_dir() else 0}
    state = loads((study / "files" / "batch_scheduler" / "state.json").read_text(encoding="utf-8")) \
        if (study / "files" / "batch_scheduler" / "state.json").is_file() else {}
    jobs = {}
    for job, sessions in sorted((state.get("jobs") or {}).items()):
        if isinstance(sessions, dict) and sessions:
            last = max(sessions)
            info = sessions[last] if isinstance(sessions[last], dict) else {}
            jobs[job] = {"session": last, "status": info.get("status"), "attempts": info.get("attempts")}
    out["batch_jobs"] = jobs
    incidents = []
    for p in sorted((study / "logs" / "incidents").glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^- Summary:\s*(.*)$", text, re.M)
        incidents.append({"file": p.name, "summary": scrub(m.group(1))[:220] if m else ""})
    out["incident_files"] = incidents
    results: Counter = Counter()
    failed, last = [], None
    for p in sorted((study / "logs" / "verify").glob("*.md")):
        text = ANSI.sub("", p.read_text(encoding="utf-8", errors="replace"))
        m = re.search(r"^\*\*(PASS|FAIL)[^*]*\*\*", text, re.M) or re.search(r"CHECKS? (PASSED|FAILED)", text)
        result = ("PASS" if m.group(1).startswith("PASS") else "FAIL") if m else "UNKNOWN"
        results[result] += 1
        last = {"file": p.name, "result": result, "readiness_warnings": len(re.findall(r"^\|\s*WARN\s*\|", text, re.M))}
        if result != "PASS":
            failed.append(p.name)
    out["verify_reports"] = {"count": sum(results.values()), "by_result": dict(results), "last": last,
                             "not_passed": failed[-5:]}
    return out


# ── scoreboard ───────────────────────────────────────────────────────────────
def _owner() -> str:
    if os.getenv("SESSION_OWNER"):
        return os.environ["SESSION_OWNER"]
    try:
        for line in Path("/etc/mia/mia.conf").read_text(encoding="utf-8").splitlines():
            if line.startswith("MIA_USER="):
                return line.split("=", 1)[1].strip().strip('"\'') or "mia"
    except OSError:
        pass
    return "mia"


def scoreboard_section(study: Path, day: str) -> dict:
    mia = Path(os.getenv("SESSION_MIA_DIR", "/opt/mia"))
    py = Path(os.getenv("SESSION_MIA_PYTHON", str(mia / ".venv" / "bin" / "python")))
    db = study / "db" / "orchestrator.sqlite3"
    data = mia / "replay_lab" / "data"
    if not db.is_file():
        return {"ran": False, "reason": "the study has no orchestrator database"}
    if not (mia / "replay_lab" / "tools" / "scoreboard.py").is_file() or not py.exists():
        return {"ran": False, "reason": f"scoreboard tool or Python not found on this machine ({mia}, {py})"}
    # When the release gate runs as root it gives its private TMPDIR to the service user for the scoreboard. That
    # user cannot traverse the gate's mode-0700 parent, so put only this private, chowned scratch directory in /tmp.
    work = Path(tempfile.mkdtemp(prefix="mm-scoreboard-", dir="/tmp" if os.geteuid() == 0 else None))
    try:
        os.chmod(work, 0o700)
        copy = work / "orchestrator.sqlite3"
        shutil.copyfile(db, copy)                  # a private copy: the study itself stays untouched
        (work / "out").mkdir()
        cmd = ["env", f"PYTHONPATH={mia}", str(py), "-m", "replay_lab.tools.scoreboard", "--mode", "live",
               "--sessions", day, "--ideas-db", str(copy), "--data-dir", str(data), "--out", str(work / "out")]
        if os.geteuid() == 0:
            owner = _owner()
            # A clean release gate lives below a private mode-0700 /tmp parent, which the service user cannot
            # traverse. Keep the normal service-user isolation when the checkout is reachable; run as root only for
            # this root-owned ephemeral test copy when that parent blocks the service user.
            can_read_checkout = subprocess.run(["runuser", "-u", owner, "--", "test", "-x", str(mia)],
                                               check=False, capture_output=True).returncode == 0
            if can_read_checkout:
                for p in (work, copy, work / "out"):
                    shutil.chown(p, owner, owner)
                cmd = ["runuser", "-u", owner, "--"] + cmd
        res = subprocess.run(cmd, cwd=str(mia), capture_output=True, text=True, timeout=900)
        found = sorted((work / "out").glob("scoreboard_*.json"))
        if res.returncode != 0 or not found:
            tail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["no output"]
            return {"ran": False, "reason": f"scoreboard exited {res.returncode}: {tail[0][:200]}"}
        report = json.loads(found[0].read_text(encoding="utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"ran": False, "reason": f"{type(exc).__name__}: {str(exc)[:200]}"}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    keys = ("ideas", "entered", "labelled", "accuracy", "accuracy_decided", "net_rupees", "expectancy_rupees",
            "worst_trade_rupees", "max_drawdown_rupees", "noise", "ambiguous")
    rows = []
    block = (report.get("per_session") or {}).get(day) or report.get("overall") or {}
    for key, title in (("mia_notified", "MIA notified"), ("mia_all", "MIA all"), ("reference", "Reference")):
        s = block.get(key) or {}
        rows.append({"system": title, **{k: s.get(k) for k in keys}, "baseline": s.get("baseline")})
    mia_trades = [t for t in report.get("trades") or [] if t.get("system") == "MIA" and t.get("entry_at")]
    no_bars = sum(1 for t in mia_trades if t.get("bar_source") in (None, "none"))
    note = None
    if not data.is_dir():
        note = f"this machine has no replay data at {data}: outcomes cannot be labelled"
    elif mia_trades and not any((r.get("labelled") or 0) for r in rows):
        note = (f"none of the {len(mia_trades)} entered MIA ideas could be labelled ({no_bars} without premium bars "
                "on this machine): the accuracy and rupees are not measured yet. Re-run the report after the "
                "after-close batch (minute_history / replay_universe) has covered this session here")
    return {"ran": True, "session": day, "mia_data": block.get("mia_data", True), "rows": rows,
            "entered_mia_trades": len(mia_trades), "entered_without_bars": no_bars, "note": note,
            "config_versions": report.get("config_versions")}


# ── live extras (this machine only) ──────────────────────────────────────────
def _run(cmd: list[str], timeout: int) -> tuple[int, list[str]]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, [f"{type(exc).__name__}: {exc}"[:200]]
    lines = [ANSI.sub("", ln).rstrip() for ln in (res.stdout + res.stderr).splitlines() if ln.strip()]
    return res.returncode, lines


def live_section(scrub: Scrubber) -> dict:
    now = os.getenv("SESSION_NOW") or datetime.now(IST).isoformat(timespec="seconds")
    mm = os.getenv("SESSION_MARKETMIND_BIN") or shutil.which("marketmind") or "/usr/local/bin/marketmind"
    out: dict = {"at": now}
    if not Path(mm).exists():
        out["note"] = f"marketmind command not found ({mm})"
        return out
    rc, lines = _run([mm, "verify"], 900)
    summary = [ln for ln in lines if re.search(r"CHECKS? (PASSED|FAILED)", ln)]
    out["verify"] = {"exit": rc, "summary": scrub(summary[-1]) if summary else (scrub(lines[-1]) if lines else "?"),
                     "failures": [scrub(ln)[:200] for ln in lines if ln.startswith("[FAIL]")][:15],
                     "readiness_warnings": [scrub(ln)[:200] for ln in lines if ln.startswith("[WARN]")][:15]}
    rc, lines = _run([mm, "perms", "check"], 300)
    out["perms_check"] = {"exit": rc, "result": scrub(lines[-1]) if lines else "?",
                          "problems": [scrub(ln)[:200] for ln in lines if ln.startswith(("[FAIL]", "[WARN]", "[SKIP]"))][:10]}
    rc, lines = _run([mm, "health"], 120)
    out["health"] = {"exit": rc, "lines": [scrub(ln)[:200] for ln in lines][:20]}
    rc, lines = _run([mm, "data", "status"], 120)
    out["data_status"] = {"exit": rc, "lines": [scrub(ln)[:200] for ln in lines][:12]}
    units = {}
    for unit in ("mia-athena", "mia-orchestrator", "mia-tracker", "mia-client", "mia-insight-data"):
        rc, lines = _run(["systemctl", "show", unit, "-p", "ActiveState", "-p", "ActiveEnterTimestamp",
                          "-p", "NRestarts"], 20)
        units[unit] = dict(ln.split("=", 1) for ln in lines if "=" in ln) if rc == 0 else {"error": lines[:1]}
    out["units"] = units
    try:
        sys.path.insert(0, str(HERE))
        sys.dont_write_bytecode = True           # never leave scripts/__pycache__ in the checkout
        import session_transfer                 # same path discovery the export uses
        state_path = session_transfer.discover(now[:10])["files"]["batch_scheduler/state.json"]
        jobs = loads(Path(state_path).read_text(encoding="utf-8")).get("jobs") or {}
        fetch = jobs.get("backtest_fetch") or {}
        last = max(fetch) if fetch else None
        out["backtest_fetch"] = ({"session": last, **{k: fetch[last].get(k) for k in
                                  ("status", "attempts", "started_at", "finished_at", "reason")}}
                                 if last else {"status": "never started (no entry in the batch state)"})
    except Exception as exc:                      # noqa: BLE001 — optional extra, never fatal
        out["backtest_fetch"] = {"status": f"unavailable ({type(exc).__name__})"}
    return out


# ── render ───────────────────────────────────────────────────────────────────
def table(headers: list[str], rows: list[list]) -> list[str]:
    if not rows:
        return ["_none_"]
    return ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)] + \
        ["| " + " | ".join("—" if v is None else str(v) for v in r) + " |" for r in rows]


def kv(d: dict | None) -> str:
    return ", ".join(f"{k} {n}" for k, n in d.items()) if d else "none"


def cat_status(block: dict) -> list[str]:
    statuses = sorted({s for v in block.values() for s in v})
    return table(["Category"] + statuses + ["Total"],
                 [[c] + [v.get(s, 0) for s in statuses] + [sum(v.values())] for c, v in sorted(block.items())])


# ── alert load (R-090) ───────────────────────────────────────────────────────
_ALERT_BUDGET: tuple | None = None


def _load_alert_budget():
    """orchestrator/alert_budget.py loaded by path (it is pure) plus its validated config. The config needs PyYAML; this
    script runs under the system python3, so without PyYAML the MIA venv python dumps it as JSON instead."""
    global _ALERT_BUDGET
    if _ALERT_BUDGET is None:
        _ALERT_BUDGET = _load_alert_budget_once()
    return _ALERT_BUDGET


def _load_alert_budget_once():
    import importlib.util
    for base in (os.getenv("SESSION_MIA_DIR"), str(HERE.parent / "mia")):
        path = Path(base) / "orchestrator" / "alert_budget.py" if base else None
        if path and path.is_file():
            break
    else:
        return None, None, "alert_budget.py not found"
    spec = importlib.util.spec_from_file_location("alert_budget_report", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod   # dataclass-free module, but keeps tracebacks readable
    spec.loader.exec_module(mod)
    try:
        return mod, mod.load_config(), None
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 - an invalid config is reported, never fatal for the report
        return mod, None, f"alerts config invalid: {exc}"
    py = os.getenv("SESSION_MIA_PYTHON", str(path.parents[2] / ".venv" / "bin" / "python"))
    code, lines = _run([py, str(path), "--dump-config"], 60)
    try:
        data = json.loads("\n".join(lines))
        if "error" in data:
            return mod, None, f"alerts config invalid: {data['error']}"
        return mod, mod.config_from_json(data), None
    except (ValueError, KeyError):
        return mod, None, "alerts config unavailable (no PyYAML and the MIA python could not dump it)"


def alert_load_section(orch, day: str) -> dict:
    """Counts only: alert rows of the day by tier and hour, groups, peak / flood minutes in the rate window. Uses the
    same tiering as the live monitor (orchestrator/alert_budget.py, config/alerts.yaml)."""
    if "notification_inbox" not in tables(orch):
        return {"available": False}
    mod, cfg, why = _load_alert_budget()
    if cfg is None:
        return {"available": False, "reason": why}
    alerts = _inbox_alert_rows(orch, day, mod, cfg)
    stats = mod.compute_stats(alerts, datetime.combine(date.fromisoformat(day), datetime.max.time(), IST), cfg)
    times = sorted(t for a in alerts if mod.tier_of(a, cfg) in cfg["count_tiers"] and (t := mod.parse_time(a["event_at"])))
    counts = mod.window_counts(times, cfg["window_minutes"])
    peak_at = ist_hm(times[counts.index(max(counts))].isoformat()) if counts else None
    by_type = Counter((mod.tier_of(a, cfg), str(a["event_type"] or "?")) for a in alerts)
    return {"available": True, "alert_rows": len(alerts), "by_tier": stats["by_tier"],
            "groups_by_tier": stats["groups_by_tier"],
            "by_hour": mod.by_hour(alerts, date.fromisoformat(day), cfg),
            "by_tier_and_event_type": [{"tier": t, "event_type": e, "count": n} for (t, e), n in sorted(by_type.items())],
            "window_minutes": cfg["window_minutes"], "counted_tiers": sorted(cfg["count_tiers"]),
            "peak_window_count": stats["peak_window"], "peak_window_ends_at": peak_at,
            "flood_minutes": mod.flood_minutes(times, cfg), "flood_threshold": cfg["flood_threshold"],
            "green_max": cfg["green_max"], "amber_max": cfg["amber_max"],
            "opening_quiet_minutes": cfg["opening_quiet_minutes"],
            "ten_minute_rule": "ISA-18.2 / EEMUA 191: about 1 new alarm per 10 minutes sustained, a burst of ~10 at most"}


def _inbox_alert_rows(orch, day: str, mod, cfg) -> list[dict]:
    """The day's alert rows of the approval inbox, tiered like the live monitor (no account data is read)."""
    alerts = []
    for r in orch.execute("SELECT event_id, event_at, received_at, category, status, symbol, payload_json "
                          "FROM notification_inbox"):
        payload = loads(r["payload_json"])
        alert = {"event_id": r["event_id"], "category": r["category"], "status": r["status"], "symbol": r["symbol"],
                 "event_at": r["event_at"] or r["received_at"],
                 "event_type": payload.get("event_type") or payload.get("decision"),
                 "position_id": payload.get("position_id"), "tradingsymbol": payload.get("tradingsymbol"),
                 "idea_id": payload.get("idea_id")}
        if ist_day(alert["event_at"]) == day and mod.is_alert_row(alert, cfg):
            alerts.append(alert)
    if "idea_position_links" in tables(orch):   # T-502: an idea the user entered is a held position (like the monitor)
        links = [dict(r) for r in orch.execute("SELECT link_id, idea_id, entered_at, closed_at FROM idea_position_links"
                                               " WHERE entered_at IS NOT NULL")]
        mod.mark_held_ideas(alerts, links)
    for alert in alerts:
        alert["tier"] = mod.tier_of(alert, cfg)
    return alerts


# ── alerts study (alert history, acks / snoozes, early-exit false alarms) ────
# The alert-history table is owned by orchestrator/alert_history.py (every generated alert, persisted); its name and
# columns are detected so the report works before and after that table lands. Fallback: the inbox alert rows.
ALERT_HISTORY_TABLES = ("alert_history", "alerts_history", "alert_log", "alert_events")
ALERT_TIME_COLUMNS = ("event_at", "generated_at", "created_at", "fired_at", "received_at", "timestamp", "at")
ALERT_TYPE_COLUMNS = ("event_type", "kind", "type", "event")
ALERT_OUTCOME_COLUMNS = ("outcome", "result", "status", "state")
ALERT_ID_COLUMNS = ("event_id", "alert_id", "alert_key", "id")
STOP_LIKE = {"STOP_HIT", "TRAILING_STOP_HIT", "LIMIT_LOSS_EXIT"}


def fo_session(day: str) -> tuple[str, str] | None:
    """T-906 (SSOT-07): ("HH:MM", "HH:MM") [open, close) of F&O continuous trading on ``day`` from
    mia/config/session_schedule.yaml through scripts/mm_policy.py (09:15-15:40 since the 3 Aug 2026 closing auction,
    09:15-15:30 before). None when the schedule cannot say. No clock literal in this report."""
    try:
        sys.path.insert(0, str(HERE))
        sys.dont_write_bytecode = True
        import mm_policy
        w = mm_policy.fo_window(date.fromisoformat(day))
    except (ImportError, ValueError, OSError):
        return None
    return (w[0].strftime("%H:%M"), w[1].strftime("%H:%M")) if w else None


def session_slots(day: str) -> list[str]:
    """30-minute slots of the alert histogram, from the hour of the F&O open to the slot holding the F&O close (the
    15:30 slot covers 15:30-15:39 in the closing-auction era). Empty when the schedule cannot say (the histogram then
    lists only the slots that had alerts)."""
    w = fo_session(day)
    if not w:
        return []
    start, end = int(w[0][:2]) * 60, int(w[1][:2]) * 60 + int(w[1][3:])
    last = (end - 1) // 30 * 30
    return [f"{m // 60:02d}:{m % 60:02d}" for m in range(start, last + 1, 30)]


def _first(cols: list[str], wanted: tuple[str, ...]) -> str | None:
    return next((c for c in wanted if c in cols), None)


def _slot(value) -> str | None:
    dt = parse_ts(value)
    if not dt:
        return None
    dt = dt.astimezone(IST)
    return f"{dt.hour:02d}:{30 if dt.minute >= 30 else 0:02d}"


def _history_alert_rows(orch, day: str, table: str, mod, cfg) -> list[dict]:
    cols = [r[1] for r in orch.execute(f'PRAGMA table_info("{table}")')]
    tcol, ycol = _first(cols, ALERT_TIME_COLUMNS), _first(cols, ALERT_TYPE_COLUMNS)
    ocol, icol = _first(cols, ALERT_OUTCOME_COLUMNS), _first(cols, ALERT_ID_COLUMNS)
    rows = []
    for r in orch.execute(f'SELECT * FROM "{table}"'):
        at = r[tcol] if tcol else None
        if ist_day(at) != day:
            continue
        payload = loads(r["payload_json"]) if "payload_json" in cols else {}
        alert = {"event_id": r[icol] if icol else None, "event_at": at,
                 "event_type": str(r[ycol] if ycol else payload.get("event_type") or "?").upper(),
                 "category": r["category"] if "category" in cols else payload.get("category"),
                 "status": r["status"] if "status" in cols else None,
                 "symbol": r["symbol"] if "symbol" in cols else None,
                 "position_id": r["position_id"] if "position_id" in cols else payload.get("position_id"),
                 "tradingsymbol": payload.get("tradingsymbol"),
                 "outcome": str(r[ocol]) if ocol and r[ocol] is not None else None}
        tier = str(r["tier"]).lower() if "tier" in cols and r["tier"] else None
        alert["tier"] = tier or (mod.tier_of(alert, cfg) if cfg else "?")
        rows.append(alert)
    return rows


def _acks_block(orch, day: str, alert_ids: set[str]) -> dict:
    if "alert_acks" not in tables(orch):
        return {"available": False, "reason": "no alert_acks table in the study"}
    acks, snoozes, by_source, by_kind = set(), set(), Counter(), Counter()
    rows = 0
    for r in orch.execute("SELECT alert_key, kind, action, acked_at, source FROM alert_acks"):
        if ist_day(r["acked_at"]) != day:
            continue
        rows += 1
        by_source[f"{r['action']} {r['source'] or '?'}"] += 1
        if r["action"] == "ACK":
            acks.add(r["alert_key"]); by_kind[str(r["kind"] or "?").upper()] += 1
        else:
            snoozes.add(r["alert_key"])
    matched = len({k for k in acks | snoozes if k in alert_ids or k.split("|")[0] in alert_ids})
    return {"available": True, "rows_today": rows, "acked_alerts": len(acks), "snoozed_alerts": len(snoozes),
            "acked_and_snoozed": len(acks & snoozes), "keys_matching_an_alert_of_the_day": matched,
            "ack_share_of_alerts": round(len(acks) / len(alert_ids), 3) if alert_ids else None,
            "by_action_source": dict(sorted(by_source.items())), "acked_by_event_type": dict(by_kind.most_common(15))}


def _early_exit_block(orch, tracker, day: str) -> dict:
    """False-alarm candidates (R-096 study): early-exit warnings on positions that later hit a target; the opposite
    (a stop after the warning) is the useful-warning candidate. Per position, from the Tracker's personal events;
    counts only, nothing about which position."""
    if "early_exit_warnings" not in tables(orch):
        return {"available": False, "reason": "no early_exit_warnings table in the study (feature off or never fired)"}
    warnings = [dict(r) for r in orch.execute(
        "SELECT position_key, cause, fired_at, severity, merged_stop_near FROM early_exit_warnings WHERE session=?", (day,))]
    first_at: dict[str, str] = {}
    for w in warnings:
        first_at[w["position_key"]] = min(first_at.get(w["position_key"], w["fired_at"]), w["fired_at"])
    out = {"available": True, "warnings_today": len(warnings), "positions_warned": len(first_at),
           "by_cause": dict(sorted(Counter(w["cause"] for w in warnings).items())),
           "by_severity": dict(sorted(Counter(w["severity"] for w in warnings).items())),
           "merged_with_stop_near": sum(1 for w in warnings if w["merged_stop_near"])}
    if tracker is None or not {"personal_positions", "personal_events"} <= tables(tracker):
        out["outcomes"] = {"available": False, "reason": "no Tracker personal-trade tables in the study: outcomes after the warnings unknown"}
        return out
    ids: dict[str, set[str]] = defaultdict(set)
    for r in tracker.execute("SELECT id, position_key FROM personal_positions"):
        if r["position_key"] in first_at:
            ids[r["position_key"]].add(r["id"])
    later: dict[str, set[str]] = defaultdict(set)
    for r in tracker.execute("SELECT position_id, type, at FROM personal_events"):
        for key, members in ids.items():
            if r["position_id"] in members and (parse_ts(r["at"]) or datetime.max.replace(tzinfo=timezone.utc)) > \
                    (parse_ts(first_at[key]) or datetime.min.replace(tzinfo=timezone.utc)):
                later[key].add(str(r["type"]).upper())
    target = stop = closed_flat = unresolved = untracked = 0
    for key in first_at:
        if key not in ids:
            untracked += 1; continue
        kinds = later.get(key, set())
        if any(k.startswith("TARGET_") and k.endswith("HIT") or k == "TARGET_HIT" for k in kinds):
            target += 1
        elif kinds & STOP_LIKE:
            stop += 1
        elif "PERSONAL_CLOSED" in kinds:
            closed_flat += 1
        else:
            unresolved += 1
    n = target + stop + closed_flat
    out["outcomes"] = {"available": True, "false_alarm_candidates_target_after_warning": target,
                       "useful_warning_candidates_stop_after_warning": stop,
                       "closed_without_target_or_stop": closed_flat, "still_open_or_no_later_event": unresolved,
                       "position_not_in_tracker": untracked, "resolved": n,
                       "false_alarm_rate": round(target / n, 3) if n else None,
                       "false_alarm_wilson95": list(wilson(target, n)) if n else None}
    return out


def alerts_section(orch, tracker, day: str) -> dict:
    """Alert study for the evening review (counts and rates only): every alert of the day by tier, type and outcome,
    a 30-minute time-of-day histogram, acknowledged / snoozed / collapsed counts and the early-exit false-alarm
    candidates. Source: the Orchestrator alert-history table when the study has one, else the inbox alert rows."""
    if orch is None:
        return {"available": False, "reason": "no orchestrator database in the study"}
    mod, cfg, why = _load_alert_budget()
    table = next((t for t in ALERT_HISTORY_TABLES if t in tables(orch)), None)
    if table:
        rows = _history_alert_rows(orch, day, table, mod, cfg)
        source = f"table {table}"
    elif cfg is not None and "notification_inbox" in tables(orch):
        rows = _inbox_alert_rows(orch, day, mod, cfg)
        source = "notification_inbox alert rows (no alert-history table in the study yet)"
    else:
        return {"available": False, "reason": why or "no alert-history table and no inbox in the study"}
    slots: Counter = Counter(s for a in rows if (s := _slot(a["event_at"])))
    histogram = {s: slots.get(s, 0) for s in session_slots(day)}
    histogram.update({s: n for s, n in sorted(slots.items()) if s not in histogram})
    ids = {str(a["event_id"]) for a in rows if a.get("event_id")}
    collapsed = None
    if cfg is not None and rows:
        groups = mod.group_alerts(rows, cfg)
        collapsed = {"visible_groups": len(groups), "rows_folded_into_a_group": len(rows) - len(groups),
                     "groups_with_repeats": sum(1 for g in groups if g["count"] > 1),
                     "largest_group": max((g["count"] for g in groups), default=0),
                     "group_window_seconds": cfg["group_window_seconds"]}
    outcome = Counter(str(a.get("outcome") or a.get("status") or "—") for a in rows)
    return {"available": True, "source": source, "alerts_today": len(rows),
            "by_tier": dict(sorted(Counter(a["tier"] for a in rows).items())),
            "by_type": dict(Counter(str(a["event_type"] or "?") for a in rows).most_common(30)),
            "by_tier_and_type": [{"tier": t, "event_type": e, "count": n} for (t, e), n in
                                 sorted(Counter((a["tier"], str(a["event_type"] or "?")) for a in rows).items())],
            "by_outcome": dict(sorted(outcome.items())),
            "time_of_day_30min": histogram,
            "acks": _acks_block(orch, day, ids), "collapsed": collapsed, "tiering": None if cfg else why,
            "early_exit": _early_exit_block(orch, tracker, day),
            "label": "Counts and rates only; a few sessions prove nothing. Review input, never a rule change."}


def alert_history_section(orch, day: str) -> dict:
    """R-101: counts from the append-only alert_history table (every generated alert, incl. collapsed / capped /
    snoozed) and its display marks. Counts only; the rows themselves are exported from the dashboard as CSV."""
    if "alert_history" not in tables(orch):
        return {"available": False, "reason": "no alert_history table (the dashboard history was never opened)"}
    tiers = Counter(r["tier"] for r in orch.execute("SELECT tier FROM alert_history WHERE session=?", (day,)))
    states: Counter = Counter()
    if "alert_history_marks" in tables(orch):
        states.update(r["state"] for r in orch.execute(
            "SELECT m.state FROM alert_history_marks m JOIN alert_history h ON h.event_id=m.event_id WHERE h.session=?", (day,)))
    return {"available": True, "count": sum(tiers.values()), "by_tier": {t: tiers.get(t, 0) for t in ("critical", "action", "info")},
            "by_state": {s.lower(): states.get(s, 0) for s in ("SHOWN", "COLLAPSED", "CAPPED", "ACKED", "SNOOZED")}}


def picks_section(orch, day: str) -> dict:
    """R-093: counts of the day's picks board (no symbols, prices or account data): picks listed, triggered, outcomes
    (T1 / T2 / T3 / stop / open at close), expired, invalid, cap reached and the mean R on the underlying."""
    if "picks_rows" not in tables(orch):
        return {"available": False, "reason": "no picks tables in the study (board not deployed or never evaluated)"}
    rows = [dict(r) for r in orch.execute(
        "SELECT listed, status, triggered_at, outcome_result, outcome_r, row_json FROM picks_rows WHERE session=?", (day,))]
    caps = sum(1 for r in rows if (loads(r["row_json"]) or {}).get("cap_reached"))
    cap_outcomes = Counter(r["outcome_result"] or "OPEN" for r in rows if (loads(r["row_json"]) or {}).get("cap_reached"))
    outcomes = Counter(r["outcome_result"] for r in rows if r["outcome_result"])
    rs = [r["outcome_r"] for r in rows if r["outcome_r"] is not None and r["outcome_result"] != "OPEN_AT_CLOSE"]
    events = Counter(r[0] for r in orch.execute("SELECT event FROM picks_events WHERE session=?", (day,)))
    return {"available": True, "listed_picks": sum(1 for r in rows if r["listed"] == "PICK"),
            "candidates": len(rows), "triggered": sum(1 for r in rows if r["triggered_at"]),
            "cap_reached": caps, "cap_reached_outcomes": dict(sorted(cap_outcomes.items())), "outcomes": dict(sorted(outcomes.items())),
            "expired": sum(1 for r in rows if r["status"] == "EXPIRED"),
            "invalid": sum(1 for r in rows if r["status"] == "INVALID"),
            "closed_with_r": len(rs), "mean_r_underlying": round(sum(rs) / len(rs), 2) if rs else None,
            "rescores": events.get("RESCORE", 0), "replacements": events.get("REPLACED", 0)}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for a proportion (95% by default); None when there are no trials."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)


def _engine_db(study: Path, live: bool) -> Path | None:
    """The engine's own database: a copy in the study when the export includes one, else (same machine only) the live
    file read-only. The engine database is not part of the standard export, so off-machine reports say so."""
    cands = [study / "db" / "engine.sqlite3"]
    if os.getenv("SESSION_ENGINE_DB"):
        cands.insert(0, Path(os.environ["SESSION_ENGINE_DB"]))
    elif live:
        mia = Path(os.getenv("SESSION_MIA_DIR", str(HERE.parent / "mia")))
        cands.append(mia / "replay_lab" / "data" / "market_minds" / "state" / "engine.sqlite3")
    return next((c for c in cands if c.is_file()), None)


def _outcome_stats(rows: list[dict]) -> dict:
    done = [r for r in rows if r["status"] == "COMPLETE"]
    n = len(done)

    def rate(col: str, rr: float) -> dict:
        k = sum(1 for r in done if r[col])
        ci = wilson(k, n)
        return {"hits": k, "rate": round(k / n, 3) if n else None, "wilson95": list(ci) if ci else None,
                "break_even_rate": round(1 / (1 + rr), 3)}

    def mean(col: str):
        v = [r[col] for r in done if r[col] is not None]
        return round(sum(v) / len(v), 3) if v else None

    return {"signals": len(rows), "outcomes": n, "unresolved": len(rows) - n,
            "hit_1r": rate("hit_1r", 1.0), "hit_1_5r": rate("hit_1_5r", 1.5),
            "mean_r_1r_rule": mean("r_at_1r"), "mean_r_1_5r_rule": mean("r_at_1_5r"),
            "mean_mae_r": mean("mae_r"), "mean_mfe_r": mean("mfe_r"),
            "first_event": dict(sorted(Counter(str(r["first_event"]) for r in done).items()))}


def engine_outcomes_section(study: Path, day: str, live: bool) -> dict:
    """T-300: shadow outcomes of OBSERVED engine signals on the underlying (signal_engine.outcomes). Counts and rates only:
    no symbols, levels or prices. Observe-only evidence of unproven rules: a few trades prove nothing."""
    db = _engine_db(study, live)
    if db is None:
        return {"available": False, "reason": "no engine database in the study (the standard export does not include it; "
                                              "run on the machine that recorded the session)"}
    if study in db.parents:
        conn = ro(db)
    else:     # the live engine DB is in WAL mode and may be open: honour the WAL (not immutable), still read-only
        conn = sqlite3.connect("file:" + urllib.parse.quote(str(db)) + "?mode=ro", uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
    try:
        if "signal_outcomes" not in tables(conn):
            return {"available": False, "reason": "engine database has no signal_outcomes table yet "
                                                  "(run `python -m signal_engine.outcomes --date " + day + "`)"}
        rows = [dict(r) for r in conn.execute(
            "SELECT session, status, first_event, hit_1r, hit_1_5r, r_at_1r, r_at_1_5r, mae_r, mfe_r "
            "FROM signal_outcomes WHERE session<=?", (day,))]
    finally:
        conn.close()
    return {"available": True, "label": "UNPROVEN, observe-only: shadow outcome on the underlying, no costs, not a result",
            "day": _outcome_stats([r for r in rows if r["session"] == day]),
            "cumulative": _outcome_stats(rows), "sessions": len({r["session"] for r in rows})}


def render(s: dict) -> str:
    m, day = s["manifest"], s["session_date"]
    L = [f"# Session study {day} — {m['hostname']}", "",
         "Aggregate report generated by `marketmind session report` from the imported study copy "
         f"(`{s['study']}`). Counts only: no personal quantities, prices, P&L, account ids or tokens. "
         "Decision support evidence; nothing here approves or places a trade.", "",
         "## Deployment", "",
         f"- Session commit: `{m.get('git_commit')}` · exported {m.get('created_at')} · report generated {s['generated_at']}",
         f"- Missing on the source machine: {', '.join(m.get('missing') or []) or 'nothing'}",
         f"- Journal: {m.get('journal')}"]
    pv = s.get("provenance") or {}
    if pv.get("available"):
        L.append("- Provenance (records by code_commit / config_id): "
                 + (", ".join(f"`{k}` {v}" for k, v in pv["by_stamp"].items()) or "none stamped")
                 + f"; unstamped {pv['unstamped']}; replayed into live (quarantined) {pv['replayed_into_live']}")
    else:
        L.append("- Provenance: not recorded in this study (database predates T-365)")
    L += [""]
    L += render_leading(s.get("leading_metrics"))
    if s.get("labels_missing"):
        L[2:2] = ["> **OUTCOME LABELS MISSING.** The scoreboard has not (fully) labelled this session's ideas yet "
                  "(after-close minute bars or scoreboard not finished here). Accuracy and rupee figures below are "
                  "NOT measured. A rerun at 08:00 next morning replaces this report once the labels exist.", ""]
    live = s.get("live")
    if live:
        L += [f"### Live at {live['at']} (this machine, read-only)", ""]
        if live.get("note"):
            L += [f"- {live['note']}", ""]
        else:
            v = live["verify"]
            L += [f"- `marketmind verify`: {v['summary']} (exit {v['exit']})"]
            L += [f"  - {x}" for x in v["failures"] + v["readiness_warnings"]]
            p = live["perms_check"]
            L += [f"- `marketmind perms check`: {p['result']} (exit {p['exit']})"] + [f"  - {x}" for x in p["problems"]]
            L += ["- `marketmind health`:", "", "```"] + live["health"]["lines"] + ["```", "",
                  "- `marketmind data status`:", "", "```"] + live["data_status"]["lines"] + ["```", ""]
            L += table(["Unit", "State", "Active since", "Restarts"],
                       [[u, i.get("ActiveState"), i.get("ActiveEnterTimestamp"), i.get("NRestarts")]
                        for u, i in live["units"].items()])
            bf = live["backtest_fetch"]
            L += ["", f"- Batch job `backtest_fetch` (live state): " + ", ".join(f"{k} {v}" for k, v in bf.items()), ""]
    else:
        L += ["_Live checks not included (report built away from the recording machine or with --no-live)._", ""]

    f = s["files"]
    L += ["## Kite / data", "",
          f"- Recorder rows written ({day}): {f['recorder']['rows']}"
          + (f" — by type: {', '.join(f'{k} {n}' for k, n in f['recorder'].get('by_type', {}).items())}"
             if f['recorder'].get('by_type') else ""),
          f"- Insight archive files for the day: {f['insight_archive']['files']}",
          f"- Kite/token Operations events today: {kv(s['operations'].get('kite_token_events_today'))}", ""]

    ib = s["inbox"]
    L += ["## Approval inbox (T-229 baseline)", ""]
    if ib.get("available"):
        L += [f"Total rows: {ib['total']}.", "", "**Today** (by event time, IST):", ""] + cat_status(ib["by_category_status_today"])
        L += ["", "**All time:**", ""] + cat_status(ib["by_category_status_all_time"])
        L += ["", f"- PENDING older than {day}: " + (", ".join(f"{k} {n}" for k, n in ib["pending_older_than_today"].items()) or "none"),
              f"- PERSONAL_TRADE inbox events today: {sum(ib['personal_trade_events_today'].values())} "
              f"({', '.join(f'{k} {n}' for k, n in ib['personal_trade_events_today'].items()) or 'none'}); "
              f"all time {sum(ib['personal_trade_events_all_time'].values())}",
              "- Approvals today (category · family): " + (", ".join(f"{a['category']} · {a['family']} ×{a['count']}"
                                                                    for a in ib["approvals_today"]) or "none"), ""]
    else:
        L += ["_No approval inbox in the study._", ""]

    idx = s["ideas"]
    L += ["## Ideas", ""]
    if idx.get("available"):
        L += [f"Ideas in the database: {idx['ideas_total']}; opened {day}: {idx['ideas_opened_today']}.", "",
              f"Distinct ideas per family with each event on {day}:", ""]
        L += table(["Family", "New", "Entered", "Activated", "Expired", "Target", "Stop"],
                   [[fam, v["new"], v.get("entered", "—"), v["activated"], v["expired"], v["target"], v["stop"]]
                    for fam, v in idx["today_by_family"].items()])
        L += ["", "Entered = the family's entry event: ACTIVATED for STAGED_* families; NEW_IDEA for all others "
                  "(BREAKOUT, PULLBACK, INTRADAY_*), which are opened only when their trigger fires, so they never "
                  "record ACTIVATED. New counts IDEA/NEW_IDEA; a staged idea that stays at WATCHLIST has none."]
        pe, ce = idx["premature_expiry"], idx["contract_expired_but_active"]
        L += ["", f"- Premature expiry (T-229 RC5): {pe['both_events_all_time']} ideas have both IDEA_EXPIRED and "
                  f"ACTIVATED; in {pe['activated_recorded_after_expired_all_time']} the ACTIVATED event was recorded "
                  f"after the IDEA_EXPIRED one ({pe['activated_recorded_after_expired_today']} opened {day}). "
                  f"Examples: {', '.join(pe['example_idea_ids']) or '—'}",
              f"- Target/stop recorded without the family's entry event (all time): "
              f"{(idx.get('outcome_without_entry_all_time') or {}).get('count', '—')}"
              + (f" (e.g. {', '.join(idx['outcome_without_entry_all_time']['example_idea_ids'])})"
                 if (idx.get('outcome_without_entry_all_time') or {}).get('example_idea_ids') else ""),
              f"- Contract expiry before {day} but status ACTIVE: {ce['count']}"
              + (f" (e.g. {', '.join(ce['example_idea_ids'])})" if ce["example_idea_ids"] else ""),
              "- Voided idea events (T-229): " + ("not supported by this database" if idx["voided_events_all_time"] is None
                                                  else (", ".join(f"{k} {n}" for k, n in idx["voided_events_all_time"].items())
                                                        or "none")), ""]
    else:
        L += ["_No idea store in the study._", ""]

    g = s["backtest_gate"]
    L += ["## Backtest gate (T-225, shadow)", ""]
    if g.get("available"):
        L += [f"Idea events of {day} carrying a verdict: {g['events_with_verdict_today']} "
              f"(mode: {', '.join(f'{k} {n}' for k, n in g['mode'].items()) or '—'}).", ""]
        L += table(["Verdict · code", "Events"], [[k, n] for k, n in g["by_verdict_code"].items()])
        L += [""]
    else:
        L += ["_No idea events in the study._", ""]
    L += ["## Risk gate (T-198)", "",
          "The risk-gate verdict is computed when the inbox is read and is not stored, so PASS/BLOCK/UNAVAILABLE "
          "counts cannot be rebuilt from the study. Stored: "
          f"verdicts in payloads today {kv(ib.get('risk_gate_verdicts_stored_today'))}; approval overrides "
          f"(all time) {kv(ib.get('gate_overrides_all_time'))}.", ""]

    p = s["personal"]
    L += ["## Personal trades (T-210/T-226) — counts only", ""]
    if p.get("available"):
        L += [f"- Positions opened {day}: {p['positions_opened_today']} · closed: {p['positions_closed_today']} · "
              f"open at export: {p['positions_open_at_export']}", ""]
        L += table(["Event type", f"{day}", "All time"],
                   [[k, p["events_today"].get(k, 0), n] for k, n in p["events_all_time"].items()])
        L += [""]
    else:
        L += ["_No personal-trade tables in the study._", ""]

    sb = s["scoreboard"]
    L += ["## Scoreboard (MIA ideas vs reference alerts, 1 lot after costs)", ""]
    if sb.get("ran"):
        L += table(["System", "Ideas", "Entered", "Labelled", "T1 before stop", "Acc. decided", "Net ₹",
                    "Expectancy ₹", "Worst ₹", "Max DD ₹"],
                   [[r["system"], r["ideas"], r["entered"], r["labelled"], r["accuracy"], r["accuracy_decided"],
                     r["net_rupees"], r["expectancy_rupees"], r["worst_trade_rupees"], r["max_drawdown_rupees"]]
                    for r in sb["rows"]])
        L += ["", f"- Entered MIA ideas: {sb['entered_mia_trades']}, without premium bars on this machine: "
                  f"{sb['entered_without_bars']}." + (f" **{sb['note']}**" if sb.get("note") else ""), ""]
    else:
        L += [f"_Not run: {sb.get('reason')}_", ""]

    al = s.get("alert_load") or {}
    L += ["## Alert load (R-090)", ""]
    if al.get("available"):
        L += [f"Alert rows {day}: {al['alert_rows']} (critical {al['by_tier']['critical']}, action {al['by_tier']['action']}, "
              f"info {al['by_tier']['info']}); visible rows after grouping: critical {al['groups_by_tier']['critical']}, "
              f"action {al['groups_by_tier']['action']}, info 1 summary line.",
              f"- Peak {al['window_minutes']:g}-minute count ({'+'.join(al['counted_tiers'])}): {al['peak_window_count']}"
              f" (ending {al['peak_window_ends_at'] or '—'}); guide: green ≤ {al['green_max']:g}, amber ≤ {al['amber_max']:g}, "
              f"flood > {al['flood_threshold']:g}.",
              f"- Flood minutes (trailing {al['window_minutes']:g}-minute count above {al['flood_threshold']:g}): {al['flood_minutes']}",
              f"- Opening quiet window: {al['opening_quiet_minutes']:g} minutes from market open (risk.yaml).", ""]
        L += table(["Hour (IST)", "Critical", "Action", "Info"],
                   [[h, c["critical"], c["action"], c["info"]] for h, c in al["by_hour"].items()])
        L += [""] + table(["Tier", "Event type", "Count"], [[r["tier"], r["event_type"], r["count"]] for r in al["by_tier_and_event_type"]]) + [""]
    else:
        L += [f"_Not available: {al.get('reason') or 'no inbox in the study'}_", ""]
    ah = s.get("alert_history") or {}
    if ah.get("available"):
        st = ah["by_state"]
        L += [f"- Alerts {day} (alert history, R-101): {ah['count']} recorded (critical {ah['by_tier']['critical']}, action "
              f"{ah['by_tier']['action']}, info {ah['by_tier']['info']}); shown {st['shown']}, collapsed {st['collapsed']}, "
              f"capped {st['capped']}, acked {st['acked']}, snoozed {st['snoozed']}.", ""]
    else:
        L += [f"- Alerts (alert history, R-101): not available ({ah.get('reason') or 'no study database'}).", ""]

    at = s.get("alerts") or {}
    L += ["## Alerts (study, counts only)", ""]
    if at.get("available"):
        L += [f"> **{at['label']}** Source: {at['source']}.", "",
              f"Alerts {day}: {at['alerts_today']} — by tier: {kv(at['by_tier']) or 'none'}; by outcome / status: "
              f"{kv(at['by_outcome']) or 'none'}." + (f" Tiering unavailable: {at['tiering']}." if at.get("tiering") else ""), ""]
        L += table(["Tier", "Event type", "Count"], [[r["tier"], r["event_type"], r["count"]] for r in at["by_tier_and_type"]])
        L += ["", "Time of day (IST, 30-minute slots):", ""]
        L += table(["Slot"] + list(at["time_of_day_30min"]), [["alerts"] + list(at["time_of_day_30min"].values())])
        ak, co = at["acks"], at.get("collapsed")
        if ak.get("available"):
            L += ["", f"- Acknowledged: {ak['acked_alerts']} alert key(s); snoozed: {ak['snoozed_alerts']}; both: "
                      f"{ak['acked_and_snoozed']}; ack/snooze rows today {ak['rows_today']} ({kv(ak['by_action_source']) or 'none'}); "
                      f"keys matching an alert of the day: {ak['keys_matching_an_alert_of_the_day']}; acknowledged share of the "
                      f"day's alerts: {ak['ack_share_of_alerts'] if ak['ack_share_of_alerts'] is not None else '—'}.",
                  f"- Acknowledged by event type: {kv(ak['acked_by_event_type']) or 'none'}."]
        else:
            L += ["", f"- Acknowledge / snooze: not available ({ak.get('reason')})."]
        if co:
            L += [f"- Collapsed by the alert budget ({co['group_window_seconds']:g} s window): {co['visible_groups']} visible group(s), "
                  f"{co['rows_folded_into_a_group']} row(s) folded, {co['groups_with_repeats']} group(s) with repeats, "
                  f"largest group {co['largest_group']}."]
        ee = at["early_exit"]
        if ee.get("available"):
            L += [f"- Early-exit warnings (R-096) {day}: {ee['warnings_today']} on {ee['positions_warned']} position(s); by cause "
                  f"{kv(ee['by_cause']) or 'none'}; by severity {kv(ee['by_severity']) or 'none'}; merged with STOP_NEAR "
                  f"{ee['merged_with_stop_near']}."]
            oc = ee["outcomes"]
            if oc.get("available"):
                fa = oc["false_alarm_wilson95"]
                L += [f"- **False-alarm candidates** (warned position later hit a target): {oc['false_alarm_candidates_target_after_warning']} "
                      f"of {oc['resolved']} resolved position(s)"
                      + (f" = {oc['false_alarm_rate']:.0%} [Wilson 95% {fa[0]:.0%}-{fa[1]:.0%}]" if fa else "")
                      + f"; useful-warning candidates (stop after the warning): {oc['useful_warning_candidates_stop_after_warning']}; "
                      f"closed without target or stop: {oc['closed_without_target_or_stop']}; still open / no later event: "
                      f"{oc['still_open_or_no_later_event']}; not in the Tracker: {oc['position_not_in_tracker']}. "
                      "Candidates, not verdicts: a target after a warning does not prove the warning was wrong at the time."]
            else:
                L += [f"- Early-exit outcomes: {oc.get('reason')}."]
        else:
            L += [f"- Early-exit warnings: not available ({ee.get('reason')})."]
        L += ["", "Alert review (evening study step; answer in Findings): which event types dominated and were any of them "
                  "noise for a held position; did the 30-minute histogram show a burst (opening window, a single symbol); "
                  "were CRITICAL alerts acknowledged and how many ACTION alerts were snoozed; did any early-exit warning "
                  "precede a target (false-alarm candidate) and which cause; do the engine shadow outcomes below agree "
                  "with the alerts the user saw. Record a count and the section, never a rule change.", ""]
    else:
        L += [f"_Not available: {at.get('reason')}_", ""]

    pk = s.get("picks") or {}
    L += ["## Picks board (R-093)", ""]
    if pk.get("available"):
        L += [f"- Picks listed {pk['listed_picks']} of {pk['candidates']} candidates; triggered {pk['triggered']}; cap reached {pk['cap_reached']} (closed as: {kv(pk.get('cap_reached_outcomes') or {}) or 'none'}); expired {pk['expired']}; invalid {pk['invalid']}.",
              f"- Outcomes: {kv(pk['outcomes']) or 'none'}; mean R on the underlying (closed trades, n={pk['closed_with_r']}): {pk['mean_r_underlying']}.",
              f"- Re-ranks {pk['rescores']}, replacements {pk['replacements']}. UNPROVEN: a count of a few trades is not evidence.", ""]
    else:
        L += [f"_Not available: {pk.get('reason')}_", ""]

    eo = s.get("engine_outcomes") or {}
    L += ["## Signal engine shadow outcomes (T-300)", ""]
    if eo.get("available"):
        L += [f"> **{eo['label']}.** Observed signals only (nothing was sent as an idea); walk on the underlying, "
              "stop first on a tie, exit 14:30. Break-even rate = 1/(1+RR) before costs.", ""]
        rows = []
        for name, d in (("This session", eo["day"]), (f"Cumulative ({eo['sessions']} sessions)", eo["cumulative"])):
            def hr(x):
                ci = x["wilson95"]
                return "—" if x["rate"] is None else f"{x['rate']:.0%} [{ci[0]:.0%}-{ci[1]:.0%}] vs break-even {x['break_even_rate']:.0%}"
            rows.append([name, d["signals"], d["outcomes"], hr(d["hit_1r"]), hr(d["hit_1_5r"]), d["mean_r_1r_rule"],
                         d["mean_r_1_5r_rule"], d["mean_mae_r"], d["mean_mfe_r"]])
        L += table(["Scope", "Signals", "Outcomes", "Hit 1R (Wilson 95%)", "Hit 1.5R (Wilson 95%)", "Mean R (1R rule)",
                    "Mean R (1.5R rule)", "Mean MAE (R)", "Mean MFE (R)"], rows)
        L += ["", f"- First event this session: {kv(eo['day']['first_event']) or 'none'}; unresolved (no bars / still open): "
              f"{eo['day']['unresolved']}. A handful of outcomes is not evidence.", ""]
    else:
        L += [f"_Not available: {eo.get('reason')}_", ""]

    o, j = s["operations"], s["journal"]
    L += ["## Operations", ""]
    if o.get("available"):
        L += [f"Operations events {day} by service: " + ", ".join(f"{k} {n}" for k, n in o["events_today_by_service"].items()), "",
              "**Incidents (ERROR-level Operations events):**", ""]
        L += table(["Service", "Event", "Count", "First", "Last"],
                   [[i["service"], i["event"], i["count"], i["first"], i.get("last")] for i in o["incidents_today"]])
        L += ["", "- Batch-health alerts: " + (", ".join(f"{k} {n}" for k, n in o["batch_alerts_today"].items()) or "none"),
              "- backtest_fetch events: " + ("; ".join(" ".join(f"{k}={v}" for k, v in e.items())
                                                        for e in o["backtest_fetch_events_today"]) or "none")]
    L += ["- Batch state at export: " + ("; ".join(f"{k} {v['session']} {v['status']}" for k, v in f["batch_jobs"].items()) or "none")]
    L += ["- Watchdog incident files: " + (str(len(f["incident_files"])) if f["incident_files"] else "none")]
    L += [f"  - `{i['file']}` — {i['summary']}" for i in f["incident_files"]]
    vr = f["verify_reports"]
    L += [f"- Verify reports of the day: {vr['count']} ({kv(vr['by_result'])})"
          + (f"; last `{vr['last']['file']}` {vr['last']['result']} with {vr['last']['readiness_warnings']} readiness "
             f"warning(s)" if vr["last"] else "")
          + (f"; not passed: {', '.join(vr['not_passed'])}" if vr["not_passed"] else ""), ""]
    if j.get("available"):
        L += [f"**Service journal** ({j['lines']} lines): stops and crashes per unit (systemd lines):", ""]
        L += table(["Unit", "Stopped cleanly", "Failed", "Non-zero exit", "Auto-restart", "SIGKILL lines"],
                   [[u, c.get("deactivated", 0), c.get("failed", 0), c.get("exit_nonzero", 0),
                     c.get("auto_restart", 0), c.get("sigkill", 0)] for u, c in j["units"].items()])
        L += ["", "Starts (systemd `Started <description>`): " + kv(j.get("starts_by_description"))]
        L += ["", f"Distinct error first-lines: {j['distinct_errors']} (top {len(j['errors'])}, digits masked as #):", ""]
        L += table(["Count", "First line"], [[e["count"], "`" + e["first_line"].replace("|", "/").replace("`", "'") + "`"]
                                             for e in j["errors"]])
        L += [""]
    else:
        L += ["_No journal in the study._", ""]
    L += ["## Findings", "", "_To be written by the reviewer from the numbers above (evidence paths inside the study, "
          "not the data)._", ""]
    # T-293 reporting baseline: appended last on purpose; the text comes from replay_lab/baseline.py via the scoreboard
    L += ["## Reporting baseline", "",
          "A T1 / accuracy figure is only meaningful next to its sample size, what no skill would score on the same "
          "stop/target geometry and the break-even rate after costs. Below the minimum n the rate is withheld. "
          "Reporting only: no rule or threshold is derived from this.", ""]
    if sb.get("ran"):
        for r in sb["rows"]:
            b = r.get("baseline")
            L.append(f"- {r['system']}: " + (b["text"] if b else "no labelled trades, nothing to report"))
    else:
        L.append("- Not measured: the scoreboard did not run, so no accuracy figure is reported.")
    L += [""]
    return "\n".join(L)


# ── main ─────────────────────────────────────────────────────────────────────
# ── leading metrics (PMO L1-L12, T-484) ───────────────────────────────────────
# Targets are the PMO review's proposals (docs/reviews/2026-10/07-product-pmo.md); the user has not accepted them yet
# (D-13), so every target is printed as "proposed (D-13 pending)". A metric that this study cannot measure says so.
TARGET_NOTE = "proposed (D-13 pending)"
IDEA_CATEGORIES = {"OPTION_IDEA", "STOCK_IDEA", "INDEX_PLAN", "TRADE"}
ASGI_ERROR = "Exception in ASGI application"
SNAPSHOT_MISS_TOLERANCE = 4                 # PMO proposal ">= 371 of 375": at most 4 missed minutes (D-13 pending)


def _snapshot_minutes(study: Path, day: str) -> dict:
    dbs = sorted((study / "db").glob("snapshots*.db")) if (study / "db").is_dir() else []
    if os.getenv("SESSION_SNAPSHOTS_DB"):
        dbs.append(Path(os.environ["SESSION_SNAPSHOTS_DB"]))
    for db in dbs:
        conn = ro(db)
        if conn is None or "chain_snapshots" not in tables(conn):
            if conn is not None:
                conn.close()
            continue
        try:
            minutes = {str(r[0])[11:16] for r in conn.execute(
                "SELECT DISTINCT substr(captured_at, 1, 16) FROM chain_snapshots WHERE captured_at LIKE ?", (day + "%",))}
        finally:
            conn.close()
        session = fo_session(day)   # T-906: option-chain snapshots run for the F&O session (to 15:40 in the CAS era)
        if session is None:
            return {"value": None, "note": f"not measured: the session schedule has no F&O session for {day}"}
        inside = sum(1 for hm in minutes if session[0] <= hm < session[1])
        of = (int(session[1][:2]) * 60 + int(session[1][3:])) - (int(session[0][:2]) * 60 + int(session[0][3:]))
        return {"value": inside, "of": of, "window": f"{session[0]}-{session[1]}", "source": db.name}
    return {"value": None, "note": "not measured: no option-chain snapshot database in the study"}


def leading_section(s: dict, study: Path, day: str) -> dict:
    """L2, L3, L4, L5, L6, L8 from the study (counts only). Each entry: value, target, met (True/False/None)."""
    out: dict = {"targets": TARGET_NOTE}
    incidents = (s.get("files") or {}).get("incident_files") or []
    forced = sum(1 for i in incidents if "-freeze-force-" in str(i.get("file")))
    out["L2_deploys_in_freeze"] = {"value": forced, "target": "0", "met": forced == 0,
                                   "source": "freeze-force incident files (mm_policy.record_forced)"}
    journal = study / "logs" / "journal.txt"
    if journal.is_file():
        n = 0
        with open(journal, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if ASGI_ERROR in line:
                    n += 1
        out["L3_unhandled_exceptions"] = {"value": n, "target": "0 (alarm at > 5)", "met": n == 0,
                                          "alarm": n > 5, "source": "journal"}
    else:
        out["L3_unhandled_exceptions"] = {"value": None, "target": "0 (alarm at > 5)", "met": None,
                                          "note": "not measured: no journal in the study"}
    snap = _snapshot_minutes(study, day)
    need = snap["of"] - SNAPSHOT_MISS_TOLERANCE if snap.get("of") else None
    out["L4_snapshot_minutes"] = {**snap, "target": f">= {need} of {snap['of']}" if need else "every session minute",
                                  "met": None if snap.get("value") is None else snap["value"] >= need}
    jobs = (s.get("files") or {}).get("batch_jobs") or {}
    if jobs:
        ok = sum(1 for j in jobs.values() if j.get("session") == day and str(j.get("status")).upper() == "SUCCESS")
        out["L5_batch_same_session"] = {"value": ok, "of": len(jobs), "target": "all jobs SUCCESS for this session",
                                        "met": ok == len(jobs)}
    else:
        out["L5_batch_same_session"] = {"value": None, "target": "all jobs SUCCESS for this session", "met": None,
                                        "note": "not measured: no batch state in the study"}
    sb = s.get("scoreboard") or {}
    row = next((r for r in sb.get("rows") or [] if r.get("system") == "MIA all"), None)
    if sb.get("ran") and row and row.get("entered"):
        pct = round(100.0 * (row.get("labelled") or 0) / row["entered"], 1)
        out["L6_ideas_labelled"] = {"value": row.get("labelled") or 0, "of": row["entered"], "percent": pct,
                                    "target": ">= 95 %", "met": pct >= 95}
    else:
        out["L6_ideas_labelled"] = {"value": None, "target": ">= 95 %", "met": None,
                                    "note": "not measured: " + (sb.get("reason") or "no entered ideas or no scoreboard")}
    inbox = s.get("inbox") or {}
    if inbox.get("available"):
        today = inbox.get("by_category_status_today") or {}
        non_idea = {c: sum(v.values()) if isinstance(v, dict) else int(v or 0)
                    for c, v in today.items() if c not in IDEA_CATEGORIES}
        n = sum(non_idea.values())
        out["L8_non_idea_queue_rows"] = {"value": n, "by_category": non_idea, "target": "0", "met": n == 0}
    else:
        out["L8_non_idea_queue_rows"] = {"value": None, "target": "0", "met": None,
                                         "note": "not measured: no approval inbox in the study"}
    return out


def render_leading(lm: dict | None) -> list[str]:
    if not lm:
        return []
    names = {"L2_deploys_in_freeze": "L2 Deploys inside the freeze window",
             "L3_unhandled_exceptions": "L3 Unhandled server errors (Exception in ASGI application)",
             "L4_snapshot_minutes": "L4 Option-chain snapshot minutes recorded",
             "L5_batch_same_session": "L5 After-close batch jobs SUCCESS for this session",
             "L6_ideas_labelled": "L6 Entered ideas with an outcome label",
             "L8_non_idea_queue_rows": "L8 Non-idea rows in the approval queue"}
    rows = []
    for key, title in names.items():
        m = lm.get(key) or {}
        if m.get("value") is None:
            value = m.get("note") or "not measured"
        else:
            value = str(m["value"]) + (f" of {m['of']}" if m.get("of") is not None else "") \
                + (f" ({m['percent']} %)" if m.get("percent") is not None else "")
        met = {True: "met", False: "MISSED", None: "-"}[m.get("met")]
        if m.get("alarm"):
            met = "MISSED (ALARM)"
        rows.append([title, value, f"{m.get('target', '?')} — {TARGET_NOTE}", met])
    return ["## Leading metrics (PMO L1-L12, T-484)", "",
            f"Targets are {TARGET_NOTE}: proposals from the PMO review, not accepted yet.", ""] \
        + table(["Metric", "This session", "Target", "Result"], rows) + [""]


def labels_missing(sb: dict) -> bool:
    """T-251: True while outcome labels (scoreboard) are absent or unmeasured, so the published report cannot be
    mistaken for a measured one. The 08:00 rerun of the study task republishes when this is true."""
    if not sb.get("ran"):
        return True
    return bool(sb.get("note")) or (sb.get("entered_mia_trades", 0) > 0 and not any((r.get("labelled") or 0) for r in sb["rows"]))


def build(study: Path, live: bool, scoreboard: bool) -> dict:
    manifest = loads((study / "manifest.json").read_text(encoding="utf-8"))
    day = str(manifest.get("session_date") or "")
    date.fromisoformat(day)
    orch = ro(study / "db" / "orchestrator.sqlite3")
    tracker = ro(study / "db" / "tracker.sqlite3")
    # T-567: bundles made after the move carry the telemetry in their own file; older bundles have it in orch.
    ops = ro(study / "db" / "orchestrator-observability.sqlite3")
    try:
        scrub = Scrubber(personal_terms(orch, tracker))
        ideas, gate, families = ideas_section(orch, day)
        summary = {
            "format": "marketmind-session-report/1", "study": study.name, "session_date": day,
            "generated_at": datetime.now(IST).isoformat(timespec="seconds"),
            "manifest": {k: manifest.get(k) for k in ("hostname", "session_date", "git_commit", "created_at",
                                                      "journal", "missing")},
            "inbox": inbox_section(orch, day, families), "ideas": ideas, "backtest_gate": gate,
            "personal": personal_section(tracker, day), "alert_load": alert_load_section(orch, day),
            "alert_history": alert_history_section(orch, day),
            "operations": operations_section(ops if "operational_events" in tables(ops) else orch, day),
            "provenance": provenance_section(orch, day),
            "picks": picks_section(orch, day),
            "engine_outcomes": engine_outcomes_section(study, day, live),
            "journal": journal_section(study / "logs" / "journal.txt", scrub),
            "files": files_section(study, day, scrub),
        }
    finally:
        for c in (orch, tracker, ops):
            if c is not None:
                c.close()
    summary["scoreboard"] = scoreboard_section(study, day) if scoreboard else {"ran": False, "reason": "--no-scoreboard"}
    summary["live"] = live_section(scrub) if live else None
    summary["labels_missing"] = labels_missing(summary["scoreboard"])
    summary["leading_metrics"] = leading_section(summary, study, day)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(prog="marketmind session report", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("study", nargs="?", default="latest", help="study folder, study name (<host>-<date>) or latest")
    ap.add_argument("--out", help="output folder (default <study>/report)")
    ap.add_argument("--live", dest="live", action="store_true", default=None,
                    help="force the live read-only extras of this machine")
    ap.add_argument("--no-live", dest="live", action="store_false")
    ap.add_argument("--no-scoreboard", action="store_true")
    args = ap.parse_args()
    study = resolve_study(args.study)
    manifest = loads((study / "manifest.json").read_text(encoding="utf-8"))
    live = args.live
    if live is None:
        env = os.getenv("SESSION_LIVE")
        live = env == "1" if env in ("0", "1") else manifest.get("hostname") == socket.gethostname()
    summary = build(study, live, not args.no_scoreboard)
    assert_private(summary)
    text = render(summary)
    out = Path(args.out).expanduser() if args.out else study / "report"
    out.mkdir(parents=True, exist_ok=True)
    (out / "REPORT.md").write_text(text, encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
    for p in (out / "REPORT.md", out / "summary.json"):
        os.chmod(p, 0o644)
    print(f"Wrote {out / 'REPORT.md'} and summary.json for {study.name} "
          f"(live extras: {'yes' if live else 'no'}; scoreboard: {'ran' if summary['scoreboard'].get('ran') else 'not run'}).")
    print(f"STUDY={study.name}")
    print(f"OUT={out}")


if __name__ == "__main__":
    main()
