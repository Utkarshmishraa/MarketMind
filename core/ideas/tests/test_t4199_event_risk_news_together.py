"""T-4199 (live 21 Nov 2026: GET /api/ideas/event-risk 300 ms for three names and 1.3 s p95 over a day): each name's news
context is one HTTP read to the AI service, and ``inputs`` asked them one name after the other, so the waits added. They are
independent, so they go out together. The stand-in news read below can only answer once every name's read is in flight at
the same moment (a barrier); the old code asked one name at a time, so the first read waited out the barrier and failed.
SIMULATED news, fixed clock, no network."""
from __future__ import annotations

import threading

from ideas.ideas import event_risk_read as rd
from ideas.tests.test_t3611_strategy_event_risk import CFG, ENTRY, EXPIRY, NOW, _bars


def test_the_news_reads_of_several_names_are_in_flight_together_and_answer_in_name_order(tmp_path):
    names = ["NIFTY", "BANKNIFTY", "SBIN"]
    barrier = threading.Barrier(len(names), timeout=5.0)
    asked = []

    def news(symbol):
        asked.append(symbol)
        barrier.wait()                          # old code: the first read waits alone and the barrier breaks
        return {"store_status": "OK", "events": [], "store_reason": f"read for {symbol}"}
    empty = tmp_path / "events"
    empty.mkdir()
    cal = tmp_path / "event_calendar.yaml"
    cal.write_text("schema_version: 1\nevents: []\n")
    body = rd.inputs(names, EXPIRY, ENTRY, NOW, daily_bars=lambda _s: _bars(), news=news, iv_before=None, cfg=CFG,
                     events_dir=empty, calendar_path=cal)
    assert sorted(asked) == sorted(names)
    assert list(body["symbols"]) == sorted(names)                        # the same order as one read after another
    for sym in names:
        assert body["symbols"][sym]["news"]["reason"] == f"read for {sym}"   # each name has its own answer


def test_two_events_of_one_session_read_the_at_the_money_iv_once(tmp_path):
    """Old code: one ATM IV read (an HTTP call, up to 2 s each) per event, also for events that react in the same session."""
    cal = tmp_path / "event_calendar.yaml"
    cal.write_text("schema_version: 1\nevents:\n" + "".join(
        f'  - date: "2026-11-12"\n    kind: OTHER\n    label: "{label}"\n    release: {rel}\n    source: "https://example.invalid/x"\n'
        f'    retrieved: "2026-11-01"\n' for label, rel in (("India CPI inflation release", "IN_CPI"), ("India IIP release", "IN_IIP"))))
    empty = tmp_path / "events"
    empty.mkdir()
    asked = []
    body = rd.inputs(["NIFTY"], EXPIRY, ENTRY, NOW, daily_bars=lambda _s: _bars(), news=None,
                     iv_before=lambda sym, day: asked.append((sym, day)) or 13.0, cfg=CFG, events_dir=empty, calendar_path=cal)
    happened = body["symbols"]["NIFTY"]["happened"]
    assert len(happened) == 2 and {h["atm_iv_before"] for h in happened} == {13.0}   # both carry the figure
    assert len(asked) == 1                                                            # old code: two reads


def test_one_name_or_no_news_reader_asks_in_the_calling_thread():
    seen = []
    out = rd._news_all(lambda sym: seen.append(threading.current_thread().name) or {"store_status": "OK", "events": []}, ["A"])
    assert list(out) == ["A"] and seen == [threading.current_thread().name]
    assert rd._news_all(None, ["A", "B"])["B"]["state"] == "UNAVAILABLE"
