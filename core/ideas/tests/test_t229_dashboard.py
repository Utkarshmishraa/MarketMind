"""T-229 batch 2 (R-074), T-1645: static checks of the Desk's scripts (no browser needed). The old framed Desk page and
its scripts are deleted (owner 24 Oct 2026); what is left are the shared Desk modules (T-1745: core/web/lib/desk-logic, pure
logic the React Desk imports) and the React Desk itself (core/web/components/desk).

Decision support only: no file names an order call, and every file keeps LF endings.
"""
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[2] / "web" / "lib" / "desk-logic"
REACT_DESK = Path(__file__).resolve().parents[2] / "web" / "components" / "desk"
FILES = sorted(DASHBOARD.glob("*.js")) + sorted(REACT_DESK.glob("*.js*"))


def test_no_order_calls_and_lf_endings():
    assert len(FILES) > 10
    for path in FILES:
        raw = path.read_bytes()
        assert b"\r\n" not in raw, path.name
        text = raw.decode("utf-8")
        for word in ("place_order", "modify_order", "cancel_order"):
            assert word not in text, (path.name, word)


def test_only_the_shared_modules_are_in_the_desk_logic_folder():
    """T-1645: the old Desk page (index.html, desk-v2.js, its CSS and panel scripts) stays deleted; T-1745: the shared
    modules moved into the web app and the Orchestrator's dashboard folder is gone."""
    assert not (Path(__file__).resolve().parents[1] / "dashboard").exists()
    names = {p.name for p in DASHBOARD.iterdir()}
    # T-3266: the old Desk's own modules (the view, tour, AI note, NIFTY watch, size, against-the-plan, quick view and
    # confirmation blocks) are deleted with it; what is left is read by Charts, Trades, Backtest and the shell
    assert names == {"alerts-fx.js", "desk-day.js", "desk-format.js", "entry-alert-view.js", "desk-model.js", "desk-poll.js",
                     "desk-review.js", "desk-rows.js",
                     "fmt-core.js",   # T-1724: the small formatter split the alert rules and the test-mode hook read
                     "desk-format-core.js", "desk-sources.js"}   # T-2288: the formatters the Desk list row model (Charts list) reads
