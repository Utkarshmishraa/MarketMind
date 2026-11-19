"""T-4111 (1): the monitor body carries active_read (T-4077: the positions are the last good Tracker read because the
fresh read was slow) but the Desk view did not serve it, so the page could not say 'positions as of 10:12'. The view now
serves `positions` = {state, read_at, words} only then; a view whose positions were just read carries None. Mocked
monitor build, fixed times; fails on the code before (no such key)."""
from __future__ import annotations

from ideas import desk_view
from ideas.tests.test_t3266_desk_view import monitor_result

AS_OF = "2026-11-19T08:00:00+00:00"
QUEUE = {"items": [], "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
         "why_none": {"text": "", "lane_rows": []}}
READ = {"state": "LAST_GOOD", "read_at": "2026-11-19T07:58:12+00:00",
        "words": "positions as of 13:28, the trades service was slow to answer"}


def _view(**extra) -> dict:
    result = monitor_result(queue=QUEUE, alerts=[], waiting=[], active=[], as_of=AS_OF)
    return desk_view.build({**result, **extra}, {"version": "m"})


def test_a_slow_positions_read_is_served_with_its_time_and_words():
    body = _view(active_read=READ)
    assert body["positions"] == {"state": "LAST_GOOD", "read_at": READ["read_at"], "words": READ["words"]}


def test_positions_just_read_serve_nothing_extra():
    assert _view()["positions"] is None
    assert _view(active_read={"state": "LAST_GOOD"})["positions"] is None   # no time, nothing to say
    assert desk_view.build(None, {"version": "m"}, error="down")["positions"] is None


def test_the_view_version_moves_when_the_positions_become_the_last_good_read():
    assert _view()["version"] != _view(active_read=READ)["version"]
