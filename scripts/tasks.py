"""T-908: the task database is the single source of truth for the work record; docs/BOARD.md is generated from it.

Owner, 17 Oct 2026: "db should be the single source of truth" (R-109).

Where the truth lives
- The task database: SQLite at `.collaboration/tasks.sqlite3` (git-ignored, WAL + busy_timeout through
  `shared.observability.sqlite_pool`). Every write goes through this CLI, inside one IMMEDIATE transaction.
- Its committed form: `docs/board.json`, a lossless, canonical dump of the database (one board element per line, so
  a git diff shows one ticket per line). It is written by the same transaction as the database and is how the record
  travels between machines and into the release gate's git archive. On any machine the database is rebuilt from it
  whenever the file's hash differs from the one the database last wrote (after a git pull, checkout or merge).
- `docs/BOARD.md` is a read-only rendering of the database (the Development page still reads it). The release gate
  (tests/ops/test_t908_board_from_db.py) fails when BOARD.md is not exactly the rendering of docs/board.json.
Nobody edits docs/BOARD.md or docs/board.json by hand.

Status dates (T-1625, schema 2)
- Every ticket carries `dates`: created, started (IN PROGRESS), built (IN REVIEW), done (DONE / SUPERSEDED), as IST
  calendar days (YYYY-MM-DD). `add` stamps created (and the starting status); a write that moves a ticket into one of
  those statuses stamps today's IST date for it (a ticket that re-enters a status gets the new date). A date that is not
  known is absent, never guessed.
- Migration: a schema-1 docs/board.json is read as before; its dates are backfilled once from the git history of
  docs/board.json (the first commit whose board shows the ticket, or the ticket in that status). Anything the first
  board.json (17 Oct 2026) already shows stays unknown: it may be older. The next write or `export` saves schema 2.
- BOARD.md stays a readable board: the dates are one generated table at its end ("When each ticket changed status"),
  which the Development page reads; nothing in the ticket rows changes.

Usage (from the repository root, any Python 3.10+):
    python scripts/tasks.py list [--open] [--owner Claude] [--state "IN REVIEW"] [--kind T|R|D]
    python scripts/tasks.py show T-908
    python scripts/tasks.py add --title "..." [--kind T] [--owner Claude] [--status TODO] [--details "..."]
                                [--test "cmd"] [--reviewer X] [--after T-123] [--severity S1|S2|S3]
    python scripts/tasks.py update T-908 [--status "IN REVIEW; built 17 Oct"] [--sha abc1234] [--owner Codex]
                                [--reviewer X] [--title "..."] [--details "..."] [--note "appended sentence"]
                                [--severity S1|S2|S3|none]
Severity (T-2360): the impact, next to the priority (order of work) as the title marker "P2 · S2 · ...": S1 wrong
trading data, money or safety; S2 a page or feature broken; S3 slow, cosmetic or tooling. Optional; shown when set.
No schema change: the marker is part of the title cell, so board.json schema 2 and every existing row stay as they are.
Live check (T-2685): `add|update ... --check '<json>'` stores one machine check per ticket (the format and its validation
are scripts/live_checks.py validate_check; `--check none` removes it). It lives in the database and docs/board.json
only (key "check"), not in BOARD.md; scripts/live_checks.py runs it against the live app and closes a deployed PASS.
    python scripts/tasks.py export [--check]        regenerate docs/board.json + docs/BOARD.md (--check: exit 1 if stale)
    python scripts/tasks.py import [--force]        one-time lossless import of docs/BOARD.md (the T-908 switch)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "core"))
from shared.observability.sqlite_pool import pooled_connection  # noqa: E402  (WAL + busy_timeout, CLAUDE.md)

SCHEMA_VERSION = 2          # 2 (T-1625): items carry status dates; schema 1 is still read (and migrated)
READABLE_SCHEMAS = (1, 2)
IST = timezone(timedelta(hours=5, minutes=30))
STATE_DATE = {"IN PROGRESS": "started", "IN REVIEW": "built", "DONE": "done"}   # board state -> the date it stamps
DATES_HEADING = "## When each ticket changed status"
DB_REL = Path(".collaboration") / "tasks.sqlite3"
JSON_REL = Path("docs") / "board.json"
MD_REL = Path("docs") / "BOARD.md"
ARCHIVE_GLOB = "docs/board-archive/*.md"
START, END = "<!-- status:start -->", "<!-- status:end -->"
ORDER = ["IN PROGRESS", "IN REVIEW", "BLOCKED", "TODO", "DONE"]
WIP_LIMITS = {"IN PROGRESS": 2, "IN REVIEW": 5}   # T-481 (UD-8, PMO 3.3): a warning, never a failure
GENERATOR = "python scripts/tasks.py"
ID_RE = re.compile(r"^(T|R|D|C|RV|F)-(\d+)$")
FIELDS = ("title", "owner", "reviewer", "status", "details")
# Board column header -> database field. Every table on the board uses these names today.
COLUMN_FIELD = {"ID": "id", "Task": "title", "Decision": "title", "Requirement": "title", "Owner": "owner",
                "Reviewer": "reviewer", "Status": "status", "Scope / acceptance": "details",
                "Needed before": "details", "Tasks": "details"}

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS board_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS board_items(
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT, owner TEXT, reviewer TEXT, status TEXT, details TEXT,
    extra TEXT,          -- JSON list: cells beyond the table's columns (irregular rows, kept verbatim)
    cell_count INTEGER,  -- cells the row had when fewer than the table's columns
    id_cell TEXT,        -- the ID cell when it carries more than the id
    raw TEXT,            -- the row's exact line when the regular rendering would differ; dropped on the next edit
    dates TEXT,          -- T-1625: JSON object, created/started/built/done as YYYY-MM-DD (IST); unknown = absent
    live_check TEXT      -- T-2685: JSON object, the ticket's live check (scripts/live_checks.py); none = absent
);
CREATE TABLE IF NOT EXISTS board_lines(
    seq INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('line', 'heading', 'status', 'item')),
    text TEXT, item_id TEXT REFERENCES board_items(id)
);
"""


# --------------------------------------------------------------------------------------------- Markdown <-> model

def split_cells(line: str) -> list[str]:
    """Cells of one table row, verbatim (escapes kept). `|` splits unless escaped or inside a code span, the same
    rule as the Development page's parser (development_workspace.split_row)."""
    text = line.strip()
    text = text[1:] if text.startswith("|") else text
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    cells, cur, code, i = [], [], False, 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text) and text[i + 1] == "|":
            cur.append("\\|"); i += 2; continue
        if ch == "`":
            code = not code
        if ch == "|" and not code:
            cells.append("".join(cur).strip()); cur = []
        else:
            cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


def _layout(header_line: str) -> list[str] | None:
    cells = split_cells(header_line)
    if not cells or cells[0] != "ID":
        return None
    return [COLUMN_FIELD.get(c, f"col:{c}") for c in cells]


def _item_cells(item: dict, layout: list[str]) -> list[str]:
    cells = [item.get("id_cell") or item["id"]] + [item.get(f) or "" for f in layout[1:]]
    if item.get("cell_count"):
        cells = cells[:item["cell_count"]]
    return cells + list(item.get("extra") or [])


def render_row(item: dict, layout: list[str]) -> str:
    if item.get("raw") is not None:
        return item["raw"]
    return "| " + " | ".join(_item_cells(item, layout)) + " |"


def parse_row(line: str, layout: list[str]) -> dict | None:
    cells = split_cells(line)
    m = re.match(r"^((?:T|R|D|C|RV|F)-\d+)(?:\b|\s)", cells[0]) if cells else None
    if not m:
        return None
    item = {"id": m.group(1), "kind": m.group(1).split("-")[0]}
    for field, value in zip(layout[1:], cells[1:]):
        if field.startswith("col:"):
            raise ValueError(f"unknown board column {field[4:]!r}: add it to COLUMN_FIELD")
        item[field] = value
    if cells[0] != item["id"]:
        item["id_cell"] = cells[0]
    if len(cells) > len(layout):
        item["extra"] = cells[len(layout):]
    elif len(cells) < len(layout):
        item["cell_count"] = len(cells)
    if render_row(item, layout) != line:
        item["raw"] = line
    return item


def parse_markdown(text: str) -> list[dict]:
    """BOARD.md -> ordered elements: {"line"}, {"heading"}, {"status"}, {"item"}. Lossless by construction:
    every line that is not a recognised ticket row is kept verbatim, and a row whose regular rendering differs keeps
    its exact line. The generated status-dates table at the end goes back onto the items (T-1625)."""
    text, dates = split_dates(text)
    elements = _parse_body(text)
    for it in _items(elements):
        if dates.get(it["id"]):
            it["dates"] = dates[it["id"]]
    return elements


def _parse_body(text: str) -> list[dict]:
    elements, lines, i, layout, seen = [], text.split("\n"), 0, None, set()
    while i < len(lines):
        line = lines[i]
        if line == START and END in lines[i:]:
            j = lines.index(END, i)
            elements.append({"status": parse_status("\n".join(lines[i:j + 1]))})
            i = j + 1
            continue
        if line.startswith("#"):
            layout = None
            elements.append({"heading": line})
        elif line.startswith("|") and _layout(line):
            layout = _layout(line)
            elements.append({"line": line})
        elif line.startswith("|") and layout and (item := parse_row(line, layout)) and item["id"] not in seen:
            seen.add(item["id"])
            elements.append({"item": item})
        else:
            elements.append({"line": line})
        i += 1
    return elements


def parse_status(block_text: str) -> dict:
    m = re.search(r"generated (.*?)(?: \(after `([^`]*)`\))? by `([^`]*)`; do not edit by hand\.", block_text)
    if m:
        stamp = {"generated": m.group(1), "after": m.group(2) or "", "by": m.group(3)}
        return {**stamp, "verbatim": block_text}   # verbatim dropped by attach_status when it is reproducible
    return {"verbatim": block_text}


def _body_without_status(elements: list[dict]) -> str:
    return render_markdown([e for e in elements if "status" not in e])


def render_markdown(elements: list[dict], status_block=None) -> str:
    out, layout = [], None
    for e in elements:
        if "heading" in e:
            layout = None
            out.append(e["heading"])
        elif "line" in e:
            layout = _layout(e["line"]) if e["line"].startswith("|") and _layout(e["line"]) else layout
            out.append(e["line"])
        elif "status" in e:
            st = e["status"]
            out.append(st["verbatim"] if "verbatim" in st else (status_block or (lambda s: s))(st))
        else:
            out.append(render_row(e["item"], layout))
    return "\n".join(out)


# --------------------------------------------------------------------------------------------- status dates (T-1625)

def clean_dates(dates) -> dict:
    """Only the known dates, in the fixed key order (the canonical form)."""
    dates = dates or {}
    return {k: dates[k] for k in DATE_KEYS if dates.get(k)}


def dates_block(elements: list[dict]) -> str:
    """The generated table at the end of BOARD.md: one row per ticket with at least one known date."""
    rows = [f"| {it['id']} | " + " | ".join(it["dates"].get(k, "") for k in DATE_KEYS) + " |"
            for it in _items(elements) if clean_dates(it.get("dates"))]
    if not rows:
        return ""
    return "\n".join([DATES_START, DATES_HEADING, "",
                      "Generated from the task database by `python scripts/tasks.py`; do not edit by hand. The IST day "
                      "each ticket was created, started (IN PROGRESS), built (IN REVIEW) and done (DONE or SUPERSEDED). "
                      "A blank cell is a date not known: the record starts 17 Oct 2026 and nothing is guessed.", "",
                      "| Ticket | Created | Started | Built | Done |", "|---|---|---|---|---|", *rows, DATES_END])


def split_dates(text: str) -> tuple[str, dict]:
    """BOARD.md -> (the board without its dates table, {id: dates})."""
    i = text.rfind("\n" + DATES_START + "\n")
    if i < 0 or not text.endswith(DATES_END + "\n"):
        return text, {}
    return text[:i], {k: clean_dates(v) for k, v in _PAGE.status_dates(text).items()}


def ist_day(now: datetime | None = None) -> str:
    return (now or datetime.now(IST)).astimezone(IST).date().isoformat()


def stamp_dates(before: dict[str, str], elements: list[dict], day: str) -> None:
    """Stamp `day` on what a write changed: a new ticket's created date, and the date of any status it moved into.
    `before` is {id: state} from before the write."""
    for it in _items(elements):
        new = state(it.get("status", ""))
        dates = dict(it.get("dates") or {})
        if it["id"] not in before:
            dates.setdefault("created", day)
        if (it["id"] not in before or before[it["id"]] != new) and STATE_DATE.get(new):
            dates[STATE_DATE[new]] = day
        if clean_dates(dates):
            it["dates"] = clean_dates(dates)


def _states(elements: list[dict]) -> dict[str, str]:
    return {it["id"]: state(it.get("status", "")) for it in _items(elements)}


# one board element per line in docs/board.json; inside a JSON string a quote is always escaped, so the first
# `, "status": "` on an item line is the status key
_ITEM_LINE, _STATUS_KEY = '{"item": {"id": "', ', "status": "'
_STATUS_RX = re.compile(r'((?:[^"\\]|\\.)*)"')


def board_history(root: Path) -> list[tuple[int, dict[str, str]]]:
    """Every version of docs/board.json in the git history of HEAD (all branches merged into it), oldest first, as
    (commit time, {id: board state}). Empty without git."""
    def git(*args, data=None):
        return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, check=False)
    try:
        top = git("rev-parse", "--show-toplevel").stdout.decode().strip()
        if not top or Path(top).resolve() != Path(root).resolve():
            return []                       # not a checkout of its own (a test folder, the gate's archive)
        log = git("log", "--full-history", "--format=%H %ct", "HEAD", "--", JSON_REL.as_posix())
    except OSError:
        return []
    commits = [line.split() for line in log.stdout.decode().splitlines() if line.strip()]
    if log.returncode != 0 or not commits:
        return []
    spec = "".join(f"{sha}:{JSON_REL.as_posix()}\n" for sha, _ in commits).encode()
    blobs = [line.strip() for line in git("cat-file", "--batch-check=%(objectname)", data=spec).stdout.decode()
             .splitlines()]
    unique = list(dict.fromkeys(b for b in blobs if re.fullmatch(r"[0-9a-f]{40}", b)))
    raw = git("cat-file", "--batch", data="".join(b + "\n" for b in unique).encode()).stdout
    parsed, memo, pos = {}, {}, 0
    for blob in unique:                     # "<sha> blob <size>\n<content>\n" per object
        end = raw.index(b"\n", pos)
        size = int(raw[pos:end].split()[2])
        text = raw[end + 1:end + 1 + size].decode("utf-8")
        pos = end + 2 + size
        states = {}
        for line in text.split("\n"):
            if not line.startswith(_ITEM_LINE):
                continue
            item_id = line[len(_ITEM_LINE):line.index('"', len(_ITEM_LINE))]
            at = line.find(_STATUS_KEY)
            status = _STATUS_RX.match(line, at + len(_STATUS_KEY)).group(1) if at >= 0 else ""
            if status not in memo:
                memo[status] = state(json.loads(f'"{status}"'))
            states[item_id] = memo[status]
        parsed[blob] = states
    return sorted(((int(t), parsed[b]) for (_, t), b in zip(commits, blobs) if b in parsed), key=lambda v: v[0])


def backfill_dates(elements: list[dict], history: list[tuple[int, dict[str, str]]]) -> None:
    """The T-1625 migration: the first commit whose board shows a ticket (created) or shows it in a status (started,
    built, done). Whatever the oldest board.json already shows stays unknown: it may be older than the record."""
    if not history:
        return
    first: dict[str, dict] = defaultdict(dict)
    baseline = history[0][0]
    for when, states in history:
        day = None if when == baseline else ist_day(datetime.fromtimestamp(when, IST))
        for item_id, st in states.items():
            first[item_id].setdefault("created", day)
            if STATE_DATE.get(st):
                first[item_id].setdefault(STATE_DATE[st], day)
    for it in _items(elements):
        known = clean_dates({**first.get(it["id"], {}), **clean_dates(it.get("dates"))})
        if known:
            it["dates"] = known


# --------------------------------------------------------------------------------------------- status block

def _page_module():
    """The Development page's own state rule (core/broker/src/services/development_workspace.py), so this block
    and the page always show the same numbers (user, 5 Oct)."""
    path = REPO / "core" / "broker" / "src" / "services" / "development_workspace.py"
    spec = importlib.util.spec_from_file_location("development_workspace", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_PAGE = _page_module()
# T-1625: the dates table's format has one owner, the page's parser
DATES_START, DATES_END, DATE_KEYS = _PAGE.DATES_START, _PAGE.DATES_END, _PAGE.DATE_KEYS


def state(raw: str) -> str:
    text = (raw or '').strip()
    # RECURRING is a tag in front of the real status ("RECURRING; IN REVIEW; ..."); DEFERRED parks a ticket
    if text.upper().startswith('RECURRING;'):
        return state(text.split(';', 1)[1])
    if text.upper().startswith('DEFERRED'):
        return 'DEFERRED'
    value = _PAGE.task_state(raw)
    return {"READY TO DEPLOY": "IN REVIEW", "SUPERSEDED": "DONE", "UNKNOWN": "TODO", "RULE": "DONE"}.get(value, value)


def counted_tickets(text: str) -> list[dict]:
    """The rows the Development page counts (its parser: declared table rows, one per ticket id)."""
    return [{"id": r["id"], "owner": r["owner"], "status": state(r["reported_status"])}
            for r in _PAGE.parse_tracker(text) if r["category"] in ("TASK", "REVIEW")]


def status_block(rows: list[dict], stamp: dict) -> str:
    counts = defaultdict(Counter)
    for r in rows:
        counts[r["owner"]][r["status"]] += 1
    after = f" (after `{stamp['after']}`)" if stamp.get("after") else ""
    lines = [START, f"**Status at a glance** — generated {stamp['generated']}{after} by `{stamp['by']}`; "
             "do not edit by hand.", "", "| Owner | " + " | ".join(ORDER) + " |", "|---|" + "---|" * len(ORDER)]
    for o in sorted(counts):
        lines.append(f"| {o} | " + " | ".join(str(counts[o][s] or "") for s in ORDER) + " |")
    total = Counter(r["status"] for r in rows)
    lines.append(f"| **All ({len(rows)})** | " + " | ".join(f"**{total[s]}**" for s in ORDER) + " |")
    for s in ("IN PROGRESS", "IN REVIEW", "BLOCKED"):
        items = [f"{r['id']} ({r['owner']})" for r in rows if r["status"] == s]
        lines.append(f"\n**{s.title()}:** " + (", ".join(items) if items else "none"))
    lines.append(END)
    return "\n".join(lines)


def wip_warnings(rows: list[dict]) -> list[str]:
    total = Counter(r["status"] for r in rows)
    return [f"WARN  {s}: {total[s]} tickets (limit {limit}); finish or review before starting more"
            for s, limit in WIP_LIMITS.items() if total[s] > limit]


def attach_status(elements: list[dict]) -> None:
    """Keep the status block as a stamp only (counts derived from the rows) whenever that reproduces it exactly."""
    rows = counted_tickets(_body_without_status(elements))
    for e in elements:
        st = e.get("status")
        if st and "generated" in st and status_block(rows, st) == st["verbatim"]:
            del st["verbatim"]
        elif st and "verbatim" in st:
            e["status"] = {"verbatim": st["verbatim"]}


def render_board(elements: list[dict]) -> str:
    rows = counted_tickets(_body_without_status(elements))
    md, dates = render_markdown(elements, lambda st: status_block(rows, st)), dates_block(elements)
    return md + "\n" + dates + "\n" if dates else md


def fresh_stamp(root: Path, now: datetime | None = None) -> dict:
    ist = (now or datetime.now(timezone(timedelta(hours=5, minutes=30)))).strftime("%d %b %Y %H:%M IST")
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=False).stdout.strip()
    except OSError:
        head = ""
    return {"generated": ist, "after": head, "by": GENERATOR}


# --------------------------------------------------------------------------------------------- JSON snapshot

_ITEM_KEYS = ("id", "kind", "id_cell", *FIELDS, "extra", "cell_count", "raw", "dates", "check")
NOT_RENDERED = ("check",)   # T-2685: kept in the database and docs/board.json only; BOARD.md does not show it


def _canon(e: dict) -> dict:
    if "item" in e:
        it = {**e["item"], "dates": clean_dates(e["item"].get("dates")) or None}
        return {"item": {k: it[k] for k in _ITEM_KEYS if it.get(k) is not None}}
    if "status" in e:
        st = e["status"]
        return {"status": {"verbatim": st["verbatim"]} if "verbatim" in st else
                {k: st[k] for k in ("generated", "after", "by")}}
    return e


def dump_json(elements: list[dict]) -> str:
    body = ",\n".join(json.dumps(_canon(e), ensure_ascii=False, separators=(", ", ": ")) for e in elements)
    return '{"schema": %d, "elements": [\n%s\n]}\n' % (SCHEMA_VERSION, body)


def json_schema(text: str):
    return json.loads(text).get("schema")


def load_json(text: str) -> list[dict]:
    data = json.loads(text)
    if data.get("schema") not in READABLE_SCHEMAS:
        raise SystemExit(f"docs/board.json schema {data.get('schema')} is not one of {READABLE_SCHEMAS}: "
                         "upgrade scripts/tasks.py")
    return data["elements"]


# --------------------------------------------------------------------------------------------- database

class Board:
    def __init__(self, root: Path = REPO):
        self.root = Path(root)
        self.migrating = False      # T-1625: the committed docs/board.json is still schema 1
        self.db, self.json, self.md = self.root / DB_REL, self.root / JSON_REL, self.root / MD_REL

    # -- sqlite <-> elements
    @staticmethod
    def _write_db(conn, elements: list[dict], json_sha: str) -> None:
        conn.execute("DELETE FROM board_lines"); conn.execute("DELETE FROM board_items")
        conn.execute("DELETE FROM board_meta")
        meta = {"schema_version": str(SCHEMA_VERSION), "json_sha256": json_sha}
        for seq, e in enumerate(elements):
            if "item" in e:
                it = e["item"]
                dates = clean_dates(it.get("dates"))
                conn.execute("INSERT INTO board_items (id, kind, title, owner, reviewer, status, details, extra, "
                             "cell_count, id_cell, raw, dates, live_check) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    it["id"], it["kind"], it.get("title"), it.get("owner"), it.get("reviewer"), it.get("status"),
                    it.get("details"), json.dumps(it["extra"], ensure_ascii=False) if it.get("extra") else None,
                    it.get("cell_count"), it.get("id_cell"), it.get("raw"), json.dumps(dates) if dates else None,
                    json.dumps(it["check"], ensure_ascii=False) if it.get("check") else None))
                conn.execute("INSERT INTO board_lines VALUES (?,?,?,?)", (seq, "item", None, it["id"]))
            elif "status" in e:
                conn.execute("INSERT INTO board_lines VALUES (?,?,?,?)", (seq, "status", None, None))
                meta.update({f"status_{k}": v for k, v in e["status"].items()})
            else:
                kind = "heading" if "heading" in e else "line"
                conn.execute("INSERT INTO board_lines VALUES (?,?,?,?)", (seq, kind, e[kind], None))
        conn.executemany("INSERT INTO board_meta VALUES (?,?)", sorted(meta.items()))

    @staticmethod
    def _read_db(conn) -> list[dict]:
        meta = dict(conn.execute("SELECT key, value FROM board_meta").fetchall())
        items = {r[0]: r for r in conn.execute("SELECT id, kind, title, owner, reviewer, status, details, extra, "
                                               "cell_count, id_cell, raw, dates, live_check FROM board_items")}
        out = []
        for seq, kind, text, item_id in conn.execute("SELECT seq, kind, text, item_id FROM board_lines ORDER BY seq"):
            if kind == "item":
                r = items[item_id]
                it = {"id": r[0], "kind": r[1], "title": r[2], "owner": r[3], "reviewer": r[4], "status": r[5],
                      "details": r[6], "extra": json.loads(r[7]) if r[7] else None, "cell_count": r[8],
                      "id_cell": r[9], "raw": r[10], "dates": json.loads(r[11]) if r[11] else None,
                      "check": json.loads(r[12]) if r[12] else None}
                out.append({"item": {k: v for k, v in it.items() if v is not None}})
            elif kind == "status":
                out.append({"status": {k[7:]: v for k, v in meta.items() if k.startswith("status_")}})
            else:
                out.append({kind: text})
        return out

    def _connect(self):
        return pooled_connection(self.db)

    def _sync(self, conn) -> list[dict]:
        """Inside the caller's transaction: the database, rebuilt from docs/board.json if the file changed since the
        database last wrote it (git pull / merge / another machine)."""
        _ensure_schema(conn)
        if not self.json.exists():
            raise SystemExit(f"{JSON_REL} does not exist: run  python scripts/tasks.py import  (the T-908 switch)")
        text = self.json.read_text(encoding="utf-8")
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        row = conn.execute("SELECT value FROM board_meta WHERE key='json_sha256'").fetchone()
        version = conn.execute("SELECT value FROM board_meta WHERE key='schema_version'").fetchone()
        self.migrating = json_schema(text) != SCHEMA_VERSION
        if not row or row[0] != sha or not version or version[0] != str(SCHEMA_VERSION):
            elements = load_json(text)
            if self.migrating:          # T-1625: schema 1 had no dates; backfill them once from git history
                backfill_dates(elements, board_history(self.root))
            self._write_db(conn, elements, sha)
        return self._read_db(conn)

    def _hand_edited(self, elements: list[dict]) -> bool:
        """BOARD.md differs from the database's rendering. While migrating from schema 1 the committed BOARD.md has no
        dates table yet, so the board without it is compared."""
        text = self.md.read_text(encoding="utf-8")
        if self.migrating:
            undated = [{"item": {k: v for k, v in e["item"].items() if k != "dates"}} if "item" in e else e
                       for e in elements]
            return split_dates(text)[0] != render_board(undated)
        return text != render_board(elements)

    def read(self) -> list[dict]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            return self._sync(conn)

    def _publish(self, conn, elements: list[dict]) -> str:
        """Write the database, then its committed dump and its rendering, inside the same transaction: a crash before
        commit leaves docs/board.json newer than the database, which the next run rebuilds from."""
        text = dump_json(elements)
        self._write_db(conn, elements, hashlib.sha256(text.encode("utf-8")).hexdigest())
        if self._read_db(conn) != [_canon(e) for e in elements]:
            raise SystemExit("internal error: database round trip changed the board; nothing written")
        md = render_board(elements)
        _atomic_write(self.json, text)
        _atomic_write(self.md, md)
        return md

    def mutate(self, change, *, allow_hand_edits: bool = False, now: datetime | None = None) -> list[dict]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            elements = self._sync(conn)
            if not allow_hand_edits and self.md.exists() and self._hand_edited(elements):
                raise SystemExit(f"{MD_REL} was edited by hand (it differs from the database). Nothing written. "
                                 "Make the change with scripts/tasks.py instead; to adopt the hand edit run  "
                                 "python scripts/tasks.py import --force")
            before = _states(elements)
            result = change(elements)
            stamp_dates(before, elements, ist_day(now))
            for e in elements:
                if "status" in e:
                    e["status"] = fresh_stamp(self.root, now)
            self._publish(conn, elements)
            return result

    def import_markdown(self, force: bool = False) -> list[dict]:
        if self.json.exists() and not force:
            raise SystemExit(f"{JSON_REL} already exists: the board is already in the database. "
                             "Use --force only to adopt a hand edit of docs/BOARD.md.")
        md = self.md.read_text(encoding="utf-8")
        elements = parse_markdown(md)
        attach_status(elements)
        if render_board(elements) != md:
            raise SystemExit("import would not reproduce docs/BOARD.md byte for byte; nothing written")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _ensure_schema(conn)
            if self.json.exists():      # adopting a hand edit: a status it changed is stamped like any write (T-1625)
                old = load_json(self.json.read_text(encoding="utf-8"))
                stamp_dates(_states(old), elements, ist_day())
                keep_unrendered(old, elements)
            self._publish(conn, elements)
        return elements

    def export(self, check: bool = False, discard_hand_edits: bool = False, now: datetime | None = None) -> int:
        if check:
            problems = consistency_problems(self.root)
            for p in problems:
                print(p)
            return 1 if problems else 0
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            elements = self._sync(conn)
            if self.md.exists() and self._hand_edited(elements) and not discard_hand_edits:
                raise SystemExit(f"{MD_REL} differs from the database (a hand edit or a merge). Nothing written. "
                                 "Adopt it with  import --force, or regenerate over it with  export --discard-hand-edits")
            if any("verbatim" in e.get("status", {}) for e in elements):
                for e in elements:      # a status block kept verbatim at import is replaced by the generated one
                    if "status" in e:
                        e["status"] = fresh_stamp(self.root, now)
            self._publish(conn, elements)
            return 0


def consistency_problems(root: Path = REPO) -> list[str]:
    """What the release gate checks, from the committed files alone (the database is not in the gate's archive):
    docs/board.json is the canonical dump of the task database, and docs/BOARD.md is exactly its rendering."""
    root = Path(root)
    js, md = root / JSON_REL, root / MD_REL
    if not js.exists():
        return [f"{JSON_REL} is missing: the task database has no committed dump (python scripts/tasks.py import)"]
    text = js.read_text(encoding="utf-8")
    try:
        elements = load_json(text)
    except (ValueError, KeyError, SystemExit) as exc:
        return [f"{JSON_REL} is not a valid task-database dump: {exc}"]
    problems = []
    if json_schema(text) != SCHEMA_VERSION:
        problems.append(f"{JSON_REL} is schema {json_schema(text)}, not {SCHEMA_VERSION}: run  python scripts/tasks.py "
                        "export  (T-1625 migration: status dates)")
    elif dump_json(elements) != text:
        problems.append(f"{JSON_REL} is not in canonical form (edited by hand?): change the board only with "
                        "scripts/tasks.py")
    if not md.exists() or md.read_text(encoding="utf-8") != render_board(elements):
        problems.append(f"{MD_REL} is not the rendering of {JSON_REL} (edited by hand?): make the change with "
                        "scripts/tasks.py, or regenerate with  python scripts/tasks.py export")
    if any("verbatim" in e.get("status", {}) for e in elements):
        problems.append(f"the status block in {JSON_REL} is a verbatim copy, not generated from the rows: "
                        "run  python scripts/tasks.py export")
    if not problems and _canon_all(parse_markdown(render_board(elements)), elements) is False:
        problems.append(f"{MD_REL} does not import back to {JSON_REL}: the rendering is ambiguous")
    return problems


def _canon_all(reparsed: list[dict], elements: list[dict]) -> bool:
    attach_status(reparsed)
    for e in reparsed:      # the stamp parse keeps the generator's stamp; compare structure, not the stamp origin
        if "status" in e and "verbatim" not in e:
            e["status"] = {k: e["status"][k] for k in ("generated", "after", "by")}
    return [_canon(e) for e in reparsed] == [_rendered_part(_canon(e)) for e in elements]


def _rendered_part(e: dict) -> dict:
    """An element as BOARD.md carries it: without the fields the board does not show (T-2685 check)."""
    if "item" not in e:
        return e
    return {"item": {k: v for k, v in e["item"].items() if k not in NOT_RENDERED}}


def keep_unrendered(old: list[dict], elements: list[dict]) -> None:
    """import --force adopts BOARD.md, which does not carry a ticket's check: keep each one from the board before."""
    before = {it["id"]: it for it in _items(old)}
    for it in _items(elements):
        for k in NOT_RENDERED:
            if before.get(it["id"], {}).get(k) is not None and k not in it:
                it[k] = before[it["id"]][k]


def _ensure_schema(conn) -> None:
    for statement in re.sub(r"--[^\n]*", "", SCHEMA).split(";"):
        if statement.strip():
            conn.execute(statement)
    columns = {r[1] for r in conn.execute("PRAGMA table_info(board_items)")}
    if "dates" not in columns:    # T-1625 migration
        conn.execute("ALTER TABLE board_items ADD COLUMN dates TEXT")
    if "live_check" not in columns:    # T-2685 migration
        conn.execute("ALTER TABLE board_items ADD COLUMN live_check TEXT")


REPLACE_TRIES = 6   # T-2358: about 1.5 s in all


def _atomic_write(path: Path, text: str, wait=None) -> None:
    """Write next to the file, then rename over it. ROOT CAUSE of the retry (30 Oct 07:10, WinError 5 on BOARD.md):
    on Windows a rename over a file fails while another process has it open; the live server now reads docs/BOARD.md
    through its read-only bind (T-2358) every 30 s per open page, and Defender scans new files. The reader holds the
    file for milliseconds, so the rename is tried a few times; if it still fails the error says so and the .tmp is
    removed (never a half-published board)."""
    import time
    wait = wait or time.sleep
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            if attempt == REPLACE_TRIES - 1:
                tmp.unlink(missing_ok=True)
                raise SystemExit(f"{path.name} is held open by another program (the live server's board read or a "
                                 f"virus scan): {exc}. The change is saved in the task database; publish it with: "
                                 f"python -X utf8 scripts/tasks.py export --discard-hand-edits") from exc
            wait(0.05 * 2 ** attempt)


# --------------------------------------------------------------------------------------------- operations

def _items(elements):
    return [e["item"] for e in elements if "item" in e]


def find(elements, item_id: str) -> dict:
    for it in _items(elements):
        if it["id"] == item_id:
            return it
    raise SystemExit(f"{item_id} is not on the board")


def cell_text(value: str, what: str) -> str:
    if "\n" in value or "\r" in value:
        raise SystemExit(f"{what}: one line only (the board is a Markdown table)")
    return re.sub(r"(?<!\\)\|", r"\\|", value.strip())


def next_id(root: Path, elements, kind: str) -> str:
    """One more than the highest id of this kind ever written: board rows, any mention on the board, the archive."""
    texts = [dump_json(elements)] + [p.read_text(encoding="utf-8") for p in sorted(Path(root).glob(ARCHIVE_GLOB))]
    nums = [int(n) for t in texts for n in re.findall(rf"\b{kind}-(\d+)\b", t)]
    width = 2 if kind == "D" else 3
    return f"{kind}-{(max(nums) if nums else 0) + 1:0{width}d}"


def _sort_key(item_id: str):
    m = ID_RE.match(item_id)
    return (m.group(1), int(m.group(2))) if m else (item_id, 0)


# T-1476: a task row's owner is one of the people core/broker's development page accepts
# (core/broker/tests/test_development_workspace.py); R-/D- rows keep their "Claude (user)" style owners.
TASK_OWNERS = ("Claude", "Claude B", "Codex", "User")
TASK_KINDS = ("T", "C", "RV")


def task_owner(owner: str) -> str:
    """The canonical spelling of a task owner, or SystemExit naming the allowed set."""
    for name in TASK_OWNERS:
        if " ".join(str(owner).split()).lower() == name.lower():
            return name
    raise SystemExit(f"--owner {owner!r}: a task owner is one of {', '.join(TASK_OWNERS)}")


NO_CHECK = "none"
_CHECKS: list = []


def parse_check(text: str | None):
    """--check: None = unchanged, NO_CHECK = remove (returns ""), else the validated check (scripts/live_checks.py
    validate_check, the one owner of the format) or SystemExit naming the problem."""
    if text is None:
        return None
    if text.strip().lower() == NO_CHECK:
        return ""
    if not _CHECKS:
        spec = importlib.util.spec_from_file_location("live_checks_tasks", REPO / "scripts" / "live_checks.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _CHECKS.append(module)
    try:
        return _CHECKS[0].validate_check(text)
    except ValueError as exc:
        raise SystemExit(f"--check: {exc}") from exc


def add_item(root: Path, elements, *, kind="T", title, owner="Claude", status="TODO", details="", reviewer=None,
             test=None, after=None, severity=None, check=None) -> str:
    if kind in TASK_KINDS:
        owner = task_owner(owner)
    same = [it for it in _items(elements) if it["kind"] == kind]
    if after:
        anchor = find(elements, after)
    elif same:
        anchor = max(same, key=lambda it: _sort_key(it["id"]))
    else:
        anchor = None   # no row of this kind (a cleared board): the new one goes under the last table's header
    new_id = next_id(root, elements, kind)
    if anchor is not None:
        pos = next(i for i, e in enumerate(elements) if e.get("item") is anchor)
    else:
        pos = next((i for i in reversed(range(len(elements))) if elements[i].get("line", "").startswith("|---")), None)
        if pos is None:
            raise SystemExit(f"no table on the board to place the new {kind}- row in")
    layout = _layout_at(elements, pos)
    if reviewer and "reviewer" not in layout:
        raise SystemExit(f"the table holding {anchor['id']} has no Reviewer column")
    text = cell_text(details, "--details")
    if test:
        text = (text + " " if text else "") + f"Test: `{cell_text(test, '--test')}`."
    item = {"id": new_id, "kind": kind, "title": with_severity(cell_text(title, "--title"), severity),
            "owner": cell_text(owner, "--owner"),
            "status": cell_text(status, "--status"), "details": text}
    if "reviewer" in layout:
        item["reviewer"] = cell_text(reviewer or "—", "--reviewer")
    if check:
        item["check"] = check
    elements.insert(pos + 1, {"item": item})
    return new_id


def _layout_at(elements, pos: int) -> list[str]:
    for e in reversed(elements[:pos]):
        if "heading" in e:
            break
        if "line" in e and e["line"].startswith("|") and _layout(e["line"]):
            return _layout(e["line"])
    raise SystemExit("row is not under a table header")


# T-2360: severity (impact) next to the priority (order of work), as the title marker "P2 · S2 · ..."; the page's
# parser owns the marker (development_workspace.split_severity / SEVERITY_WORDS). Optional for now; shown when set.
SEVERITIES = tuple(_PAGE.SEVERITY_WORDS)
NO_SEVERITY = "none"
SEVERITY_HELP = "impact: " + "; ".join(f"{k} {v}" for k, v in _PAGE.SEVERITY_WORDS.items())


def with_severity(title: str, severity: str | None) -> str:
    """The title with its severity marker set to ``severity`` (S1-S3) right after the priority prefix, or removed
    (``none``); None leaves the title as it is."""
    if severity is None:
        return title
    sev = severity.strip().upper()
    if sev != NO_SEVERITY.upper() and sev not in SEVERITIES:
        raise SystemExit(f"--severity {severity!r}: one of {', '.join(SEVERITIES)} "
                         f"({'; '.join(f'{k} {v}' for k, v in _PAGE.SEVERITY_WORDS.items())}) or {NO_SEVERITY}")
    prefix, _, rest = _PAGE.split_severity(title)
    return f"{prefix}{sev} · {rest}" if sev in SEVERITIES else f"{prefix}{rest}"


def update_item(elements, item_id: str, *, status=None, sha=None, owner=None, reviewer=None, title=None,
                details=None, note=None, severity=None, check=None) -> dict:
    it = find(elements, item_id)
    if owner is not None and it["kind"] in TASK_KINDS:
        owner = task_owner(owner)
    pos = next(i for i, e in enumerate(elements) if e.get("item") is it)
    layout = _layout_at(elements, pos)
    for field, value in (("status", status), ("owner", owner), ("reviewer", reviewer), ("title", title),
                         ("details", details)):
        if value is not None:
            if field not in layout:
                raise SystemExit(f"{item_id}'s table has no {field} column")
            it[field] = cell_text(value, f"--{field}")
    if severity is not None:
        it["title"] = with_severity(it.get("title", ""), severity)
    if sha:
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            raise SystemExit("--sha: a git commit id (7-40 hex characters)")
        it["status"] = f"{it.get('status', '').rstrip()}; {sha}".lstrip("; ")
    if note:
        it["details"] = (it.get("details", "").rstrip() + " " + cell_text(note, "--note")).strip()
    if check == "":
        it.pop("check", None)
    elif check is not None:
        it["check"] = check
    it.pop("raw", None)          # an edited row is rendered regularly from its fields
    return it


def is_open(it: dict) -> bool:
    return it["kind"] in ("T", "C", "RV") and state(it.get("status", "")) not in ("DONE", "DEFERRED")


# --------------------------------------------------------------------------------------------- CLI

def _short(it: dict, width: int = 70) -> str:
    title = it.get("title", "")
    return f"{it['id']:7} {it.get('owner', ''):8} {state(it.get('status', '')):11} " \
           f"{title[:width] + ('…' if len(title) > width else '')}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.py", description="The task database (T-908); BOARD.md is generated.")
    ap.add_argument("--root", default=str(REPO), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="list tickets (default: open tickets)")
    p.add_argument("--all", action="store_true"); p.add_argument("--open", action="store_true")
    p.add_argument("--owner"); p.add_argument("--state"); p.add_argument("--kind")
    p = sub.add_parser("show"); p.add_argument("id")
    p = sub.add_parser("add")
    p.add_argument("--kind", default="T", choices=["T", "R", "D"]); p.add_argument("--title", required=True)
    p.add_argument("--owner", default="Claude"); p.add_argument("--status", default="TODO")
    p.add_argument("--details", default=""); p.add_argument("--test"); p.add_argument("--reviewer")
    p.add_argument("--after"); p.add_argument("--severity", help=SEVERITY_HELP)
    p.add_argument("--check", help="T-2685: the ticket's live check as JSON (scripts/live_checks.py)")
    p = sub.add_parser("update"); p.add_argument("id")
    for flag in ("status", "sha", "owner", "reviewer", "title", "details", "note"):
        p.add_argument(f"--{flag}")
    p.add_argument("--severity", help=SEVERITY_HELP + f"; {NO_SEVERITY} removes it")
    p.add_argument("--check", help=f"T-2685: the ticket's live check as JSON (scripts/live_checks.py); {NO_CHECK} removes it")
    p = sub.add_parser("export"); p.add_argument("--check", action="store_true")
    p.add_argument("--discard-hand-edits", action="store_true")
    p = sub.add_parser("import"); p.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    board = Board(Path(a.root))

    if a.cmd == "import":
        elements = board.import_markdown(force=a.force)
        print(f"imported {len(_items(elements))} rows from {MD_REL} into {DB_REL}; wrote {JSON_REL}; "
              f"{MD_REL} unchanged byte for byte")
        return 0
    if a.cmd == "export":
        return board.export(check=a.check, discard_hand_edits=a.discard_hand_edits)
    if a.cmd in ("list", "show"):
        elements = board.read()
        if a.cmd == "show":
            it = find(elements, a.id)
            for k in _ITEM_KEYS:
                if it.get(k) not in (None, ""):
                    print(f"{k:10} {json.dumps(it[k], ensure_ascii=False) if k == 'check' else it[k]}")
            return 0
        rows = _items(elements)
        if a.kind:
            rows = [r for r in rows if r["kind"] == a.kind]
        elif not a.all:
            rows = [r for r in rows if is_open(r)]
        if a.owner:
            rows = [r for r in rows if r.get("owner", "").lower() == a.owner.lower()]
        if a.state:
            rows = [r for r in rows if state(r.get("status", "")) == a.state.upper()]
        for r in rows:
            print(_short(r))
        print(f"{len(rows)} rows")
        return 0
    check = parse_check(a.check) if a.cmd in ("add", "update") else None   # validated before the board is opened
    if a.cmd == "add":
        new_id = board.mutate(lambda els: add_item(board.root, els, kind=a.kind, title=a.title, owner=a.owner,
                                                   status=a.status, details=a.details, reviewer=a.reviewer,
                                                   test=a.test, after=a.after, severity=a.severity,
                                                   check=check or None))
        print(f"added {new_id}; {MD_REL} regenerated")
    else:
        board.mutate(lambda els: update_item(els, a.id, status=a.status, sha=a.sha, owner=a.owner,
                                             reviewer=a.reviewer, title=a.title, details=a.details, note=a.note,
                                             severity=a.severity, check=check))
        print(f"updated {a.id}; {MD_REL} regenerated")
    for line in wip_warnings(counted_tickets(board.md.read_text(encoding="utf-8"))):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
