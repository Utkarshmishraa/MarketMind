"""T-1625: the task database records the day each ticket changed status (created, started, built, done).

scripts/tasks.py stamps today's IST date when a write moves a ticket into IN PROGRESS / IN REVIEW / DONE (and the
created date on add); docs/board.json (schema 2) carries the dates; BOARD.md ends with one generated dates table that
the Development page's parser reads. A schema-1 board is migrated with dates backfilled from the git history of
docs/board.json; whatever the first board.json already showed stays unknown (never invented).
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tasks_t1625", ROOT / "scripts" / "tasks.py")
tasks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tasks)
sys.path.insert(0, str(ROOT / "core" / "broker"))
from src.services import development_workspace as page  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 10, 17, 21, 5, tzinfo=IST)

BOARD = """# Board
<!-- status:start -->
**Status at a glance** — generated 17 Oct 2026 09:00 IST by `python scripts/tasks.py`; do not edit by hand.
<!-- status:end -->

## Tasks

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | First | Claude | TODO | a |
| T-002 | Second | Codex | IN REVIEW; abc1234 | b |
| T-003 | Third | Claude | IN PROGRESS | c |
"""


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(BOARD, encoding="utf-8", newline="")
    tasks.Board(root).import_markdown()
    tasks.Board(root).export(now=NOW)
    return root


def md(root):
    return (root / "docs" / "BOARD.md").read_text(encoding="utf-8")


def item(root, item_id):
    return tasks.find(tasks.Board(root).read(), item_id)


# --------------------------------------------------------------------------------------------- stamping

def test_a_status_change_stamps_todays_ist_date(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.mutate(lambda els: tasks.update_item(els, "T-001", status="IN PROGRESS"), now=NOW)
    assert item(root, "T-001")["dates"] == {"started": "2026-10-17"}
    # 19:00 UTC on 24 Oct is already 25 Oct in India: the IST day is stamped
    late = datetime(2026, 10, 24, 19, 0, tzinfo=timezone.utc)
    board.mutate(lambda els: tasks.update_item(els, "T-001", status="RECURRING; IN REVIEW; built"), now=late)
    assert item(root, "T-001")["dates"] == {"started": "2026-10-17", "built": "2026-10-25"}
    board.mutate(lambda els: tasks.update_item(els, "T-002", status="SUPERSEDED by T-001"), now=late)
    assert item(root, "T-002")["dates"] == {"done": "2026-10-25"}


def test_only_a_status_change_stamps_and_re_entry_takes_the_new_day(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.mutate(lambda els: tasks.update_item(els, "T-003", owner="Codex", note="More."), now=NOW)
    board.mutate(lambda els: tasks.update_item(els, "T-003", status="IN PROGRESS; still"), now=NOW)  # same state
    board.mutate(lambda els: tasks.update_item(els, "T-003", sha="0123abcd"), now=NOW)
    assert "dates" not in item(root, "T-003")
    board.mutate(lambda els: tasks.update_item(els, "T-003", status="TODO"), now=NOW)
    board.mutate(lambda els: tasks.update_item(els, "T-003", status="IN PROGRESS"), now=NOW + timedelta(days=2))
    assert item(root, "T-003")["dates"] == {"started": "2026-10-19"}


def test_add_stamps_created_and_its_starting_status(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    a = board.mutate(lambda els: tasks.add_item(root, els, title="New"), now=NOW)
    b = board.mutate(lambda els: tasks.add_item(root, els, title="Started", status="IN PROGRESS"), now=NOW)
    assert item(root, a)["dates"] == {"created": "2026-10-17"}
    assert item(root, b)["dates"] == {"created": "2026-10-17", "started": "2026-10-17"}


# --------------------------------------------------------------------------------------------- export

def test_export_carries_the_dates_in_board_json_and_one_readable_table_in_board_md(tmp_path):
    root = make_root(tmp_path)
    before = md(root)
    board = tasks.Board(root)
    board.mutate(lambda els: tasks.update_item(els, "T-001", status="IN PROGRESS"), now=NOW)
    js = (root / "docs" / "board.json").read_text(encoding="utf-8")
    assert json.loads(js)["schema"] == 2
    line = next(x for x in js.splitlines() if x.startswith('{"item": {"id": "T-001"'))
    assert line.endswith('"dates": {"started": "2026-10-17"}}},')
    text = md(root)
    # the ticket rows are unchanged apart from the status written; the dates are one table at the end
    assert text.startswith(before.split("| T-001")[0].split("<!-- status:start -->")[0])
    assert "| T-001 | First | Claude | IN PROGRESS | a |" in text
    tail = text[text.index(tasks.DATES_START):]
    assert tail.endswith(tasks.DATES_END + "\n") and "## When each ticket changed status" in tail
    assert "| Ticket | Created | Started | Built | Done |" in tail and "| T-001 |  | 2026-10-17 |  |  |" in tail
    assert "T-002" not in tail                      # no known date: no row
    assert tasks.consistency_problems(root) == []
    # the Development page's parser: the dates reach each row; the dates table adds no tickets
    rows = {r["id"]: r for r in page.parse_tracker(text)}
    assert set(rows) == {"T-001", "T-002", "T-003"}
    assert rows["T-001"]["dates"] == {"started": "2026-10-17"} and rows["T-002"]["dates"] == {}
    assert rows["T-001"]["state"] == "IN PROGRESS"
    # BOARD.md alone imports back with the dates (lossless)
    (root / "docs" / "board.json").unlink()
    assert tasks.find(tasks.Board(root).import_markdown(), "T-001")["dates"] == {"started": "2026-10-17"}


def test_database_keeps_the_dates_in_their_own_column(tmp_path):
    root = make_root(tmp_path)
    tasks.Board(root).mutate(lambda els: tasks.update_item(els, "T-002", status="DONE; verified"), now=NOW)
    with sqlite3.connect(root / ".collaboration" / "tasks.sqlite3") as conn:
        assert json.loads(conn.execute("SELECT dates FROM board_items WHERE id='T-002'").fetchone()[0]) \
            == {"done": "2026-10-17"}
        assert conn.execute("SELECT dates FROM board_items WHERE id='T-003'").fetchone()[0] is None


# --------------------------------------------------------------------------------------------- migration

def _git(root, *args, when=None):
    env = {**os.environ}
    if when:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = when
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True, env=env)


def _v1(elements) -> str:
    """docs/board.json as the old tasks.py wrote it: schema 1, no dates."""
    plain = [{"item": {k: v for k, v in e["item"].items() if k != "dates"}} if "item" in e else e for e in elements]
    return tasks.dump_json(plain).replace('{"schema": 2,', '{"schema": 1,', 1)


def test_a_schema_1_board_migrates_with_dates_from_git_history_and_unknown_stays_unknown(tmp_path):
    seed = make_root(tmp_path)
    elements = tasks.load_json((seed / "docs" / "board.json").read_text(encoding="utf-8"))
    root = tmp_path / "migrating"            # a checkout no database has opened yet
    (root / "docs").mkdir(parents=True)
    js, board_md = root / "docs" / "board.json", root / "docs" / "BOARD.md"

    def commit(change, when):
        if change:
            change(elements)
        js.write_text(_v1(elements), encoding="utf-8", newline="")
        board_md.write_text(tasks.render_board([{"item": {k: v for k, v in e["item"].items() if k != "dates"}}
                                                if "item" in e else e for e in elements]), encoding="utf-8",
                            newline="")
        _git(root, "add", "docs")
        _git(root, "commit", "-q", "-m", "board", when=when)

    _git(root, "init", "-q")
    commit(None, "2026-10-17T10:00:00+05:30")                                   # the first board.json
    commit(lambda els: (tasks.update_item(els, "T-001", status="IN PROGRESS"),
                        tasks.add_item(root, els, title="Later")), "2026-10-19T18:00:00+00:00")   # 19 Oct 23:30 IST
    commit(lambda els: (tasks.update_item(els, "T-001", status="DONE; verified"),
                        tasks.update_item(els, "T-002", status="DONE")), "2026-10-20T19:00:00+00:00")  # 21 Oct IST
    assert json.loads(js.read_text(encoding="utf-8"))["schema"] == 1
    # an old database: schema 1, no dates column
    db = root / ".collaboration" / "tasks.sqlite3"
    db.parent.mkdir()
    with sqlite3.connect(db) as conn:
        conn.executescript("CREATE TABLE board_meta(key TEXT PRIMARY KEY, value TEXT);"
                           "CREATE TABLE board_items(id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT, owner TEXT,"
                           " reviewer TEXT, status TEXT, details TEXT, extra TEXT, cell_count INTEGER, id_cell TEXT,"
                           " raw TEXT); INSERT INTO board_meta VALUES ('schema_version', '1');")
    assert any("schema 1" in p for p in tasks.consistency_problems(root))

    assert tasks.Board(root).export(now=NOW) == 0          # the hand-edit guard accepts the board without dates
    got = {it["id"]: it.get("dates", {}) for it in tasks._items(tasks.Board(root).read())}
    assert got["T-001"] == {"started": "2026-10-19", "done": "2026-10-21"}   # created: on the first board, unknown
    assert got["T-002"] == {"done": "2026-10-21"}                            # built before the record: unknown
    assert got["T-003"] == {}                                                # nothing changed: nothing known
    assert got["T-004"] == {"created": "2026-10-19"}
    assert json.loads(js.read_text(encoding="utf-8"))["schema"] == 2 and tasks.consistency_problems(root) == []
    with sqlite3.connect(db) as conn:
        assert "dates" in {r[1] for r in conn.execute("PRAGMA table_info(board_items)")}
    assert "| T-001 |  | 2026-10-19 |  | 2026-10-21 |" in md(root)


def test_without_git_history_nothing_is_invented(tmp_path):
    root = make_root(tmp_path)
    js = root / "docs" / "board.json"
    js.write_text(_v1(tasks.load_json(js.read_text(encoding="utf-8"))), encoding="utf-8", newline="")
    assert tasks.board_history(root) == []
    assert tasks.Board(root).export(now=NOW) == 0
    assert all("dates" not in it for it in tasks._items(tasks.Board(root).read()))
    assert tasks.DATES_START not in md(root)


def test_an_unknown_schema_is_refused():
    with pytest.raises(SystemExit, match="upgrade scripts/tasks.py"):
        tasks.load_json('{"schema": 3, "elements": []}')
