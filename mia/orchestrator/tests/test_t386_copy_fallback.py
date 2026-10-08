"""T-386: the desk's Copy Kite symbol button works on the plain-HTTP LAN page (no navigator.clipboard there).

Follow-up (CURRENT_STATE 7 Oct, "the Kite symbol copy can still paste garbled text"): both desks use ONE helper in
desk-format.js (copyPlainText + kiteSymbolText); behaviour is tested in mia/tests/test_t386_copy.js (node --test).
"""
from pathlib import Path

DASH = Path(__file__).resolve().parents[1] / "dashboard"
FMT = (DASH / "desk-format.js").read_text(encoding="utf-8")
IDEAS = (DASH / "ideas-view.js").read_text(encoding="utf-8")
DESK = (DASH / "desk-v2.js").read_text(encoding="utf-8")


def test_copy_falls_back_to_execcommand_when_the_page_is_not_secure():
    assert "win.isSecureContext" in FMT
    assert "doc.execCommand('copy')" in FMT
    assert "createElement('textarea')" in FMT


def test_both_desks_use_the_shared_helper_and_the_clean_symbol():
    for src in (IDEAS, DESK):
        assert "copyPlainText(" in src and "kiteSymbolText(" in src
        assert "document.execCommand(" not in src and "clipboard.writeText(" not in src   # no second, diverging copy path


def test_copy_labels_are_plain_ascii():
    assert "Selected — Ctrl+C" not in IDEAS
    assert "'Copy failed - select and copy'" in FMT
