"""T-4232 (live 19 Nov 2026: the BANKEX series stood at 11:14 and the Data collection card said "ticks recorded for 3
sessions, newest Thu 19 Nov"; no alert): the collector's per-index verdict (``index_feed`` of its /health) becomes one
CAPTURE_LOSS alert per index ("BANKEX has had no ticks since 11:14", never a restart), resolved when the index ticks again,
and the card's index rows say the TIME of each index's newest tick and name a silent one as an act-now row. Simulated
health bodies, a fixed clock; no collector, no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import feed, ops_facts, service
from ideas.data_collection import index_rows
from ideas.ideas.store import IdeaStore

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 19, 11, 17, tzinfo=IST)           # SIMULATED: 11:17 on Thu 19 Nov, inside the INDEX session


def _row(symbol, label, state, **kw):
    base = {"symbol": symbol, "label": label, "state": state, "last_tick": "11:14:03", "last_bar": "11:13", "silent_s": None,
            "since": None, "since_at": None, "text": f"{label}: ticking, last tick 11:14:03."}
    return {**base, **kw}


SILENT = _row("BANKEX", "BANKEX", "silent", silent_s=177.0, since="11:14", text="BANKEX has had no ticks since 11:14.")
OK = _row("SNSX50", "SENSEX 50", "ok", last_tick="11:16:59")


def _health(*rows):
    return {"index_feed": {"indices": list(rows), "silent_after_s": 120.0, "series_behind_min": 3,
                           "limit_status": "UNCALIBRATED"}}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _open(conn, now):
    return [a for a in service.read(conn, open_only=True, now=now) if a["producer"] == ops_facts.INDEX_FEED_CHECK]


def test_a_silent_index_is_one_alert_with_its_words_and_no_restart(store):
    with store.connect() as conn:
        assert ops_facts.report_index_feed_in(conn, _health(SILENT, OK), T0)["fired"] == 1
        assert ops_facts.report_index_feed_in(conn, _health(SILENT, OK), T0 + timedelta(seconds=30))["fired"] == 0
        (alert,) = _open(conn, T0 + timedelta(minutes=1))
        (listed,) = [r for r in feed.service_only(conn, T0) if r["event_type"] == "CAPTURE_LOSS"]
    assert alert["title"] == "BANKEX has had no ticks since 11:14." and alert["kind"] == "CAPTURE_LOSS"
    assert alert["severity"] == "action" and alert["category"] == "DATA"
    assert alert["detail"]["symbols"] == ["BANKEX"] and alert["detail"]["spans"] == "since 11:14"
    assert "refills the missing minutes from Kite" in alert["detail"]["why"] and "UNCALIBRATED" in alert["detail"]["why"]
    assert "service" not in listed and listed["capture"]["symbols"] == ["BANKEX"]     # shown in the alert box, no Restart


def test_the_alert_resolves_when_the_index_ticks_again_and_a_read_that_did_not_happen_changes_nothing(store):
    with store.connect() as conn:
        ops_facts.report_index_feed_in(conn, _health(SILENT), T0)
        assert ops_facts.report_index_feed_in(conn, None, T0 + timedelta(minutes=2)) == {"fired": 0, "resolved": 0}
        assert len(_open(conn, T0 + timedelta(minutes=2))) == 1
        back = _row("BANKEX", "BANKEX", "ok", last_tick="11:21:00")
        assert ops_facts.report_index_feed_in(conn, _health(back), T0 + timedelta(minutes=4))["resolved"] == 1
        assert _open(conn, T0 + timedelta(minutes=4)) == []


def test_a_series_behind_its_ticks_is_an_alert_too(store):
    behind = _row("BANKEX", "BANKEX", "series_behind", since="11:15",
                  text="BANKEX: ticks arrive but its 1-minute series ends at 11:15.")
    with store.connect() as conn:
        assert ops_facts.report_index_feed_in(conn, _health(behind), T0)["fired"] == 1
        (alert,) = _open(conn, T0)
    assert alert["title"].startswith("BANKEX: ticks arrive but its 1-minute series ends at 11:15")


def test_the_index_is_read_only_while_it_is_judged(monkeypatch):
    called = []
    reader = lambda: called.append(1) or ({"index_feed": {}}, None)     # noqa: E731
    assert ops_facts.read_index_feed(datetime(2026, 11, 19, 16, 30, tzinfo=IST), reader) is None   # after the close: no read
    assert ops_facts.read_index_feed(datetime(2026, 11, 21, 11, 0, tzinfo=IST), reader) is None    # Saturday: no read
    assert called == []
    assert ops_facts.read_index_feed(T0, reader) == {"index_feed": {}} and called == [1]
    monkeypatch.delenv("SIGNAL_ENGINE_URL", raising=False)
    assert ops_facts.read_index_feed(T0) is None                    # no collector configured: nothing is asked


def test_the_card_says_the_time_of_each_newest_tick_and_names_a_silent_index():
    held = {"BANKEX": {"2026-11-19": 1}, "SENSEX50": {"2026-11-19": 1}}
    rows = {r["key"]: r for r in index_rows(held, _health(SILENT, OK)["index_feed"])}
    assert rows["SENSEX50"]["value"] == "to Thu 19 Nov, last tick 11:16" and rows["SENSEX50"]["level"] == "info"
    assert "newest Thu 19 Nov, last tick today 11:16:59" in rows["SENSEX50"]["text"]
    assert rows["BANKEX"]["level"] == "act" and rows["BANKEX"]["value"] == "no ticks since 11:14"   # old: "to Thu 19 Nov", info
    assert rows["BANKEX"]["text"].startswith("BANKEX has had no ticks since 11:14. Last tick 11:14:03")
    plain = {r["key"]: r for r in index_rows(held)}
    assert plain["BANKEX"]["value"] == "to Thu 19 Nov"                  # no collector answer: the day-level row, unchanged
