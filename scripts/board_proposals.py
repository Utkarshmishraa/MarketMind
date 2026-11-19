#!/usr/bin/env python3
"""T-3743 (the lead's manual steps, automated): the DONE-proposal list from recorded live-check evidence, and the one
command that applies what the lead confirms.

Owner rule (CLAUDE.md): a ticket moves to DONE only after a recorded live check on the live app, and only when the
commit it names is in the live build. The evidence already lands in local-data/live-checks/ as files:

  * YYYY-MM-DD.jsonl     the in-session runner's rows (scripts/live_checks.py): {"ticket", "result", "detail", "day",
                         "time_ist"}, result PASS / FAIL / WAIT (it closes a deployed PASS itself with --record);
  * *-checks.jsonl       a hand-made sweep's rows: {"id", "result", "evidence"}, result PASS / FAIL / NOT-SEEN, the day
                         from the file name (YYYY-MM-DD-...).

``propose`` reads both and the board (the task database through scripts/tasks.py) and sorts every ticket that has
evidence into:

  READY      the newest evidence is PASS, the ticket is IN REVIEW and its commit (the last SHA in its status) is in the
             live build of every app service: listed with the exact `tasks.py update ... --status DONE --note ...`;
  NOT LIVE   a PASS the live build does not contain yet (deploy first), or a ticket with no commit on it;
  FAILED     the newest evidence is FAIL: the lead decides to reopen or fix; never closed here;
  OTHER      a PASS on a ticket that is not IN REVIEW (nothing to move), or the newest evidence is a WAIT / NOT-SEEN.

    python scripts/board_proposals.py propose [--day YYYY-MM-DD] [--since-days N]   write local-data/live-checks/done-proposals.md
    python scripts/board_proposals.py apply --confirm [T-1234 ...]                  move READY tickets to DONE (all, or those named)

``apply`` changes the board only with --confirm and only READY tickets (a named ticket that is not READY is refused);
the write is `tasks.py update` itself, so docs/board.json + docs/BOARD.md change as for any ticket write, uncommitted for
the lead. Never touches the live app (no network). Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIVE_DIR = Path("local-data") / "live-checks"
SMOKE_DIR = Path("local-data") / "deploy-smoke"
OUT_NAME = "done-proposals.md"
IST = timezone(timedelta(hours=5, minutes=30))
DAY_IN_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})")
RESULTS = ("PASS", "FAIL", "WAIT", "NOT-SEEN")


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _live_checks():
    return _load("live_checks_proposals", "scripts/live_checks.py")


def _tasks():
    return _load("tasks_proposals", "scripts/tasks.py")


def read_evidence(live_dir: Path, since: date, today: date) -> list[dict]:
    """Normalised evidence rows {"ticket", "result", "day", "time", "text", "source"} of every *.jsonl file of the folder
    that is not older than ``since`` (a row's own "day", else the file name's date). Unreadable lines and unknown
    results are left out; the order is the files' order, oldest first (a later row is newer)."""
    out: list[dict] = []
    for path in sorted(Path(live_dir).glob("*.jsonl")):
        named = DAY_IN_NAME.match(path.name)
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            ticket = str(row.get("ticket") or row.get("id") or "")
            result = str(row.get("result") or "").upper()
            day = str(row.get("day") or (named.group(1) if named else ""))
            if not re.fullmatch(r"T-\d+", ticket) or result not in RESULTS or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                continue
            if not since <= date.fromisoformat(day) <= today:
                continue
            text = str(row.get("evidence") or row.get("detail") or row.get("value") or "").strip()
            out.append({"ticket": ticket, "result": result, "day": day, "time": str(row.get("time_ist") or ""),
                        "text": text, "source": f"{path.name}:{number}"})
    return out


def newest_by_ticket(rows: list[dict]) -> dict[str, dict]:
    """The newest row of each ticket by (day, time, file order). The newest row wins, whatever it says: a FAIL after a PASS
    is a FAIL, and a WAIT after a PASS is not proof (the runner writes a WAIT only while it cannot judge)."""
    best: dict[str, tuple[tuple, dict]] = {}
    for order, row in enumerate(rows):
        key = (row["day"], row["time"], order)
        if row["ticket"] not in best or key >= best[row["ticket"]][0]:
            best[row["ticket"]] = (key, row)
    return {t: r for t, (_, r) in best.items()}


def evidence_note(row: dict, deploy_note: str) -> str:
    """The note `apply` appends (the live-check runner's wording: 'Live check <day> (<how>): <evidence>')."""
    day = date.fromisoformat(row["day"])
    how = "AUTO" if re.match(r"^\d{4}-\d{2}-\d{2}\.jsonl:", row["source"]) else "MANUAL"
    text = " ".join(row["text"].split())[:400] or "PASS"
    return f"Live check {day.day} {day:%b} (board_proposals.py, {how} {row['source']}): {text}; {deploy_note}"


def propose(items: list[dict], newest: dict[str, dict], build: dict[str, str], *, state_of, deployed, contains) -> dict:
    """{"ready": [...], "not_live": [...], "failed": [...], "other": [...]}; each entry {id, title, row, why, note?}."""
    out: dict[str, list] = {"ready": [], "not_live": [], "failed": [], "other": []}
    by_id = {it["id"]: it for it in items}
    for ticket, row in sorted(newest.items()):
        item = by_id.get(ticket)
        if item is None:
            continue
        entry = {"id": ticket, "title": item.get("title", ""), "row": row, "state": state_of(item), "why": ""}
        if row["result"] == "FAIL":
            entry["why"] = f"the newest check FAILED ({row['source']})"
            out["failed"].append(entry)
        elif row["result"] != "PASS":
            entry["why"] = f"the newest check says {row['result']}: not proof yet"
            out["other"].append(entry)
        elif entry["state"] != "IN REVIEW":
            entry["why"] = f"the ticket is {entry['state'] or 'not IN REVIEW'}: nothing to move"
            out["other"].append(entry)
        else:
            ok, why = deployed(item, {}, build, contains)
            entry["why"] = why
            if ok:
                entry["note"] = evidence_note(row, why)
                out["ready"].append(entry)
            else:
                out["not_live"].append(entry)
    return out


def render(result: dict, today: date, build: dict[str, str]) -> str:
    live = ", ".join(f"{k} {v}" for k, v in sorted(build.items())) or "unknown (local-data/deploy-smoke/desired.json)"
    lines = [f"# DONE proposals {today.isoformat()} (generated by scripts/board_proposals.py; do not edit)", "",
             f"Live build: {live}", ""]
    titles = (("ready", "READY: newest evidence PASS, IN REVIEW, commit in the live build"),
              ("not_live", "NOT LIVE: a PASS the live build does not contain yet (deploy first)"),
              ("failed", "FAILED: the newest evidence is FAIL (reopen or fix; never closed here)"),
              ("other", "OTHER: not proof yet, or nothing to move"))
    for key, heading in titles:
        lines += [f"## {heading} ({len(result[key])})", ""]
        for e in result[key]:
            lines.append(f"- {e['id']} {e['title'][:90]}: {e['why']}")
            if key == "ready":
                lines.append(f"  - evidence {e['row']['day']}: {' '.join(e['row']['text'].split())[:240]}")
        lines.append("")
    if result["ready"]:
        lines += ["Apply them in one command (the lead confirms): `python scripts/board_proposals.py apply --confirm`", ""]
    return "\n".join(lines)


def apply_ready(result: dict, named: list[str], run) -> tuple[list[str], list[str]]:
    """Move the READY entries (all, or the ``named`` ones; a named ticket that is not READY is refused) to DONE through
    ``run(ticket, note) -> (ok, message)``. Returns (closed, refused lines)."""
    ready = {e["id"]: e for e in result["ready"]}
    refused = [f"{t}: not READY (see done-proposals.md)" for t in named if t not in ready]
    closed = []
    for ticket in (named or sorted(ready)):
        if ticket not in ready:
            continue
        ok, message = run(ticket, ready[ticket]["note"])
        (closed if ok else refused).append(ticket if ok else f"{ticket}: {message}")
    return closed, refused


def update_to_done(ticket: str, note: str, root: Path = REPO, script: Path | None = None) -> tuple[bool, str]:
    """One ticket to DONE through tasks.py (``script``: tests point it at this repository's tasks.py for a fixture root)."""
    r = subprocess.run([sys.executable, "-X", "utf8", str(script or root / "scripts" / "tasks.py"), "--root", str(root),
                        "update", ticket, "--status", "DONE", "--note", note], cwd=root, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120, check=False)
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-200:]


def build_result(root: Path, today: date, since_days: int) -> tuple[dict, dict[str, str]]:
    lc, tasks = _live_checks(), _tasks()
    rows = read_evidence(root / LIVE_DIR, today - timedelta(days=since_days), today)
    items = tasks._items(tasks.Board(root).read())
    build = lc.live_build(root / SMOKE_DIR)
    result = propose(items, newest_by_ticket(rows), build, state_of=lambda it: tasks.state(it.get("status", "")),
                     deployed=lc.deployed, contains=lambda commit, live: lc.git_contains(commit, live, root))
    return result, build


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="board_proposals.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("propose", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=str(REPO))
        p.add_argument("--day", help="the IST day to read as 'today' (default: today)")
        p.add_argument("--since-days", type=int, default=3, help="evidence files this many days back (default 3)")
        if name == "apply":
            p.add_argument("--confirm", action="store_true", help="required: the board changes")
            p.add_argument("tickets", nargs="*", help="only these tickets (default: every READY one)")
    a = ap.parse_args(argv)
    if a.cmd == "apply" and not a.confirm:
        print("refused: apply changes the board; read local-data/live-checks/done-proposals.md, then add --confirm")
        return 2
    root = Path(a.root)
    today = date.fromisoformat(a.day) if a.day else datetime.now(IST).date()
    result, build = build_result(root, today, a.since_days)
    text = render(result, today, build)
    out = root / LIVE_DIR / OUT_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    counts = {k: len(v) for k, v in result.items()}
    if a.cmd == "propose":
        print(f"{out}: READY {counts['ready']}, NOT LIVE {counts['not_live']}, FAILED {counts['failed']}, OTHER {counts['other']}")
        return 0
    closed, refused = apply_ready(result, a.tickets, lambda t, n: update_to_done(t, n, root))
    print(f"moved to DONE: {' '.join(closed) or 'none'}")
    for line in refused:
        print("not moved:", line)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
