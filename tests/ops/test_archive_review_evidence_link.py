from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def test_board_archive_t543_review_evidence_link_resolves():
    document = ROOT / "docs/board-archive/2026-10.md"
    text = document.read_text(encoding="utf-8")
    match = re.search(r"\[t543-wrong-side-stops\.md\]\(([^)]+)\)", text)

    assert match, "T-543 should link to its review evidence"
    target = (document.parent / match.group(1).split("#", 1)[0]).resolve()
    assert target.is_file(), f"T-543 review evidence link does not resolve: {match.group(1)}"
