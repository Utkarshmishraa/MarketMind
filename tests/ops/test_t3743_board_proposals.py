"""T-3743: the DONE-proposal list from recorded live-check evidence (scripts/board_proposals.py). Evidence files and the
board are fixtures; the live build and the git ancestry are injected, so nothing here needs git, Docker or the live app.
The old way was the lead reading the evidence files by hand and typing one `tasks.py update` per ticket."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

from test_t1661_perf_capture import TASKS, items as board_items, repo, tasks_in  # noqa: F401 (repo: fixture)

pytestmark = pytest.mark.usefixtures("git_sandbox")
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("board_proposals_t3743", ROOT / "scripts" / "board_proposals.py")
bp = importlib.util.module_from_spec(spec)
sys.modules["board_proposals_t3743"] = bp
spec.loader.exec_module(bp)

TODAY = date(2026, 11, 19)
BUILD = {"web": "9cc2dd05", "ideas": "9cc2dd05"}


def write(folder: Path, name: str, *rows: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n", encoding="utf-8")


def item(ticket: str, status: str) -> dict:
    return {"id": ticket, "title": f"title of {ticket}", "status": status}


def state_of(it: dict) -> str:
    return "IN REVIEW" if it["status"].startswith("IN REVIEW") else "TODO" if it["status"].startswith("TODO") else "DONE"


def deployed(it: dict, check: dict, build: dict, contains) -> tuple[bool, str]:
    found = re.findall(r"\b[0-9a-f]{7,40}\b", it["status"])
    if not found:
        return False, "no commit on the ticket"
    sha = found[-1]
    return (True, f"{sha} in the live build") if contains(sha, build["web"]) else (False, f"{sha} not in the live web build")


def test_both_evidence_formats_are_read_and_old_or_unknown_rows_are_left_out(tmp_path):
    write(tmp_path, "2026-11-19.jsonl",
          {"ticket": "T-1", "kind": "http", "result": "PASS", "detail": "answers 200", "time_ist": "10:00:00", "day": "2026-11-19"},
          {"ticket": "T-2", "result": "MAYBE", "day": "2026-11-19"})
    write(tmp_path, "2026-11-18-session-checks.jsonl", {"id": "T-3", "result": "FAIL", "evidence": "p95 998 ms over 500"})
    write(tmp_path, "2026-11-01.jsonl", {"ticket": "T-4", "result": "PASS", "day": "2026-11-01"})   # older than the window
    rows = bp.read_evidence(tmp_path, date(2026, 11, 16), TODAY)
    assert [(r["ticket"], r["result"], r["day"]) for r in rows] == [("T-3", "FAIL", "2026-11-18"), ("T-1", "PASS", "2026-11-19")]
    assert rows[1]["text"] == "answers 200" and rows[0]["text"] == "p95 998 ms over 500"


def test_the_newest_row_of_a_ticket_wins_a_later_fail_beats_an_earlier_pass(tmp_path):
    rows = [{"ticket": "T-1", "result": "PASS", "day": "2026-11-18", "time": "", "text": "", "source": "a:1"},
            {"ticket": "T-1", "result": "FAIL", "day": "2026-11-19", "time": "09:30:00", "text": "", "source": "b:1"},
            {"ticket": "T-2", "result": "WAIT", "day": "2026-11-19", "time": "09:30:00", "text": "", "source": "b:2"},
            {"ticket": "T-2", "result": "PASS", "day": "2026-11-19", "time": "09:40:00", "text": "ok", "source": "b:3"}]
    newest = bp.newest_by_ticket(rows)
    assert newest["T-1"]["result"] == "FAIL" and newest["T-2"]["result"] == "PASS"


def test_a_deployed_pass_is_ready_every_other_case_says_why_and_is_never_proposed():
    items = [item("T-1", "IN REVIEW; abcdef123"), item("T-2", "IN REVIEW; 1111111"), item("T-3", "IN REVIEW; abcdef123"),
             item("T-4", "TODO; abcdef123"), item("T-5", "IN REVIEW; abcdef123"), item("T-6", "IN REVIEW")]
    row = lambda t, r: {"ticket": t, "result": r, "day": "2026-11-19", "time": "10:00:00", "text": "ok", "source": "2026-11-19.jsonl:1"}
    newest = {t: row(t, r) for t, r in (("T-1", "PASS"), ("T-2", "PASS"), ("T-3", "FAIL"), ("T-4", "PASS"), ("T-5", "WAIT"),
                                        ("T-6", "PASS"), ("T-9", "PASS"))}
    result = bp.propose(items, newest, BUILD, state_of=state_of, deployed=deployed,
                        contains=lambda commit, live: commit.startswith("abc"))
    assert [e["id"] for e in result["ready"]] == ["T-1"]
    assert [e["id"] for e in result["not_live"]] == ["T-2", "T-6"]
    assert result["not_live"][0]["why"] == "1111111 not in the live web build" and result["not_live"][1]["why"] == "no commit on the ticket"
    assert [e["id"] for e in result["failed"]] == ["T-3"]
    assert sorted(e["id"] for e in result["other"]) == ["T-4", "T-5"]     # T-9 is not on the board: left out
    assert result["ready"][0]["note"].startswith("Live check 19 Nov (board_proposals.py, AUTO 2026-11-19.jsonl:1): ok; abcdef123 in the live build")


def test_the_report_lists_each_group_and_the_one_apply_command():
    result = {"ready": [{"id": "T-1", "title": "t", "why": "abc in the live build",
                         "row": {"day": "2026-11-19", "text": "answers 200"}}],
              "not_live": [], "failed": [{"id": "T-3", "title": "t3", "why": "the newest check FAILED (x:1)", "row": {}}], "other": []}
    text = bp.render(result, TODAY, BUILD)
    assert "Live build: ideas 9cc2dd05, web 9cc2dd05" in text and "## READY" in text and "(1)" in text
    assert "- T-1 t: abc in the live build" in text and "evidence 2026-11-19: answers 200" in text
    assert "## FAILED" in text and "board_proposals.py apply --confirm" in text


def test_apply_moves_only_ready_tickets_and_refuses_a_named_one_that_is_not_ready():
    result = {"ready": [{"id": "T-1", "note": "n1"}, {"id": "T-7", "note": "n7"}], "not_live": [], "failed": [], "other": []}
    calls = []
    run = lambda t, n: (calls.append((t, n)) or (t != "T-7", "write failed"))
    closed, refused = bp.apply_ready(result, [], run)
    assert closed == ["T-1"] and refused == ["T-7: write failed"] and calls == [("T-1", "n1"), ("T-7", "n7")]
    calls.clear()
    closed, refused = bp.apply_ready(result, ["T-1", "T-5"], run)
    assert closed == ["T-1"] and refused == ["T-5: not READY (see done-proposals.md)"] and calls == [("T-1", "n1")]


def test_apply_without_confirm_changes_nothing(tmp_path, capsys, repo):
    assert bp.main(["apply", "--root", str(repo), "--day", "2026-11-19"]) == 2
    assert "refused" in capsys.readouterr().out
    assert [i["status"] for i in board_items(repo)] == ["TODO"]


def test_update_to_done_writes_the_board_through_tasks_py(repo):
    code, out = tasks_in(repo)(repo, ["update", "T-001", "--status", "IN REVIEW; abcdef123"])
    assert code == 0, out
    ok, message = bp.update_to_done("T-001", "Live check 19 Nov (board_proposals.py, AUTO x): ok; abcdef123 in the live build", repo, script=TASKS)
    assert ok, message
    [row] = board_items(repo)
    assert row["status"].startswith("DONE") and "Live check 19 Nov (board_proposals.py" in row["details"]
