"""T-3594 (follow-ups of T-3593: the stock's tick-built first bar is replaced by Kite's settled candle at ~09:21). Fixed
instants, SIMULATED bars, quotes and contracts, a real ideas store (migrations included); no Kite, no network, no order.
Each test fails on the code before T-3594:

1. a correction of the first bar after an alert went out reached the scanner row and GET /bars only: the alert's own
   updates (alert_updates, append-only) said nothing. Now ONE note names the old and the new first-bar high / low, and the
   alert as sent is never changed (T-3549 / T-3554);
2. the decisions' opening-range text (confirmation, the options lane's qualification and scenarios) never said its
   opening range rested on the provisional (tick-built) first bar.
"""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from ideas import bar_source
from ideas.alerts import service
from ideas.bar_source import EngineBars
from ideas.ideas import confirmation as cf
from ideas.ideas.option_lane import qualify
from ideas.ideas.option_lane.scenarios import lane
from ideas.ideas.option_lane.scenarios.view import View
from ideas.tests import test_t2642_confirmation as t2642
from ideas.tests import test_t3291_lane_qualification as t3291
from ideas.tests.test_t1176_bar_source import FakeEngineClient, FakeResponse, engine_body, ist, one_min
from ideas.tests.test_t3554_alert_lifecycle_followups import (DAY, IDEA, SESSION, _alerts, _lane_alert, _pass, _ready, at,
                                                              lifecycle_cfg, store)  # noqa: F401
from shared.contracts.engine_bars import FIRST_BAR_PROVISIONAL, first_bar_block

PROVISIONAL = {"basis": FIRST_BAR_PROVISIONAL, "state": "PROVISIONAL", "note": None}
SETTLED = {"basis": "Kite settled first candle", "state": "SETTLED", "note": None}


@pytest.fixture(autouse=True)
def fresh_first_bars(monkeypatch):
    monkeypatch.setattr(bar_source, "_FIRST_BAR", {})


def _settled_body(symbol: str, when, moved: dict) -> dict:
    return {"symbol": symbol, "first_bar": {**SETTLED, "at": when.isoformat(), "moved": moved}}


# ── (1) the correction note in the alert's own updates ──────────────────────────────────────────────────────────────

def test_a_first_bar_corrected_after_an_alert_went_out_is_one_note_and_the_alert_is_unchanged(store):
    ev = _lane_alert(store)
    _ready(store, ev)                                                     # sent 10:02:12
    [before] = _alerts(store)
    with store.connect() as conn:
        [sent_before] = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
    assert sent_before["message"]["symbol"] == "SBIN"
    bar_source.remember_first_bar(7777, _settled_body("SBIN", at("10:05:00"), {"high": [805.0, 806.5], "low": [790.0, 789.25]}),
                                  at("10:05:30"))
    moved = _pass(store, ev, 10.3, at("10:06:00"))
    assert moved == {service.FIRST_BAR_CORRECTED: 1}                     # old code: {} (no note)
    assert _pass(store, ev, 10.3, at("10:06:20")) == {}                 # once per alert, never repeated
    with store.connect() as conn:
        rows = service.updates(conn, SESSION, IDEA)
        [sent_after] = service.sent_messages(conn, session=SESSION, idea_id=IDEA)
        shown = service.read(conn, open_only=False, ids=[before["alert_id"]], now=at("10:07:00"))
    note = rows[-1]
    assert note["state"] == service.FIRST_BAR_CORRECTED and note["alert_id"] == before["alert_id"]
    assert "high 805.00 -> 806.50; low 790.00 -> 789.25" in note["words"]
    assert "First bar corrected at 10:05, after this alert was sent" in note["words"]
    assert "keeps the levels it was sent with" in note["words"]
    assert _alerts(store) == [before] and sent_after == sent_before      # the alert as sent is never changed
    assert shown[0]["lifecycle"]["state"] == "READY"                     # a note, never the alert's state


def test_no_note_when_the_first_bar_was_settled_before_the_alert_or_nothing_moved(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    with store.connect() as conn:
        early = first_bar_block(_settled_body("SBIN", at("09:21:00"), {"high": [805.0, 806.5]}))
        assert service.first_bar_notes(conn, SESSION, at("10:06:00"), {"SBIN": early}) == 0
        still = first_bar_block(_settled_body("SBIN", at("10:05:00"), {}))
        assert service.first_bar_notes(conn, SESSION, at("10:06:00"), {"SBIN": still}) == 0
        other = first_bar_block(_settled_body("TCS", at("10:05:00"), {"high": [1.0, 2.0]}))
        assert service.first_bar_notes(conn, SESSION, at("10:06:00"), {"TCS": other}) == 0
        assert [u["state"] for u in service.updates(conn, SESSION, IDEA)] == ["READY"]


def test_the_engine_read_keeps_each_stocks_first_bar_block_for_its_day():
    body = {**engine_body(one_min(ist(9, 15), 3), ist(9, 15), ist(9, 18)), "symbol": "RELIANCE",
            "first_bar": PROVISIONAL}
    engine = EngineBars(base="http://engine.test")
    asyncio.run(engine.minute_bars(FakeEngineClient(FakeResponse(200, body)), 256265, ist(9, 15)))
    day = ist(9, 15).date()
    assert bar_source.first_bar(token=256265, day=day)["state"] == "PROVISIONAL"     # old code: no such read
    assert bar_source.first_bars(day) == {"RELIANCE": bar_source.first_bar(symbol="reliance", day=day)}
    assert bar_source.first_bar(token=256265, day=day + timedelta(days=1)) is None   # another day: not known


# ── (2) the decisions' opening-range text says provisional ──────────────────────────────────────────────────────────

def test_confirmation_opening_range_says_provisional_until_the_settled_candle():
    cfg = cf.settings()
    for block, said in ((PROVISIONAL, True), ({**PROVISIONAL, "state": "GAVE_UP"}, True), (SETTLED, False), (None, False)):
        inp = t2642.inputs(first_bar=block)
        text = cf._orb(cf._Bars(inp, cfg), inp, cfg["thresholds"])["text"]
        assert (f"(opening range {FIRST_BAR_PROVISIONAL})" in text) is said, (block, text)


def test_lane_qualification_breakout_says_provisional_opening_range():
    bars, when = t3291._trend(2.0), t3291.OPENED + timedelta(minutes=60)
    cfg, nifty = t3291._cfg(), t3291._trend(1.0)
    call = qualify.judge(t3291._trigger("CE", bars, when), bars, cfg, nifty, first_bar=PROVISIONAL)
    put = qualify.judge(t3291._trigger("PE", bars, when), bars, cfg, nifty, first_bar=PROVISIONAL)
    assert f"breakout ({qualify.OR_PROVISIONAL})" in call.words                       # old code: "breakout"
    assert f"inside the previous day and opening range ({qualify.OR_PROVISIONAL})" in put.words
    plain = qualify.judge(t3291._trigger("CE", bars, when), bars, cfg, nifty, first_bar=SETTLED)
    assert FIRST_BAR_PROVISIONAL not in plain.words and plain.passed == call.passed  # words only, same verdict


def test_scenario_views_carry_the_first_bar_and_say_provisional():
    bars = t3291._trend(2.0)
    today = [b for b in bars if b.session == t3291.DAY]

    async def read(token, interval, since):
        return bars if interval == "15m" else today

    deps = SimpleNamespace(index_tokens={}, tokens={"RELIANCE": 7}, bars=read, schedule=None,
                           first_bar=lambda token, day: PROVISIONAL if token == 7 else None)
    got = asyncio.run(lane.views(deps, ["RELIANCE"], t3291.DAY, t3291.OPENED + timedelta(minutes=60),
                                 SimpleNamespace(opened=t3291.OPENED), None))
    assert isinstance(got["RELIANCE"], View)
    assert got["RELIANCE"].opening_range_note() == f" ({qualify.OR_PROVISIONAL})"   # old code: no first_bar
    settled = View("RELIANCE", t3291.OPENED, t3291.DAY, t3291.OPENED, [], first_bar=SETTLED)
    assert settled.opening_range_note() == ""


def test_the_alert_note_reads_the_block_json_of_the_collector_contract():
    block = first_bar_block(json.loads(json.dumps(_settled_body("SBIN", at("10:05:00"), {"low": [790, 789.25]}))))
    words = service.first_bar_words(block, at("10:02:12").isoformat())
    assert words is not None and "low 790.00 -> 789.25" in words and DAY == at("10:05:00").date()
