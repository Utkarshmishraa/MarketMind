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


def test_t3515_the_page_says_captured_and_not_captured_per_exchange_and_band_never_complete():
    """T-3515 (owner 14 Nov 2026). Old behaviour: one total only; no strike band, no BSE row, no 'not captured' count."""
    cov = {"intended": 41714, "subscribed": 2000, "received": 1900, "unjudged": {"BFO": "BSE session not verified"},
           "bands": [{"exchange": "NFO", "band": "near", "intended": 9000, "planned": 1800, "subscribed": 1800, "seen": 1750},
                     {"exchange": "NFO", "band": "far", "intended": 32220, "planned": 0, "subscribed": 0, "seen": 0},
                     {"exchange": "BFO", "band": "near", "intended": 248, "planned": 200, "subscribed": 200, "seen": 150},
                     {"exchange": "BFO", "band": "wings", "intended": 0, "planned": 0, "subscribed": 0, "seen": 0}]}
    rows = raw_capture_line({"raw_capture": {**CAPTURING, "coverage": cov}})["coverage_rows"]
    assert [r["label"] for r in rows] == ["NSE F&O near the money", "NSE F&O far strikes", "BSE F&O near the money"]
    assert rows[0]["text"] == ("NSE F&O near the money: 1,800 of 9,000 contracts captured now, 1,750 updated today; "
                               "7,200 not captured.")
    assert rows[1]["value"] == "0 of 32,220 updated today" and rows[1]["level"] == "watch"
    assert "BSE session hours are not verified" in rows[2]["text"]
    assert not any("complete" in r["text"].lower() for r in rows)
    assert raw_capture_line({"raw_capture": CAPTURING})["coverage_rows"] == []


def test_t3710_after_the_close_the_bands_count_what_was_updated_today_as_information():
    """T-3710 (System page, 16 Nov 2026). Old behaviour: after the close the idle sockets made every band read
    "0 of N captured" at watch, though the day's contracts were all updated."""
    cov = {"intended": 16212, "subscribed": 0, "received": 5547,
           "bands": [{"exchange": "BFO", "band": "near", "intended": 1308, "subscribed": 0, "seen": 372},
                     {"exchange": "NFO", "band": "near", "intended": 15904, "subscribed": 0, "seen": 5175}]}
    rows = raw_capture_line({"raw_capture": {**CAPTURING, "coverage": cov}}, "closed")["coverage_rows"]
    assert [r["value"] for r in rows] == ["372 of 1,308 updated today", "5,175 of 15,904 updated today"]
    assert {r["level"] for r in rows} == {"info"}
    assert not any("captured" in r["value"] for r in rows)
    assert rows[1]["text"].startswith("NSE F&O near the money: 5,175 of 15,904 contracts updated today; 10,729 not "
                                      "updated.")
