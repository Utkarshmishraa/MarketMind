#!/usr/bin/env python3
"""T-2589 (owner 1 Nov 2026: "I have to keep asking for board update and architecture update"): the status block at the
top of docs/CURRENT_STATE.md, generated at every commit (scripts/regen.py, generator `current_state`).

    python scripts/current_state.py            print the block
    python scripts/current_state.py --check    exit 1 when the block in CURRENT_STATE.md differs from a fresh one
    python scripts/current_state.py --write    rewrite the block (only the lines between the markers)

The block (between `<!-- status:start -->` and `<!-- status:end -->`; the rest of the file stays hand-written):
  - live: the commit each service runs (local-data/deploy-smoke/desired.json + desired-collector.json) and the last 5
    releases (deploy-log.tsv, the Development page's own reader). Without local-data (a fresh clone, an agent worktree,
    a test copy) the live part last written on the live PC is kept as it is, or says "unknown" when there is none;
  - from the board (docs/BOARD.md, generated from docs/board.json): open P0/P1 tickets, what waits on the owner (the
    Development page's one rule, development_workspace.waiting_on_owner) and the in-session checks still pending.
Deterministic: no clock, no timestamp but the data's own, sorted lists, so an unchanged source gives an unchanged file.
local-data is found through MM_LOCAL_DATA (scripts/regen.py sets it to the checkout's local-data, also when the hook
renders a staged snapshot), else <repository>/local-data.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "CURRENT_STATE.md"
BOARD_MD = ROOT / "docs" / "BOARD.md"
BOARD_JSON = ROOT / "docs" / "board.json"
WORKSPACE = ROOT / "core" / "broker" / "src" / "services" / "development_workspace.py"
# the repository files the block is made from (scripts/regen.py reads these; local-data is outside git, so the
# generator also runs on every commit: regen `always`)
SOURCES = ("scripts/current_state.py", "docs/board.json", "docs/BOARD.md",
           "core/broker/src/services/development_workspace.py")
BEGIN, END = "<!-- status:start -->", "<!-- status:end -->"
LIVE_BEGIN, LIVE_END = "<!-- status:live:start -->", "<!-- status:live:end -->"
RELEASES = 5
LIST_MAX = 25          # rows per list; the rest is counted, the Development page lists them all
TITLE_MAX = 110
IN_SESSION = re.compile(r"\bmonday\b|\bin[- ]session\b", re.I)
_CLOSED = {"DONE", "SUPERSEDED"}


def _workspace():
    """The Development page's own board module (one parser, one waiting rule, one deploy-log reader)."""
    spec = importlib.util.spec_from_file_location("mm_development_workspace", WORKSPACE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def local_data() -> Path:
    return Path(os.environ.get("MM_LOCAL_DATA") or ROOT / "local-data")


def _ist(value: str) -> str:
    """'1 Nov 09:44 IST' from an ISO time with an offset (the data's own time)."""
    try:
        moment = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", value))
    except ValueError:
        return value
    if moment.tzinfo is None:
        return value
    ist = moment.astimezone(timezone.utc) + timedelta(hours=5, minutes=30)
    return f"{ist.day} {ist.strftime('%b %H:%M')} IST"


def _title(row: dict, ws) -> str:
    rest = ws.split_severity(row["title"])[2]
    text = re.sub(r"\s+", " ", rest.replace("|", "/")).strip()
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1].rstrip() + "…"


def _list(rows: list[dict], ws, line) -> list[str]:
    out = [line(r) for r in rows[:LIST_MAX]]
    if len(rows) > LIST_MAX:
        out.append(f"- … and {len(rows) - LIST_MAX} more (Development page)")
    return out or ["- none"]


def _json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def live_lines(ws, items: list[dict], smoke: Path) -> list[str]:
    """The live part from local-data/deploy-smoke (desired records + deploy log)."""
    lines = ["**Live now** (desired-stack record, `local-data/deploy-smoke/desired.json`):", "",
             "| Service | Commit | Set | Why |", "|---|---|---|---|"]
    services = {}
    for name in ("desired.json", "desired-collector.json"):
        record = _json(smoke / name) or {}
        for svc, info in sorted((record.get("services") or {}).items()):
            services[svc] = info
            if record.get("state") not in (None, "running"):
                info = {**info, "why": f"{info.get('why', '')} (record says {record.get('state')})"}
                services[svc] = info
    for svc in sorted(services):
        info = services[svc]
        why = str(info.get("why", "")).replace("|", "/")
        lines.append(f"| {svc} | `{info.get('sha8', 'unknown')}` | {_ist(str(info.get('at', '')))} | {why} |")
    if not services:
        lines.append("| (no record) | unknown | | |")
    log = smoke / "deploy-log.tsv"
    rows = ws.parse_deploy_log(log.read_text(encoding="utf-8", errors="replace")) if log.is_file() else []
    lines += ["", f"**Last {RELEASES} releases** (`deploy-log.tsv`, newest first):", ""]
    for rel in ws.releases(rows, items, RELEASES):
        shipped = ", ".join(t["id"] for t in rel["tickets"]) or rel["note"]
        lines.append(f"- {_ist(rel['time'])} · `{rel['sha8']}` · {rel['outcome']} · {shipped}")
    if not rows:
        lines.append("- none recorded")
    return lines


def render(doc_text: str = "", smoke: Path | None = None) -> str:
    ws = _workspace()
    items = ws.parse_tracker(BOARD_MD.read_text(encoding="utf-8")) if BOARD_MD.is_file() else []
    tasks = [r for r in items if r["category"] in {"TASK", "REVIEW"}]
    smoke = smoke if smoke is not None else local_data() / "deploy-smoke"
    if smoke.is_dir():
        live = "\n".join([LIVE_BEGIN, *live_lines(ws, items, smoke), LIVE_END])
    else:   # a fresh clone or a worktree: keep what the live PC last wrote
        start, stop = doc_text.find(LIVE_BEGIN), doc_text.find(LIVE_END)
        live = (doc_text[start:stop + len(LIVE_END)] if 0 <= start < stop else
                "\n".join([LIVE_BEGIN, "**Live now:** unknown (no local-data in this checkout).", LIVE_END]))
    urgent = sorted((r for r in tasks if r["state"] not in _CLOSED and ws._priority_rank(r) <= 1),
                    key=lambda r: (ws._priority_rank(r), r["id"]))
    waiting = ws.waiting_on_owner(items)
    pending = sorted((r for r in tasks if r["state"] not in _CLOSED and IN_SESSION.search(f"{r['reported_status']}\n{r['scope']}")),
                     key=lambda r: r["id"])
    line = lambda r: f"- {r['id']} ({r['state'].lower()}): {_title(r, ws)}"  # noqa: E731
    body = [
        BEGIN,
        "## Status (generated at every commit by `scripts/current_state.py`; do not edit this block)",
        "",
        live,
        "",
        f"**Open P0/P1 tickets** ({len(urgent)}):", "", *_list(urgent, ws, lambda r: f"- {r['id']} P{ws._priority_rank(r)} ({r['state'].lower()}): {_title(r, ws)}"),
        "",
        f"**Waits on the owner** ({len(waiting)}; the Development page's Needs you rule):", "", *_list(waiting, ws, line),
        "",
        f"**In-session checks pending** ({len(pending)}; open tickets whose notes say Monday or in session):", "",
        *_list(pending, ws, line),
        END,
    ]
    return "\n".join(body)


def updated(doc: str, block: str) -> str:
    """The document with the block in place: replaced between the markers, or inserted after the title line."""
    start, stop = doc.find(BEGIN), doc.find(END)
    if 0 <= start < stop:
        return doc[:start] + block + doc[stop + len(END):]
    head, _, rest = doc.partition("\n")
    return f"{head}\n\n{block}\n{rest}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    doc = DOC.read_text(encoding="utf-8")
    block = render(doc)
    if args.check:
        if updated(doc, block) != doc:
            print(f"{DOC.name}: the status block differs from the board and deploy record: run python scripts/regen.py --all")
            return 1
        return 0
    if args.write:
        new = updated(doc, block)
        if new != doc:
            DOC.write_text(new, encoding="utf-8", newline="\n")
        return 0
    print(block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
