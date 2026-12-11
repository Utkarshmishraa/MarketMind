"""T-2360 (owner 30 Oct 2026: "tickets should be priorities and assigned severity"): `scripts/tasks.py add|update
--severity S1|S2|S3` puts the severity next to the priority as the title marker "P2 · S2 · ...", stored in
docs/board.json (no schema change: the marker is in the title cell) and rendered in docs/BOARD.md; `none` removes it.
Every test works on a temp board (a fixture, or a COPY of the committed board): the real board is never written.
Fails on the old tasks.py (no --severity)."""
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tasks_t2360", ROOT / "scripts" / "tasks.py")
tasks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tasks)

BOARD = """# Board

## Tasks

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | P2 · First | Claude | TODO | Plain. |
| T-002 | Second, no priority | Claude | TODO | Plain. |
"""


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs" / "board-archive").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(BOARD, encoding="utf-8", newline="")
    tasks.Board(root).import_markdown()
    return root


def cli(root: Path, *args: str) -> int:
    return tasks.main(["--root", str(root), *args])


def titles(root: Path) -> dict:
    return {it["id"]: it["title"] for it in tasks._items(tasks.Board(root).read())}


def test_add_and_update_set_replace_and_remove_the_severity_after_the_priority(tmp_path):
    root = make_root(tmp_path)
    assert cli(root, "add", "--title", "P1 · Desk shows a stale quote", "--severity", "s1") == 0
    assert cli(root, "update", "T-001", "--severity", "S2") == 0
    assert cli(root, "update", "T-002", "--severity", "S3") == 0
    got = titles(root)
    assert got == {"T-001": "P2 · S2 · First", "T-002": "S3 · Second, no priority", "T-003": "P1 · S1 · Desk shows a stale quote"}
    assert cli(root, "update", "T-001", "--severity", "S3") == 0          # replaced, never doubled
    assert cli(root, "update", "T-003", "--severity", "none") == 0        # removed
    got = titles(root)
    assert got["T-001"] == "P2 · S3 · First" and got["T-003"] == "P1 · Desk shows a stale quote"
    md = (root / "docs" / "BOARD.md").read_text(encoding="utf-8")
    assert "| T-001 | P2 · S3 · First |" in md
    assert json.loads((root / "docs" / "board.json").read_text(encoding="utf-8"))["schema"] == tasks.SCHEMA_VERSION
    assert tasks.consistency_problems(root) == []
    # the page parser reads it back (one rule)
    rows = {r["id"]: r for r in tasks._PAGE.parse_tracker(md)}
    assert rows["T-001"]["severity"] == "S3" and rows["T-003"]["severity"] is None


def test_an_unknown_severity_is_refused_and_nothing_is_written(tmp_path):
    root = make_root(tmp_path)
    before = (root / "docs" / "board.json").read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        cli(root, "update", "T-001", "--severity", "S4")
    assert "S1, S2, S3" in str(exc.value)
    assert (root / "docs" / "board.json").read_text(encoding="utf-8") == before


def test_round_trip_on_a_copy_of_the_committed_board_keeps_every_other_row(tmp_path):
    root = tmp_path / "copy"
    (root / "docs").mkdir(parents=True)
    for name in ("board.json", "BOARD.md"):
        shutil.copy(ROOT / "docs" / name, root / "docs" / name)
    if (ROOT / "docs" / "board-archive").is_dir():
        shutil.copytree(ROOT / "docs" / "board-archive", root / "docs" / "board-archive")
    committed = (ROOT / "docs" / "board.json").read_text(encoding="utf-8")
    assert cli(root, "add", "--title", "P2 round trip row", "--details", "x") == 0   # the committed board may hold no ticket
    before = (root / "docs" / "board.json").read_text(encoding="utf-8").splitlines()
    target = next(json.loads(line.rstrip(","))["item"] for line in before
                  if line.startswith('{"item": {"id": "T-') and '"status": "TODO' in line)
    assert cli(root, "update", target["id"], "--severity", "S2") == 0
    after = (root / "docs" / "board.json").read_text(encoding="utf-8").splitlines()
    changed = [(a, b) for a, b in zip(before, after) if a != b]
    assert len(before) == len(after)
    # only the ticket's own line (its title) and the generated status stamp change
    assert all(b.startswith('{"status":') or f'"id": "{target["id"]}"' in b for _, b in changed), changed
    title = next(it["title"] for it in tasks._items(tasks.Board(root).read()) if it["id"] == target["id"])
    prefix, severity, rest = tasks._PAGE.split_severity(title)
    assert severity == "S2" and rest == tasks._PAGE.split_severity(target["title"])[2]
    assert tasks.consistency_problems(root) == []
    assert (ROOT / "docs" / "board.json").read_text(encoding="utf-8") == committed   # the real board untouched
