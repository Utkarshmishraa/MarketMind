"""T-908 (R-109, owner 17 Oct: "db should be the single source of truth"): the board is the task database.

The release gate runs this file. Its archive has no git-ignored `.collaboration/tasks.sqlite3`, so the gate checks the
committed dump of that database: docs/BOARD.md must be exactly the rendering of docs/board.json, and docs/board.json
must load into SQLite and dump back byte for byte. A hand edit of either file fails here.
"""
import concurrent.futures
import importlib.util
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "tasks.py"
spec = importlib.util.spec_from_file_location("tasks_t908", SCRIPT)
tasks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tasks)

NOW = datetime(2026, 10, 17, 21, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))

FIXTURE = """# Board

Intro line with a T-015 mention.
<!-- status:start -->
**Status at a glance** — generated 01 Oct 2026 09:00 IST (after `abc1234`) by `python scripts/board_summary.py`; do not edit by hand.

| Owner | IN PROGRESS | IN REVIEW | BLOCKED | TODO | DONE |
|---|---|---|---|---|---|
| **All (1)** | **0** | **0** | **0** | **1** | **0** |
<!-- status:end -->

## Section A

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | First | Claude | TODO | Plain. |
| T-002 | Pipe in code `a|b` and escaped \\| pipe | Codex | IN REVIEW; abc1234 | x |
| T-003 | No trailing pipe | Claude | IN PROGRESS | text without end
| T-004 | Too many cells | Claude | BLOCKED | a | b | c |
|  T-007 | Odd spacing  | Claude | TODO | kept verbatim |

## Section B

| ID | Task | Owner | Reviewer | Status | Scope / acceptance |
| T-005 | Row before the separator | Claude | — | TODO | y |
|---|---|---|---|---|---|
| T-006 | Short row | User | — |
| T-001 | A duplicate id stays a verbatim line | Claude | — | DONE | z |


## Requirements

| ID | Requirement | Owner | Status | Tasks |
|---|---|---|---|---|
| R-002 | A rule | Claude (user) | ACTIVE | T-001 |
"""


def make_root(tmp_path: Path, board: str = FIXTURE) -> Path:
    root = tmp_path / "repo"
    (root / "docs" / "board-archive").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(board, encoding="utf-8", newline="")
    (root / "docs" / "board-archive" / "2026-10.md").write_text("| T-020 | archived | Claude | DONE | x |\n",
                                                                encoding="utf-8")
    return root


def md(root: Path) -> str:
    return (root / "docs" / "BOARD.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------------------------- the release-gate guard

def test_board_md_is_the_rendering_of_the_task_database():
    """The committed board text is the rendering of the committed database dump; nothing else is a source."""
    assert tasks.consistency_problems(ROOT) == []


def test_committed_dump_loads_into_sqlite_and_dumps_back_byte_for_byte(tmp_path):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    for name in ("board.json", "BOARD.md"):
        shutil.copy(ROOT / "docs" / name, root / "docs" / name)
    elements = tasks.Board(root).read()
    assert tasks.dump_json(elements) == (ROOT / "docs" / "board.json").read_text(encoding="utf-8")
    with sqlite3.connect(root / ".collaboration" / "tasks.sqlite3") as conn:
        assert conn.execute("SELECT value FROM board_meta WHERE key='schema_version'").fetchone()[0] == str(tasks.SCHEMA_VERSION)
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("SELECT count(*) FROM board_items").fetchone()[0] == len(list(tasks._items(elements)))


def test_the_hand_edited_summary_script_is_retired():
    """board_summary.py edited BOARD.md in place; its status block is now generated from the database."""
    assert not (ROOT / "scripts" / "board_summary.py").exists()


def test_current_board_markdown_round_trips(tmp_path):
    """import(BOARD.md) then export reproduces the live board exactly, through JSON and SQLite."""
    text = (ROOT / "docs" / "BOARD.md").read_text(encoding="utf-8")
    root = make_root(tmp_path, text)
    tasks.Board(root).import_markdown()
    assert md(root) == text
    assert tasks.render_board(tasks.Board(root).read()) == text


# --------------------------------------------------------------------------------------------- import (lossless)

def test_import_is_lossless_and_keeps_irregular_rows_verbatim(tmp_path):
    root = make_root(tmp_path)
    elements = tasks.Board(root).import_markdown()
    assert md(root) == FIXTURE
    items = {e["item"]["id"]: e["item"] for e in elements if "item" in e}
    assert set(items) == {"T-001", "T-002", "T-003", "T-004", "T-005", "T-006", "T-007", "R-002"}
    assert items["T-002"]["title"] == "Pipe in code `a|b` and escaped \\| pipe" and "raw" not in items["T-002"]
    assert items["T-004"]["extra"] == ["b", "c"] and items["T-004"]["details"] == "a"
    assert items["T-006"]["cell_count"] == 4 and items["T-006"]["reviewer"] == "—"
    assert items["T-003"]["raw"].endswith("text without end") and items["T-007"]["raw"].startswith("|  T-007")
    assert items["T-005"]["reviewer"] == "—" and items["R-002"]["details"] == "T-001"
    assert sum(1 for e in elements if e.get("line", "").startswith("| T-001 | A duplicate")) == 1
    js = (root / "docs" / "board.json").read_text(encoding="utf-8")
    assert json.loads(js)["schema"] == tasks.SCHEMA_VERSION and tasks.dump_json(tasks.load_json(js)) == js
    # one board element per line: a ticket change is a one-line diff
    assert sum(1 for line in js.splitlines() if line.startswith('{"item"')) == len(items)


def test_import_refuses_to_replace_an_existing_database(tmp_path):
    root = make_root(tmp_path)
    tasks.Board(root).import_markdown()
    with pytest.raises(SystemExit, match="already exists"):
        tasks.Board(root).import_markdown()


def test_a_stale_status_block_is_kept_at_import_then_generated_by_export(tmp_path):
    root = make_root(tmp_path)
    tasks.Board(root).import_markdown()
    assert any("verbatim copy" in p for p in tasks.consistency_problems(root))
    assert tasks.Board(root).export(now=NOW) == 0
    assert tasks.consistency_problems(root) == []
    text = md(root)
    assert "generated 17 Oct 2026 21:05 IST by `python scripts/tasks.py`; do not edit by hand." in text
    # the page's own counting rule: 7 ticket rows (the duplicate T-001 line is not a second ticket; T-006 has no
    # status cell and counts as TODO)
    assert "| **All (7)** | **1** | **1** | **1** | **4** | **0** |" in text
    assert "**In Progress:** T-003 (Claude)" in text and "**Blocked:** T-004 (Claude)" in text


# --------------------------------------------------------------------------------------------- writes

def test_update_writes_the_database_and_regenerates_the_board(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.import_markdown()
    board.mutate(lambda els: tasks.update_item(els, "T-001", status="IN REVIEW; built 17 Oct", sha="0123abcd",
                                               note="Root cause: x | y."), now=NOW)
    assert "| T-001 | First | Claude | IN REVIEW; built 17 Oct; 0123abcd | Plain. Root cause: x \\| y. |" in md(root)
    with sqlite3.connect(root / ".collaboration" / "tasks.sqlite3") as conn:
        assert conn.execute("SELECT status FROM board_items WHERE id='T-001'").fetchone()[0] \
            == "IN REVIEW; built 17 Oct; 0123abcd"
    board.mutate(lambda els: tasks.update_item(els, "T-003", owner="Codex"), now=NOW)
    assert "| T-003 | No trailing pipe | Codex | IN PROGRESS | text without end |" in md(root)  # edited: regular
    assert tasks.consistency_problems(root) == []


def test_add_takes_the_next_free_id_including_archive_and_mentions(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.import_markdown()
    new = board.mutate(lambda els: tasks.add_item(root, els, title="New work", details="Do it.",
                                                  test="pytest -q tests/ops/test_x.py"), now=NOW)
    assert new == "T-021"    # T-020 is archived: ids are never reused
    lines = md(root).split("\n")
    i = lines.index("| T-021 | New work | Claude | TODO | Do it. Test: `pytest -q tests/ops/test_x.py`. |")
    assert lines[i - 1].startswith("|  T-007")   # after the highest T row
    req = board.mutate(lambda els: tasks.add_item(root, els, kind="R", title="Another rule", owner="Claude (user)",
                                                  status="ACTIVE", details="T-021"), now=NOW)
    assert req == "R-003" and "| R-003 | Another rule | Claude (user) | ACTIVE | T-021 |" in md(root)
    rev = board.mutate(lambda els: tasks.add_item(root, els, title="Reviewed", after="T-005", reviewer="Claude"),
                       now=NOW)
    assert f"| {rev} | Reviewed | Claude | Claude | TODO |  |" in md(root)
    assert tasks.consistency_problems(root) == []


def test_a_hand_edit_of_the_board_is_refused_and_caught(tmp_path):
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.import_markdown()
    board.export(now=NOW)
    edited = md(root).replace("| T-001 | First | Claude | TODO |", "| T-001 | First | Claude | DONE |")
    (root / "docs" / "BOARD.md").write_text(edited, encoding="utf-8", newline="")
    assert any("not the rendering" in p for p in tasks.consistency_problems(root))
    with pytest.raises(SystemExit, match="edited by hand"):
        board.mutate(lambda els: tasks.update_item(els, "T-002", owner="Claude"), now=NOW)
    assert md(root) == edited            # nothing written
    with pytest.raises(SystemExit, match="differs from the database"):
        board.export(now=NOW)
    js = root / "docs" / "board.json"
    js.write_text(js.read_text(encoding="utf-8").replace('"First"', '"First"  '), encoding="utf-8")
    assert any("canonical" in p for p in tasks.consistency_problems(root))


def test_a_pulled_dump_rebuilds_the_database(tmp_path):
    """After a git pull the committed dump is newer than the local database: the database follows the dump."""
    root = make_root(tmp_path)
    board = tasks.Board(root)
    board.import_markdown()
    board.export(now=NOW)
    js = root / "docs" / "board.json"
    elements = tasks.load_json(js.read_text(encoding="utf-8"))
    next(e for e in elements if e.get("item", {}).get("id") == "T-001")["item"]["owner"] = "Codex"
    js.write_text(tasks.dump_json(elements), encoding="utf-8", newline="")
    (root / "docs" / "BOARD.md").write_text(tasks.render_board(elements), encoding="utf-8", newline="")
    assert tasks.find(board.read(), "T-001")["owner"] == "Codex"
    board.mutate(lambda els: tasks.update_item(els, "T-002", owner="User"), now=NOW)
    assert "| T-001 | First | Codex |" in md(root) and "| Codex | IN REVIEW; abc1234 |" not in md(root)


def test_concurrent_cli_writers_never_lose_a_row(tmp_path):
    root = make_root(tmp_path)
    tasks.Board(root).import_markdown()

    def add(n):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), "add", "--title", f"Parallel {n}"],
                              capture_output=True, text=True, timeout=120)

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(add, range(4)))
    assert all(r.returncode == 0 for r in results), [r.stderr for r in results]
    ids = sorted(r.stdout.split()[1].rstrip(";") for r in results)
    assert ids == ["T-021", "T-022", "T-023", "T-024"]
    assert all(f"Parallel {n}" in md(root) for n in range(4)) and tasks.consistency_problems(root) == []


def test_cli_list_show_and_check(tmp_path):
    root = make_root(tmp_path)
    run = lambda *a: subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *a],  # noqa: E731
                                    capture_output=True, text=True, timeout=120)
    assert run("import").returncode == 0
    assert run("export", "--check").returncode == 1          # status block still verbatim
    assert run("export").returncode == 0 and run("export", "--check").returncode == 0
    out = run("list").stdout
    assert "T-003" in out and "R-002" not in out and "7 rows" in out
    assert "1 rows" in run("list", "--state", "blocked").stdout
    assert "title      First" in run("show", "T-001").stdout
    bad = run("update", "T-001", "--sha", "not-a-sha")
    assert bad.returncode != 0 and "git commit id" in bad.stderr


def test_wip_limits_warn_never_fail():
    """T-481 (UD-8, PMO 3.3), folded in from board_summary.py."""
    rows = lambda p, r: [{"status": "IN PROGRESS"}] * p + [{"status": "IN REVIEW"}] * r  # noqa: E731
    assert tasks.wip_warnings(rows(2, 5)) == []
    warns = tasks.wip_warnings(rows(3, 6))
    assert len(warns) == 2 and "IN PROGRESS: 3" in warns[0] and "IN REVIEW: 6" in warns[1]


def test_t908_recurring_and_deferred_states_are_read_correctly():
    """RECURRING is a tag before the real status; DEFERRED parks a ticket (not open work)."""
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location("tasks_cli", Path(__file__).resolve().parents[2] / "scripts" / "tasks.py")
    mod = importlib.util.module_from_spec(spec); sys.modules["tasks_cli"] = mod; spec.loader.exec_module(mod)
    assert mod.state("RECURRING; IN REVIEW; rebuilt 17 Oct") == "IN REVIEW"
    assert mod.state("DEFERRED to 15 Nov 2026 (owner); was: TODO") == "DEFERRED"
    assert mod.is_open({"kind": "T", "status": "DEFERRED to 15 Nov"}) is False


def test_board_rename_retries_while_a_reader_holds_the_file(tmp_path, monkeypatch):
    # T-2358 (30 Oct 07:10, WinError 5): the live server reads BOARD.md through its bind; a rename over a file that is
    # open fails on Windows, so the write is retried a few times, and a lasting failure leaves no .tmp behind
    target = tmp_path / "BOARD.md"
    target.write_text("old", encoding="utf-8")
    real, calls, waits = tasks.os.replace, [], []

    def held_twice(src, dst):
        calls.append(dst)
        if len(calls) <= 2:
            raise PermissionError(5, "Access is denied")
        real(src, dst)

    monkeypatch.setattr(tasks.os, "replace", held_twice)
    tasks._atomic_write(target, "new", wait=waits.append)
    assert target.read_text(encoding="utf-8") == "new" and len(calls) == 3 and len(waits) == 2

    monkeypatch.setattr(tasks.os, "replace", lambda src, dst: (_ for _ in ()).throw(PermissionError(5, "Access is denied")))
    with pytest.raises(SystemExit, match="export --discard-hand-edits"):
        tasks._atomic_write(target, "newer", wait=waits.append)
    assert target.read_text(encoding="utf-8") == "new" and not (tmp_path / "BOARD.md.tmp").exists()
