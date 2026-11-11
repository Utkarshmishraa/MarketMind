"""MVP-008 (owner 11 Nov 2026): System > Data collection shows the collector's raw capture verdict, and a capture
failure raises the card to act now, so a data failure never looks like a quiet market. Old behaviour: the view had no
raw capture line at all. Fixed data, fixed clock."""
from datetime import datetime, timezone

import shared.session
from ideas.data_collection import build_view, raw_capture_line

FAILURE = {"level": "act", "word": "Data failure", "text": "no Kite connection is open", "checks": [],
           "instruments": {"subscribed": 0, "received": 0},
           "coverage": {"intended": 41220, "subscribed": 0, "received": 0}}
CAPTURING = {"level": "ok", "word": "Capturing", "text": "812,345 updates today from 2,900 of 3,000 subscribed instruments",
             "checks": ["38,220 of 41,220 intended contracts not subscribed (Kite's limit)"],
             "instruments": {"subscribed": 3000, "received": 2900},
             "coverage": {"intended": 41220, "subscribed": 3000, "received": 2900}}


def _view(engine):
    now = datetime(2026, 11, 12, 6, 0, tzinfo=timezone.utc)      # 11:30 IST
    return build_view(now, schedule=shared.session.load(), live={}, record=None, record_error="not read",
                      engine=engine, engine_error=None, night=None)


def test_the_raw_capture_line_says_coverage_and_the_gap_in_words():
    line = raw_capture_line({"raw_capture": CAPTURING})
    assert line["word"] == "Capturing" and line["tone"] == "ok"
    assert "3,000 of 41,220 intended F&O contracts subscribed, 2,900 updated today" in line["text"]
    assert "not subscribed (Kite's limit)" in line["text"]
    assert raw_capture_line(None) is None and raw_capture_line({"raw_capture": None}) is None


def test_a_capture_failure_raises_the_card_to_act_now():
    view = _view({"raw_capture": FAILURE, "ticks_today": {"session": "2026-11-12", "accepted": 0, "rejected": 0}})
    assert view["raw_capture"]["tone"] == "act" and view["level"] == "act"
    assert "Raw market capture" in view["headline"]
