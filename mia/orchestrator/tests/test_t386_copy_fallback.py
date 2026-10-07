"""T-386: the desk's Copy Kite symbol button works on the plain-HTTP LAN page (no navigator.clipboard there)."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "dashboard" / "ideas-view.js").read_text(encoding="utf-8")


def test_copy_falls_back_to_execcommand_when_the_page_is_not_secure():
    assert "window.isSecureContext" in SRC
    assert "document.execCommand('copy')" in SRC
    assert "createElement('textarea')" in SRC


def test_copy_labels_are_plain_ascii():
    assert "Selected — Ctrl+C" not in SRC and "'Select + Ctrl+C'" in SRC
