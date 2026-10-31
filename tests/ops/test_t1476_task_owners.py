"""T-1476: `scripts/tasks.py add|update` accept only the task owners core/broker's development page accepts.

Before, any `--owner` text went onto the board ("claude-b", "Codex?"), and the development page's owner set
(core/broker/tests/test_development_workspace.py) then failed on the next board read.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tasks_t1476", ROOT / "scripts" / "tasks.py")
tasks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tasks)

BOARD = """# Board

## Tasks

| ID | Task | Owner | Status | Scope / acceptance |
|---|---|---|---|---|
| T-001 | First | Claude | TODO | Plain. |

## Requirements

| ID | Requirement | Owner | Status | Tasks |
|---|---|---|---|---|
| R-001 | A rule | Claude (user) | ACTIVE | T-001 |
"""

SERVER_OWNERS = {"Claude", "Claude B", "Codex", "User"}


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs" / "board-archive").mkdir(parents=True)
    (root / "docs" / "BOARD.md").write_text(BOARD, encoding="utf-8", newline="")
    tasks.Board(root).import_markdown()
    return root


def cli(root: Path, *args: str) -> int:
    return tasks.main(["--root", str(root), *args])


def owners(root: Path) -> dict:
    return {it["id"]: it["owner"] for it in tasks._items(tasks.Board(root).read())}


def test_the_allowed_set_is_the_development_page_set():
    server_test = (ROOT / "core" / "broker" / "tests" / "test_development_workspace.py").read_text(encoding="utf-8")
    assert "{'Claude', 'Claude B', 'Codex', 'User'}" in server_test
    assert set(tasks.TASK_OWNERS) == SERVER_OWNERS


@pytest.mark.parametrize("bad", ["claude-b", "Codex?", "Gemini", "", "Claude, Codex"])
def test_add_refuses_an_unknown_task_owner(tmp_path, bad):
    root = make_root(tmp_path)
    with pytest.raises(SystemExit) as exc:
        cli(root, "add", "--title", "New", "--owner", bad)
    assert "Claude, Claude B, Codex, User" in str(exc.value)
    assert set(owners(root)) == {"T-001", "R-001"}          # nothing written


def test_update_refuses_an_unknown_task_owner(tmp_path):
    root = make_root(tmp_path)
    with pytest.raises(SystemExit):
        cli(root, "update", "T-001", "--owner", "Somebody")
    assert owners(root)["T-001"] == "Claude"


def test_allowed_owners_are_written_in_their_canonical_spelling(tmp_path):
    root = make_root(tmp_path)
    assert cli(root, "add", "--title", "Second", "--owner", "claude  b") == 0
    assert cli(root, "update", "T-001", "--owner", "codex") == 0
    got = owners(root)
    assert got["T-001"] == "Codex" and "Claude B" in got.values()
    assert {o for i, o in got.items() if i.startswith("T-")} <= SERVER_OWNERS


def test_requirement_rows_keep_their_owner_style(tmp_path):
    root = make_root(tmp_path)
    assert cli(root, "add", "--kind", "R", "--title", "Rule", "--owner", "Claude (user)", "--status", "ACTIVE") == 0
    assert list(owners(root).values()).count("Claude (user)") == 2
