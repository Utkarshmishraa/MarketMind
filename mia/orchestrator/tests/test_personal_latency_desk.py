"""Live 8 Oct 2026 ("UI is showing me data late for my trades"): the desk's personal-trade charts re-read the Tracker
every 60 s, so a new position's charts appeared up to a minute late. 15 s now, through the shared desk poller (paused
while the tab is hidden); the pass-through is a local Tracker database read."""
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "dashboard" / "option-alerts.js").read_text(encoding="utf-8")


def test_desk_personal_charts_poll_every_15_seconds():
    assert "const PERSONAL_POLL_MS = 15000;" in JS
    assert "DESK_POLL.subscribe(PERSONAL_URL, PERSONAL_POLL_MS," in JS
    assert "setInterval(syncPersonalCharts, PERSONAL_POLL_MS)" in JS
    assert "subscribe(PERSONAL_URL, 60000" not in JS and "setInterval(syncPersonalCharts, 60000)" not in JS
