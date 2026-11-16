"""T-3611 step 5 (market intelligence): every sent alert records what the AI news store knew when it was sent (a
known-before-T read at its sent time) and a context label, asynchronously, on the ONE alert lifecycle; later material
news is an append-only update; news never changes, suppresses or invalidates the sent alert; the alert works unchanged
when the AI service is down. Fixed instants, SIMULATED contracts, quotes and news answers (a fake AI read), a real ideas
store (migrations included). Each test fails on the code before step 5 (no alert_news_context, no news on an alert)."""
from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, timedelta

import pytest

from ideas import desk_view
from ideas.alerts import lifecycle, news_context, service
from ideas.clock import IST
from ideas.ideas import desk_action
from ideas.ideas.option_lane import check, fire, record
from shared.contracts.option_contract import Contract
from ideas.ideas.store import IdeaStore

SESSION = "2026-11-16"
CLOSE = datetime(2026, 11, 16, 10, 1, tzinfo=IST)
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}
SBIN = Contract("SBIN26NOV800CE", 7777, "SBIN", date(2026, 11, 24), 800.0, "CE", 750, 0.05, "NFO")
IDEA = record.stable_id("option_lane", "idea", "t-sbin-ce-1001")
EVENT_WINDOW = {"state": "EVENT_IN_WINDOW", "flag": "EVENT_IN_WINDOW", "detail": "RBI MPC policy decision on 2026-11-18",
                "window": {"from": "2026-11-16", "to": "2026-11-24", "basis": "today to the contract expiry"}}


def at(hhmmss: str) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 11, 16, h, m, s, tzinfo=IST)


def answer(labels, *events, status="OK"):
    """An AI context answer in the shape of aiad.news.context (SIMULATED)."""
    return {"schema_version": "aiad.news.context.v1", "labels": list(labels), "label": labels[0], "store_status": status,
            "events": [{"event_id": eid, "relation": rel, "material": material, "unverified_breaking": False,
                        "severity": "HIGH", "evidence": [{"title": title, "url": f"https://wire.test/{eid}",
                                                          "source_id": "direct-test", "official": False}]}
                       for eid, rel, material, title in events]}


MISS = ("e-miss", "CONFLICTING", True, "SBI Q2 profit misses estimates")


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    monkeypatch.setattr(lifecycle, "load", lambda path=None: CFG)
    monkeypatch.setattr(news_context, "_tried", {})
    monkeypatch.setattr(news_context, "_checked", {})
    monkeypatch.setattr(news_context, "configured", lambda: True)


def _ready(store, event_check=None) -> str:
    """A lane alert confirmed over two Desk passes (READY sent); returns its alert id."""
    trigger = fire.Trigger("t-sbin-ce-1001", "SBIN", "CE", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, None, CLOSE,
                           805.0, 790.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 10.0, "oi_lots": 2300, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", CLOSE + timedelta(seconds=8), 0.1, contract=SBIN,
                        verdict=verdict, entry=10.0, stop=8.0, targets=(13.0,), window_end=at("11:00:00"))
    ev = record.record(store, d)["event_id"]
    for now, ltp in ((at("10:02:00"), 10.2), (at("10:02:12"), 10.3)):
        item = store.inbox.get(ev)
        item.update(liquidity={"verdict": "OK", "bid": ltp - 0.1, "ask": ltp + 0.1, "ltp": ltp, "spread_pct": 2.0,
                               "as_of": (now - timedelta(seconds=1)).isoformat(), "source": "KITE"},
                    risk_gate={"checks": [{"name": "premium_chase", "status": "PASS", "reason": "within 20 %"}]})
        if event_check:
            item["event_check"] = event_check
        seen: list = []
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("ideas.clock.now", lambda tz=None, now=now: now)
            desk_action.stamp({"items": [item]}, {}, seen=seen)
            with store.connect() as conn:
                moved = service.lifecycle_in(conn, seen, now)
    assert moved == {"READY": 1}
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
    return msg["alert_id"]


def _read(store, aid, now=None):
    with store.connect() as conn:
        return service.read(conn, open_only=False, ids=[aid], now=now or at("10:03:00"))[0]


def _run(store, fetch, now, mono):
    with store.connect() as conn:
        return news_context.attach_in(conn, SESSION, now, fetch=fetch, mono=mono)


def test_the_context_is_read_known_before_the_alerts_sent_time_and_labels_the_alert(store):
    aid = _ready(store)
    asked = []

    def fetch(when, symbol, side):
        asked.append((when, symbol, side))
        return answer(["CONFLICTING_CATALYST"], MISS)
    before = _read(store, aid)
    assert before["news"]["label"] == "PROCESSING_PENDING"          # sent at once: the news check follows it
    assert _run(store, fetch, at("10:02:30"), 0.0)["at_send"] == 1
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, alert_ids=[aid])
    assert asked == [(msg["sent_at"], "SBIN", "BULLISH")]             # the alert's own moment, instrument and side
    shown = _read(store, aid)
    news = shown["news"]
    assert (news["label"], news["text"], news["kind"]) == ("CONFLICTING_CATALYST", "News against this side", "news_warning")
    assert news["links"][0]["url"] == "https://wire.test/e-miss" and "never a change to the setup" in news["note"]
    assert shown["lifecycle"]["state"] == "READY" and shown["state"] == before["state"]   # never invalidated
    assert _run(store, fetch, at("10:02:40"), 1.0)["at_send"] == 0    # recorded once


def test_ai_down_is_news_unavailable_once_and_the_answer_comes_later_without_touching_the_alert(store):
    aid = _ready(store)
    calls = []

    def down(*args):
        calls.append(args)
        return None
    assert _run(store, down, at("10:02:30"), 0.0)["unavailable"] == 1
    assert _read(store, aid)["news"]["label"] == "NEWS_UNAVAILABLE"
    assert _run(store, down, at("10:03:00"), 30.0)["reads"] == 0 and len(calls) == 1   # not asked again at once
    assert _run(store, lambda *a: answer(["NO_RELEVANT_NEWS"]), at("10:08:00"), 400.0)["at_send"] == 1
    assert _read(store, aid)["news"]["label"] == "NO_RELEVANT_NEWS"
    with store.connect() as conn:
        rows = news_context.rows_of(conn, [aid])[aid]
        assert [r["label"] for r in rows] == ["NEWS_UNAVAILABLE", "NO_RELEVANT_NEWS"]   # both kept, append-only
        for sql in ("UPDATE alert_news_context SET label='x'", "DELETE FROM alert_news_context"):
            with pytest.raises(sqlite3.DatabaseError, match="append-only"):
                conn.execute(sql)


def test_the_desk_pass_never_waits_for_the_ai_service(store, monkeypatch):
    _ready(store)
    release, finished = threading.Event(), threading.Event()

    def hangs(*args):
        release.wait(5)
        finished.set()
        return None
    assert news_context.kick(store, at("10:02:30"), fetch=hangs) is True
    assert not finished.is_set()                                     # returned while the AI read still hangs
    assert news_context.kick(store, at("10:02:31"), fetch=hangs) is False   # one run at a time
    release.set()
    assert news_context._run_lock.acquire(timeout=5)                 # the background run ends and lets go
    news_context._run_lock.release()
    monkeypatch.setattr(news_context, "configured", lambda: False)
    assert news_context.kick(store, at("10:02:32"), fetch=hangs) is False   # no AI client here: nothing is asked
    with store.connect() as conn:
        shown = service.read(conn, open_only=False, now=at("10:03:00"))
    assert shown and shown[0]["news"]["label"] == "NEWS_UNAVAILABLE"   # core reads its alerts as before


def test_a_scheduled_event_in_the_window_is_high_event_risk_even_with_ai_down(store):
    aid = _ready(store, event_check=EVENT_WINDOW)
    with store.connect() as conn:
        [msg] = service.sent_messages(conn, alert_ids=[aid])
    assert msg["evidence"]["event_window"]["state"] == "EVENT_IN_WINDOW" and msg["evidence"]["direction"] == 1
    _run(store, lambda *a: None, at("10:02:30"), 0.0)
    news = _read(store, aid)["news"]
    assert news["labels"] == ["HIGH_EVENT_RISK", "NEWS_UNAVAILABLE"] and "RBI MPC" in news["text"]


def test_later_material_news_is_one_append_only_update_and_never_changes_the_sent_alert(store):
    aid = _ready(store)
    _run(store, lambda *a: answer(["NO_RELEVANT_NEWS"]), at("10:02:30"), 0.0)
    with store.connect() as conn:
        [sent_before] = service.sent_messages(conn, alert_ids=[aid])
    later = lambda *a: answer(["CONFLICTING_CATALYST"], MISS)   # noqa: E731
    assert _run(store, later, at("10:04:00"), 10.0)["later"] == 0     # checked at most every LATER_SECONDS
    assert _run(store, later, at("10:09:00"), 400.0)["later"] == 1
    assert _run(store, later, at("10:15:00"), 800.0)["later"] == 0     # the same event is said once
    with store.connect() as conn:
        updates = service.updates(conn, SESSION, IDEA)
        [sent_after] = service.sent_messages(conn, alert_ids=[aid])
    note = [u for u in updates if u["state"] == "NEWS_UPDATE"]
    assert len(note) == 1 and note[0]["alert_id"] == aid
    assert note[0]["words"].startswith("News after this alert is against this side: SBI Q2 profit misses estimates")
    assert note[0]["words"].endswith("News warning, not a change to the setup.")
    assert sent_after == sent_before                                  # the alert as sent is untouched
    shown = _read(store, aid, at("10:10:00"))
    assert shown["lifecycle"]["state"] == "READY" and "News" not in shown["lifecycle"]["words"]   # a note, not its state
    assert shown["news"]["label"] == "NO_RELEVANT_NEWS" and shown["news"]["later"][0]["words"] == note[0]["words"]


def test_the_desk_row_shows_the_news_chip_and_links_apart_from_its_status():
    view = news_context.view([{"phase": "AT_SEND", "read_for": "x", "read_at": "x", "label": "SUPPORTING_CATALYST",
                               "labels": ["SUPPORTING_CATALYST"], "store_status": "OK", "words": "",
                               "context": answer(["SUPPORTING_CATALYST"], ("e-beat", "SUPPORTING", True, "SBI beats"))}],
                             {"event_window": EVENT_WINDOW})
    row = desk_view.lifecycle_row({"idea_id": IDEA, "label": "SBIN 800 CE", "state": "READY", "status": "Ready",
                                   "words": "Ready, verified at 10:02", "since": at("10:02:12").isoformat(),
                                   "news_context": view})
    assert row["status"] == "Ready" and row["why"] == "Ready, verified at 10:02"    # news never changes the status
    assert row["news"]["text"].startswith("Big event before exit · News backs this side")
    assert row["news"]["links"] == [{"title": "SBI beats", "url": "https://wire.test/e-beat", "official": False}]
    assert any(c["text"] == "Big event before exit · News backs this side" and c["tone"] == "act" for c in row["chips"])
    words = [row["news"]["text"], *(c["text"] for c in row["chips"]), *row.get("lines", [])]
    assert not any("CATALYST" in w or "_" in w for w in words)        # plain words on screen, codes only in labels
