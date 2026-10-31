"""T-386: the desk's Copy Kite symbol button works on the plain-HTTP LAN page (no navigator.clipboard there).

Follow-up (CURRENT_STATE 7 Oct, "the Kite symbol copy can still paste garbled text"): the Desk uses ONE helper in
desk-format.js (copyPlainText + kiteSymbolText); behaviour is tested in core/tests/test_t386_copy.js (node --test).
"""
from pathlib import Path

DASH = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic"
FMT = (DASH / "desk-format.js").read_text(encoding="utf-8")
# T-1645: the Desk is the React Desk (the old desk-v2.js is deleted)
DESK = "\n".join(p.read_text(encoding="utf-8") for p in sorted((Path(__file__).resolve().parents[2] / "web" / "components" / "desk").glob("*.js*")))


def test_copy_falls_back_to_execcommand_when_the_page_is_not_secure():
    assert "win.isSecureContext" in FMT
    assert "doc.execCommand('copy')" in FMT
    assert "createElement('textarea')" in FMT


def test_the_desk_uses_the_shared_helper_and_the_clean_symbol():
    for src in (DESK,):
        assert "copyPlainText(" in src and "kiteSymbolText(" in src   # DeskKeys.jsx (key c), via desk-core F
        assert "document.execCommand(" not in src and "clipboard.writeText(" not in src   # no second, diverging copy path


def test_copy_labels_are_plain_ascii():
    assert "Selected — Ctrl+C" not in DESK
    assert "'Copy failed - select and copy'" in FMT
