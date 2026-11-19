"""T-1661 part B (owner 24 Oct 2026: "capture slowness automatically"): the dev-time perf capture run by the host watchdog.

Owner 24 Oct: "keep these checks till we are developing ... i dont want unnecessary things left around without cleanup".
So everything here runs only while deploy/ops.conf PERF_CAPTURE_ENABLED=1 (missing = off), lives in this one file plus
scripts/perf-probe.sh, and its folder stays small: the probe itself keeps the newest PERF_PROBE_KEEP files (the watchdog
never deletes anything). Retiring it is one delete (docs/OPERATIONS.md "Retire the dev perf probe").

Each watchdog run (watchdog.run -> perf_step), standard library only:
1. Start the probe (scripts/perf-probe.sh in WSL, detached; the watchdog never waits for it) when
   PERF_PROBE_EVERY_MINUTES passed since the last start. Not during a deploy (maintenance flag) or a dry run. The probe
   is light (one browser, pages in turn, read-only), so it runs in session and off-market alike.
2. Read a NEW latest.json once: a page, page read or key API read (perf-budget.json apiReads, timed directly) over
   budget in 2 probes in a row -> one board ticket.
3. GET /api/ideas/operations/slow (part A, when it exists: a 404 is "not built yet"): a page, read
   or server-side API row (kind api: service + route) over budget for 15 minutes -> the same ticket.
4. Tickets: one per stable key ("[perf] /option-chain settled", "[perf] read atm-signals",
   "[perf] api market-data /api/market/option-chain/{symbol}"), found by title on the
   board (docs/board.json, read only), created with `python -X utf8 scripts/tasks.py add --owner Claude ...`, later
   numbers appended with `tasks.py update --note` (at most every NOTE_EVERY_S per key), and one "recovered" note after
   RECOVERED_AFTER_S within budget. Never closed here: the lead closes after a live check. The board files this
   changes (docs/board.json, docs/BOARD.md) are left uncommitted for the lead.
State: <watchdog state>/perf-capture.json (streaks, last start, ticket notes).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
STATE_FILE = "perf-capture.json"
STREAK_TO_TICKET = 2              # over budget in 2 probes in a row
SLOW_ROUTE_OVER_S = 15 * 60       # part A's route: over budget for 15 minutes
SLOW_ROUTE_EVERY_S = 300          # read part A's route at most every 5 minutes
NOTE_EVERY_S = 2 * 3600           # newer numbers go on the ticket at most every 2 hours per key
RECOVERED_AFTER_S = 24 * 3600     # within budget for 24 h -> one "recovered" note
SLOW_PATH = "/api/ideas/operations/slow"


def enabled(conf: dict) -> bool:
    return str(conf.get("PERF_CAPTURE_ENABLED", "0")).strip().lower() in ("1", "true", "yes", "on")


def _num(conf: dict, key: str, default: int) -> int:
    try:
        return max(1, int(str(conf.get(key, default)).strip()))
    except ValueError:
        return default


def _read_json(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return body if isinstance(body, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _ts(raw) -> float | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def wsl_path(path: Path) -> str:
    """D:\\MarketMind -> /mnt/d/MarketMind (the checkout seen from WSL)."""
    text = str(path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", text)
    return f"/mnt/{m.group(1).lower()}/{m.group(2)}" if m else text


def launch_probe(root: Path, log: Path) -> str:
    """Start scripts/perf-probe.sh in WSL through scripts/wsl-run.sh (COMMANDS.md known problem 9), detached; output
    to <probe dir>/probe.log (overwritten each run). Windows host only."""
    if os.name != "nt":
        return "skipped: the probe is started from the Windows host"
    w = wsl_path(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    # owner, 16 Nov 2026 ("one WSL ... terminal keeps popping up"): a detached start gave wsl.exe NO console, so the
    # System32 wsl.exe stub's child (C:\Program Files\WSL\wsl.exe) opened a new, visible one every probe (30 min).
    # CREATE_NO_WINDOW gives it a hidden console that its children share; the new group still outlives the watchdog run.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(log, "wb") as out:
        subprocess.Popen(["wsl.exe", "-d", "Ubuntu-22.04", "-u", "root", "--", "env", "MM_KEEP_CACHE=1", "bash",
                          f"{w}/scripts/wsl-run.sh", f"{w}/scripts/perf-probe.sh"],
                         stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
    return "started"


def read_slow(port: int, timeout: float = 3.0) -> dict | None:
    """Part A's GET /api/ideas/operations/slow from the web app's port; None when it does not answer or does not exist yet."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{SLOW_PATH}", timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return body if isinstance(body, (dict, list)) else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _first(row: dict, *keys):
    for k in keys:
        if row.get(k) is not None:
            return row[k]
    return None


def _slow_items(body) -> list:
    return body if isinstance(body, list) else next(
        (body[k] for k in ("items", "rows", "slow") if isinstance(body, dict) and isinstance(body.get(k), list)), [])


def over_day_keys(body) -> set[str]:
    """T-4147 (19 Nov triage: 'Recovered: within budget for 24 h' was written while System > Slow pages still listed the key
    over budget for the day): the keys of part A's rows that are over budget in the recent window OR over the day
    (``over_recent`` / ``over_day``, the p95 rule of shared.observability.page_timing), however long (the 15 minutes of
    ``slow_rows`` only start a ticket). A key listed here is not within budget: its recovery clock restarts."""
    out = set()
    for row in _slow_items(body):
        if not isinstance(row, dict) or not (row.get("over_day") or row.get("over_recent")):
            continue
        kind = str(row.get("kind", "read")).lower()
        kind = kind if kind in ("page", "api") else "read"
        name = f"{row['service']} {row['route']}" if kind == "api" and row.get("service") and row.get("route") \
            else _first(row, "name", "page", "read")
        if name:
            out.add({"page": f"[perf] {name} settled", "api": f"[perf] api {name}"}.get(kind, f"[perf] read {name}"))
    return out


def slow_rows(body, now: float) -> list[dict]:
    """Rows of part A's route over budget for SLOW_ROUTE_OVER_S, as probe-style over rows. Accepted row fields: kind
    (page | read | api), name (or page / read; for api: service + route), ms (or p95_ms / latest_ms), budget_ms (or
    budgetMs), and over_since (ISO) or over_s (seconds over budget). Keys match the probe's: "[perf] <page> settled",
    "[perf] read <name>", "[perf] api <service> <route>"."""
    out = []
    for row in _slow_items(body):
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind", "read")).lower()
        kind = kind if kind in ("page", "api") else "read"
        if kind == "api" and row.get("service") and row.get("route"):
            name = f"{row['service']} {row['route']}"
        else:
            name = _first(row, "name", "page", "read")
        since = _ts(_first(row, "over_since", "overSince")) if _first(row, "over_since", "overSince") else None
        over_s = (now - since) if since is not None else _first(row, "over_s", "overS")
        if not name or not isinstance(over_s, (int, float)) or over_s < SLOW_ROUTE_OVER_S:
            continue
        key = {"page": f"[perf] {name} settled", "api": f"[perf] api {name}"}.get(kind, f"[perf] read {name}")
        out.append({"key": key, "kind": kind, "name": name,
                    "ms": _first(row, "ms", "p95_ms", "latest_ms"), "budgetMs": _first(row, "budget_ms", "budgetMs"),
                    "source": f"in-app timing, over budget for {int(over_s // 60)} min"})
    return out


# ---------------------------------------------------------------------------------------------------- the board

def _board_tickets():
    """scripts/board_tickets.py by path (T-2123: the one ticket helper, shared with the nightly full-suite report)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mm_board_tickets", Path(__file__).resolve().parents[2] / "scripts" / "board_tickets.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_BT = _board_tickets()
open_ticket, run_tasks = _BT.open_ticket, _BT.run_tasks


def _what(row: dict) -> str:
    return {"page": f"page {row['name']} settled", "api": f"API read {row['name']}"}.get(row["kind"], f"data read {row['name']}")


def _figures(row: dict) -> str:
    ms, budget = row.get("ms"), row.get("budgetMs")
    return f"{ms} ms against its budget {budget} ms" if budget is not None else f"{ms} ms"


def ticket_step(root: Path, row: dict, state: dict, now: float, tasks=run_tasks) -> str:
    """One over-budget key: create its ticket, or add the latest numbers to it (rate limited). Returns what happened."""
    key = row["key"]
    mine = state.setdefault("tickets", {}).setdefault(key, {})
    mine["last_over_at"] = _iso(now)
    was_recovered = mine.pop("recovered_noted", None)
    day = datetime.fromtimestamp(now, IST).strftime("%d %b %H:%M IST")
    tid = open_ticket(root, key)
    if tid is None:
        details = (f"Auto-created by the host watchdog's dev perf capture: {_what(row)} {_figures(row)} "
                   f"({row.get('source', 'perf probe, 2 probes in a row')}, {day}; local-data/perf-probe/latest.json). "
                   "Find the root cause; the lead closes this after a live check.")
        code, out = tasks(root, ["add", "--owner", "Claude", "--title", f"P2 · {key} over budget", "--details", details])
        m = re.search(r"added ((?:T)-\d+)", out)
        if code != 0 or not m:
            mine["error"] = out[-300:]
            return f"add failed: {out[-200:]}"
        mine.update(id=m.group(1), last_note_at=_iso(now))
        mine.pop("error", None)
        return f"created {m.group(1)}"
    last = _ts(mine.get("last_note_at")) if mine.get("id") == tid else None
    if not was_recovered and last is not None and now - last < NOTE_EVERY_S:
        mine["id"] = tid
        return f"{tid} noted recently"
    lead = "Over budget again" if was_recovered else "Still over budget"
    code, out = tasks(root, ["update", tid, "--note", f"{lead} {day}: {_figures(row)} ({row.get('source', 'perf probe')})."])
    if code != 0:
        mine["error"] = out[-300:]
        return f"update failed: {out[-200:]}"
    mine.update(id=tid, last_note_at=_iso(now))
    mine.pop("error", None)
    return f"updated {tid}"


def recovery_step(root: Path, state: dict, now: float, tasks=run_tasks) -> list[str]:
    """A ticketed key within budget for RECOVERED_AFTER_S gets one 'recovered' note (never closed here)."""
    done = []
    evaluated = _ts(state.get("last_evaluated_at"))   # a probe must have measured it within budget, not just time passing
    for key, mine in (state.get("tickets") or {}).items():
        last = _ts(mine.get("last_over_at"))
        if mine.get("recovered_noted") or last is None or now - last < RECOVERED_AFTER_S                 or evaluated is None or evaluated - last < RECOVERED_AFTER_S:
            continue
        tid = open_ticket(root, key)
        if tid is None:      # closed by the lead (or never created): nothing to note, forget the key
            mine["recovered_noted"] = _iso(now)
            continue
        day = datetime.fromtimestamp(last, IST).strftime("%d %b %H:%M IST")
        code, out = tasks(root, ["update", tid, "--note", f"Recovered: within budget for 24 h (last over budget {day}); "
                                 "not closed automatically, the lead closes after a live check."])
        if code == 0:
            mine["recovered_noted"] = _iso(now)
            done.append(f"recovered {tid}")
        else:
            mine["error"] = out[-300:]
    return done


# ---------------------------------------------------------------------------------------------------- auto-close (T-3743)
# T-3743 (owner 7 Nov "make everything automatic"; roadmap Phase 0-1): a perf ticket closes by itself after
# PERF_AUTOCLOSE_SESSIONS session days in a row within budget. A "session day" is a day in which at least
# PERF_AUTOCLOSE_MIN_PROBES probes (or slow-list reads) ran INSIDE the session as the one session owner sees it
# (``in_session`` is the watchdog's freeze_now(...)["held"]: shared.session through scripts/mm_policy.py, never a clock rule
# here); a day with the key over budget in any of them is not clean. The newest days must all be after the key's last
# over-budget time. UNCALIBRATED first values (5 is the ticket's own number; 3 probes = about 1.5 h of session at the
# 30-minute probe), set in deploy/ops.conf (0 sessions = off). Standard library only.
SESSION_KEEP_DAYS = 21


def record_session(state: dict, at: float, *, in_session: bool, probed: bool, over_keys: set[str]) -> None:
    """Count one measurement (a probe, or a slow-list read) of the session day ``at`` falls on; nothing outside the session."""
    if not in_session:
        return
    day = datetime.fromtimestamp(at, IST).date().isoformat()
    days = state.setdefault("session_days", {})
    row = days.setdefault(day, {"probes": 0, "over_keys": []})
    row["probes"] += int(probed)
    row["over_keys"] = sorted(set(row["over_keys"]) | set(over_keys))
    for old in sorted(days)[:-SESSION_KEEP_DAYS]:
        days.pop(old)


def clean_days(state: dict, key: str, need: int, min_probes: int) -> list[str]:
    """The newest ``need`` session days (oldest first) that are enough to close ``key``, else []: each has at least
    ``min_probes`` measurements, none over budget for the key, and each is later than the key's last over-budget day;
    an unmeasured or too thinly measured day between them breaks the run (they must be the newest session days)."""
    last_over = _ts((state.get("tickets") or {}).get(key, {}).get("last_over_at"))
    since = datetime.fromtimestamp(last_over, IST).date().isoformat() if last_over is not None else ""
    days = [(d, r) for d, r in sorted((state.get("session_days") or {}).items()) if r.get("probes", 0) >= min_probes]
    newest = days[-need:]
    if len(newest) < need or any(key in r.get("over_keys", []) or d <= since for d, r in newest):
        return []
    return [d for d, _ in newest]


def autoclose_step(root: Path, state: dict, now: float, conf: dict, tasks=run_tasks) -> list[str]:
    """Close each ticketed key that has been within budget for PERF_AUTOCLOSE_SESSIONS clean session days. The close
    note names the days and where the numbers are. A ticket the lead already closed is only forgotten."""
    try:
        need = int(str(conf.get("PERF_AUTOCLOSE_SESSIONS", 5)).strip())
    except ValueError:
        need = 5
    if need <= 0:
        return []
    min_probes = _num(conf, "PERF_AUTOCLOSE_MIN_PROBES", 3)
    done = []
    for key, mine in list((state.get("tickets") or {}).items()):
        days = clean_days(state, key, need, min_probes)
        if not days:
            continue
        tid = open_ticket(root, key)
        if tid is None:
            state["tickets"].pop(key, None)
            continue
        note = (f"Auto-closed {datetime.fromtimestamp(now, IST):%d %b %H:%M} IST: within budget in each of the last {need} "
                f"session days ({', '.join(days)}; at least {min_probes} probes each, inside the session, "
                "local-data/perf-probe/ and the watchdog's perf-capture.json). A later over-budget reading files it again.")
        code, out = tasks(root, ["update", tid, "--status", "DONE", "--note", note])
        if code == 0:
            state["tickets"].pop(key, None)
            done.append(f"closed {tid}")
        else:
            mine["error"] = out[-300:]
    return done


# ---------------------------------------------------------------------------------------------------- one run

def perf_step(conf: dict, state_dir: Path, probe_dir: Path, root: Path, now: float, *, dry_run: bool, paused: bool | str,
              port: int, launch=launch_probe, slow_reader=read_slow, tasks=run_tasks, in_session=None) -> dict:
    """One watchdog run's perf capture. Never raises for a missing file; returns a short summary for the report."""
    if not enabled(conf):
        return {"enabled": False}
    note = {"enabled": True, "tickets": []}
    state_file = state_dir / STATE_FILE
    state = _read_json(state_file)
    every = 60 * _num(conf, "PERF_PROBE_EVERY_MINUTES", 30)
    started = _ts(state.get("last_started_at"))
    if dry_run or paused:
        # 11 Nov 2026: Docker was down for 5 h and every run said "a deploy is running": the caller names why
        note["probe"] = "skipped: dry run" if dry_run else (
            f"skipped: {paused}" if isinstance(paused, str) else "skipped: a deploy is running (maintenance flag)")
    elif started is not None and now - started < every:
        note["probe"] = f"next in {int((every - (now - started)) // 60)} min"
    else:
        try:
            note["probe"] = launch(root, probe_dir / "probe.log")
        except OSError as exc:
            note["probe"] = f"start failed: {type(exc).__name__}"
        state["last_started_at"] = _iso(now)
    if dry_run:
        return note
    over: list[dict] = []
    seen_over: set[str] = set()      # T-3743: every key over budget in this run's measurements, streak or not
    measured = probed = False
    latest = _read_json(probe_dir / "latest.json")
    if latest.get("at") and latest.get("at") != state.get("last_evaluated_at") and not latest.get("error"):
        state["last_evaluated_at"] = latest["at"]
        streaks = state.get("streaks") or {}
        rows = {r["key"]: r for r in latest.get("over") or [] if isinstance(r, dict) and r.get("key")}
        seen_over |= set(rows)
        measured = probed = bool(latest.get("results"))   # a probe that measured nothing proves nothing
        state["streaks"] = {k: int(streaks.get(k, 0)) + 1 for k in rows}   # a key within budget starts again at 0
        for k in rows:   # any over-budget probe restarts a ticketed key's 24 h recovery clock
            if k in (state.get("tickets") or {}):
                state["tickets"][k]["last_over_at"] = _iso(now)
        over += [{**r, "source": "perf probe, over budget in 2 probes in a row"}
                 for k, r in rows.items() if state["streaks"][k] >= STREAK_TO_TICKET]
    slow_at = _ts(state.get("slow_read_at"))
    if slow_at is None or now - slow_at >= SLOW_ROUTE_EVERY_S:
        state["slow_read_at"] = _iso(now)
        body = slow_reader(port)
        if body is not None:
            for k in over_day_keys(body):   # T-4147: over budget for the day is not 'within budget': restart its 24 h clock
                if k in (state.get("tickets") or {}):
                    state["tickets"][k]["last_over_at"] = _iso(now)
            seen = {r["key"] for r in over}
            slow = slow_rows(body, now)
            seen_over |= {r["key"] for r in slow}
            measured = True
            over += [r for r in slow if r["key"] not in seen]
    for row in over:
        note["tickets"].append(f"{row['key']}: {ticket_step(root, row, state, now, tasks)}")
    note["tickets"] += recovery_step(root, state, now, tasks)
    if in_session is not None and measured:   # T-3743: the session days within budget, and the close after enough of them
        try:
            record_session(state, now, in_session=bool(in_session(datetime.fromtimestamp(now, timezone.utc))),
                           probed=probed, over_keys=seen_over)
        except Exception as exc:   # noqa: BLE001 - an unreadable session reader only means: no close counted
            note["session_count"] = f"not counted: {type(exc).__name__}"
        note["tickets"] += autoclose_step(root, state, now, conf, tasks)
    _write_atomic(state_file, state)
    return note
