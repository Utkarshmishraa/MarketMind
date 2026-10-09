"""T-481 (UD-8, PMO 3.3): the board summary warns (never fails) when work in progress piles up."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("board_summary", ROOT / "scripts" / "board_summary.py")
bs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bs)


def rows(progress, review):
    return [{"status": "IN PROGRESS"}] * progress + [{"status": "IN REVIEW"}] * review + [{"status": "TODO"}] * 9


def test_within_limits_is_quiet():
    assert bs.wip_warnings(rows(2, 5)) == []


def test_over_limits_warn_with_counts():
    warns = bs.wip_warnings(rows(3, 6))
    assert len(warns) == 2 and all(w.startswith("WARN") for w in warns)
    assert "IN PROGRESS: 3" in warns[0] and "IN REVIEW: 6" in warns[1]


def test_check_exit_code_ignores_wip(monkeypatch, capsys):
    monkeypatch.setattr(bs.sys, "argv", ["board_summary.py", "--check"])
    monkeypatch.setattr(bs, "wip_warnings", lambda _rows: [])
    quiet = bs.main()
    monkeypatch.setattr(bs, "wip_warnings", lambda _rows: ["WARN  IN REVIEW: 99 tickets (limit 5)"])
    noisy = bs.main()
    assert "WARN" in capsys.readouterr().out and noisy == quiet
