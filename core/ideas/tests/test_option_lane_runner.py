"""T-3266: the options alert lane end to end on a real ideas store (stages 3-5 and the runner): contract choice, one
alert per trigger, a refusal shown with its quote, a failed price read retried (never sticky), the atomic write, the
delay recorded, and only the alert service writing alerts. Fixed instants, mocked bars and quotes; every price is
SIMULATED. Fails on the code before T-3266 (no lane, no option_lane_log, no record_lane_idea)."""
from __future__ import annotations

import asyncio
import itertools
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

import shared.session
from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import contract as pick_contract, fire, record, runner
from ideas.ideas.options import Contract
from ideas.ideas.params import load_params
from ideas.ideas.series import Bar
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
CHAIN = [Contract(f"RELIANCE26NOV{k}CE", 1000 + k, "RELIANCE", EXPIRY, float(k), "CE", 500, 0.05, "NFO")
         for k in range(1460, 1560, 20)]
BODY = {"target_session": DAY.isoformat(), "picks": [
    {"symbol": "RELIANCE", "daily_key": "RELIANCE", "types": [
        {"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION", "level": 1500.0,
         "evidence": {"label": "Not tested yet"}}]}]}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _bars(minutes: int) -> list[Bar]:
    closes = [1495.0] * 5 + [1505.0] * 30
    return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000) for i, c in enumerate(closes[:minutes])]


class Lane:
    """Deps around a real store: the clock is the bar close + ``lag_s``; quotes come from ``self.answer``."""

    def __init__(self, store, answer):
        self.store, self.answer, self.at = store, answer, None
        self.ticks = itertools.count()
        self.quote_reads = 0
        self.pending: dict = {}

    def deps(self, at: datetime, lag_s: float = 3.0) -> runner.Deps:
        self.at = at

        async def bars(tokens, day):
            return {7: _bars(int((at - OPENED).total_seconds() // 60))}

        async def quotes(contracts):
            self.quote_reads += 1
            return {c["tradingsymbol"]: self.answer(c, at + timedelta(seconds=lag_s)) for c in contracts}

        async def signals(_at):
            return []
        return runner.Deps(store=self.store, params=load_params(), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN},
                           index_tokens={}, watchlist=lambda day: BODY, prev_levels=lambda day, roots: {}, bars=bars,
                           quotes=quotes, signals=signals, clock=lambda: at + timedelta(seconds=lag_s),
                           monotonic=lambda: next(self.ticks) * 0.01, pending=self.pending, mine=my_strategies.Settings())


def _good(contract, now, bid=24.9, ask=25.2, oi=60000, age_s=1.0):
    return ({"tradingsymbol": contract["tradingsymbol"], "source": "KITE_WS_LIVE",
             "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi}}, None)


def _run(lane: Lane, minute: int, lag_s: float = 3.0) -> dict:
    at = OPENED + timedelta(minutes=minute, seconds=2)
    return asyncio.run(runner.run_bar_close(at, lane.deps(at, lag_s)))


def _rows(store, sql: str, *args) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def test_the_contract_is_the_first_out_of_the_money_strike_of_the_nearest_eligible_expiry():
    trigger = fire.Trigger("t", "RELIANCE", "CE", "INTRADAY_BREAKOUT", "watchlist", 1500.0,
                           OPENED + timedelta(minutes=10), 1505.0, 1500.0, "Not tested yet")
    assert pick_contract.choose(trigger, CHAIN, DAY, load_params()).tradingsymbol == "RELIANCE26NOV1520CE"
    near = Contract("RELIANCE26NOV1520CE-X", 9, "RELIANCE", DAY + timedelta(days=1), 1520.0, "CE", 500, 0.05, "NFO")
    assert pick_contract.choose(trigger, [near, *CHAIN], DAY, load_params()).expiry == EXPIRY   # 1 session left: skipped
    priced = pick_contract.levels(trigger, CHAIN[3], 25.2, OPENED + timedelta(minutes=10), load_params())
    assert priced is not None and priced[0].entry == 25.2 and priced[0].stop < 25.2 and priced[1][0] > 25.2


def test_a_trigger_becomes_one_alert_through_the_alert_service_with_its_delay(store):
    lane = Lane(store, _good)
    assert _run(lane, 9)["triggers"] == 0          # the 09:20-09:25 candle is still forming
    summary = _run(lane, 10)
    assert summary["alerted"] == 1 and summary["delays"] == [5.0]   # 09:25:00 close, written 09:25:05
    inbox = _rows(store, "SELECT * FROM notification_inbox WHERE category='OPTION_IDEA'")
    assert len(inbox) == 1 and inbox[0]["status"] == "PENDING_APPROVAL"
    assert inbox[0]["title"].startswith("RELIANCE 1520 CE · entry 25.2 · stop ") and inbox[0]["title"].endswith("· Alert sent")
    assert "OI 120 lots" in inbox[0]["title"] and "spread 0.6%" in inbox[0]["title"] and "· 5 s" in inbox[0]["title"]
    alerts = _rows(store, "SELECT * FROM alerts")
    assert len(alerts) == 1 and alerts[0]["kind"] == "NEW_IDEA" and alerts[0]["state"] == "FIRING"
    idea = _rows(store, "SELECT * FROM ideas")
    assert len(idea) == 1 and idea[0]["family"] == "INTRADAY_BREAKOUT" and idea[0]["status"] == "ACTIVE"
    log = _rows(store, "SELECT * FROM option_lane_log")
    assert [(r["state"], r["delay_s"], r["tradingsymbol"]) for r in log] == [("ALERTED", 5.0, "RELIANCE26NOV1520CE")]
    assert log[0]["bar_close_at"] == (OPENED + timedelta(minutes=10)).isoformat()
    assert json.loads(log[0]["quote_json"])["oi_lots"] == 120.0
    assert store.own_levels_open(before=DAY)[0]["idea_id"] == idea[0]["idea_id"]   # its exits walk its stored levels


def test_the_same_trigger_on_later_closes_is_never_a_second_alert(store):
    lane = Lane(store, _good)
    _run(lane, 10)
    for minute in (11, 12, 13):
        assert _run(lane, minute)["triggers"] == 0
    assert len(_rows(store, "SELECT * FROM alerts")) == 1 and len(_rows(store, "SELECT * FROM option_lane_log")) == 1
    assert lane.quote_reads == 1


def test_a_stale_quote_is_retried_on_the_next_close_never_sticky(store):
    ages = iter([40.0, 1.0])
    lane = Lane(store, lambda c, now: _good(c, now, age_s=next(ages)))
    first = _run(lane, 10)
    assert first["retry"] == 1 and first["alerted"] == 0
    assert _rows(store, "SELECT state, words FROM option_lane_log") == [
        {"state": "RETRY", "words": "Price could not be read: quote 40 s old (max 15 s)"}]
    assert not _rows(store, "SELECT * FROM notification_inbox")
    second = _run(lane, 11)
    assert second["alerted"] == 1 and second["delays"] == [65.0]   # the same 09:25 trigger, written at 09:26:05
    assert [r["state"] for r in _rows(store, "SELECT state FROM option_lane_log ORDER BY id")] == ["RETRY", "ALERTED"]


def test_a_refusal_is_one_not_alerted_row_with_its_quote_and_never_a_sound(store):
    lane = Lane(store, lambda c, now: _good(c, now, bid=24.0, ask=26.0))
    summary = _run(lane, 10)
    assert summary["refused"] == 1
    rows = _rows(store, "SELECT * FROM notification_inbox")
    assert len(rows) == 1 and rows[0]["status"] == "ALERT_ONLY"
    assert rows[0]["title"].endswith("Not alerted: spread 4% (max 1.5%)") and "ask 26" in rows[0]["title"]
    assert not _rows(store, "SELECT * FROM ideas")
    assert all(a["severity"] == "info" for a in _rows(store, "SELECT * FROM alerts"))
    _run(lane, 11)
    assert len(_rows(store, "SELECT * FROM option_lane_log")) == 1   # refused once, never re-decided


def test_the_write_is_atomic(store, monkeypatch):
    lane = Lane(store, _good)

    def broken(*_a, **_k):
        raise RuntimeError("inbox write failed")
    monkeypatch.setattr(store.inbox, "accept_in", broken)
    with pytest.raises(RuntimeError):
        _run(lane, 10)
    assert not _rows(store, "SELECT * FROM ideas") and not _rows(store, "SELECT * FROM option_lane_log")
    assert not _rows(store, "SELECT * FROM idea_events")


def test_outside_a_session_nothing_runs(store):
    lane = Lane(store, _good)
    saturday = datetime(2026, 11, 7, 10, 0, tzinfo=IST)
    assert asyncio.run(runner.run_bar_close(saturday, lane.deps(saturday)))["state"] == "no session"
    assert lane.quote_reads == 0


def test_only_the_alert_service_writes_alerts():
    """T-911: the lane reaches alerts only through the inbox and alerts.service.report_in."""
    lane_dir = Path(__file__).resolve().parents[1] / "ideas" / "option_lane"
    writes = re.compile(r"(INSERT|UPDATE|DELETE)[^\n]*\b(alerts|alert_events|alert_refs)\b", re.IGNORECASE)
    for path in lane_dir.glob("*.py"):
        assert not writes.search(path.read_text(encoding="utf-8")), path.name
    assert "accept_in" in (lane_dir / "record.py").read_text(encoding="utf-8")


def _desk_row(store) -> dict:
    return store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], categories=["OPTION_IDEA"])[0]


def test_a_lane_row_is_ready_while_its_check_passed_and_the_window_is_open(store):
    from ideas.ideas import desk_action
    _run(Lane(store, _good), 10)
    item = _desk_row(store)
    facts = item["payload"]["option_lane"]
    end = datetime.fromisoformat(facts["window_end"])
    ready, group = desk_action.lane_verdict(item, facts, item["status"], now=end - timedelta(minutes=1))
    assert ready["desk_action"] == desk_action.TAKE and group == "take" and ready["why_take"].startswith("Alert sent")
    late, group = desk_action.lane_verdict(item, facts, item["status"], now=end)
    assert late["desk_action"] == desk_action.WATCH and group == "too_late"
    assert desk_action.verdict(item, "items")["desk_action"] == desk_action.WATCH   # the real clock is past that window


def test_a_refused_lane_row_stays_watch_with_its_words(store):
    from ideas.ideas import desk_action
    _run(Lane(store, lambda c, now: _good(c, now, bid=24.0, ask=26.0)), 10)
    item = _desk_row(store)
    out, group = desk_action.lane_verdict(item, item["payload"]["option_lane"], item["status"],
                                          now=OPENED + timedelta(minutes=11))
    assert out == {"desk_action": desk_action.WATCH, "watch_reason": "Not alerted: spread 4% (max 1.5%)"}
    assert group == "liquidity"
