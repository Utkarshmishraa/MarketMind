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
from ideas.ideas.option_lane import contract as pick_contract, fire, record, rereads, runner
from ideas.ideas.option_lane.types import LaneDeps, LaneResult
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only


def _four_checks(params: dict) -> dict:
    """These tests judge the four trading checks alone: the T-3291 qualification step is switched off here (its own
    tests: test_t3291_lane_qualification.py)."""
    return {**params, "option_lane": {**params["option_lane"], "qualification": {"enabled": False}}}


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

    def deps(self, at: datetime, lag_s: float = 3.0) -> LaneDeps:
        self.at = at

        async def bars(token, interval, since):
            assert (token, interval, since) == (7, "1m", OPENED)
            return _bars(int((at - OPENED).total_seconds() // 60))

        async def quotes(contracts):
            self.quote_reads += 1
            return {c["tradingsymbol"]: self.answer(c, at + timedelta(seconds=lag_s)) for c in contracts}

        async def signals(_at):
            return []
        return LaneDeps(params=baseline_only(_four_checks(load_params())), tokens={"RELIANCE": 7}, contracts={"RELIANCE": CHAIN}, index_tokens={},
                        bars=bars, quote_reader=quotes, watchlist=lambda day: BODY, prev_levels=lambda day, roots: {},
                        signals=signals, clock=lambda: at + timedelta(seconds=lag_s),
                        monotonic=lambda: next(self.ticks) * 0.01, recorder=record.StoreRecorder(self.store),
                        pending=self.pending, mine=my_strategies.Settings())


def _good(contract, now, bid=24.9, ask=25.2, oi=150000, age_s=1.0):   # T-3558: 300 lots of 500, volume 120 lots
    return ({"tradingsymbol": contract["tradingsymbol"], "source": "KITE_WS_LIVE",
             "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": bid, "askPrice": ask, "openInterest": oi, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)


def _run(lane: Lane, minute: int, lag_s: float = 3.0) -> list[LaneResult]:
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
    assert _run(lane, 9) == []          # the 09:20-09:25 candle is still forming
    (result,) = _run(lane, 10)
    assert result.state == "ALERTED" and result.delay_s == 5.0   # 09:25:00 close, written 09:25:05
    assert result.check == {"passed": True, "failed_check": None, "words": "Alert sent"}
    assert (result.symbol, result.side, result.family, result.source) == ("RELIANCE", "CE", "INTRADAY_BREAKOUT", "watchlist")
    assert result.contract == "RELIANCE26NOV1520CE" and result.quote["oi_lots"] == 300.0 and result.idea_id
    inbox = _rows(store, "SELECT * FROM notification_inbox WHERE category='OPTION_IDEA'")
    assert len(inbox) == 1 and inbox[0]["status"] == "PENDING_APPROVAL"
    assert inbox[0]["title"].startswith("RELIANCE 1520 CE · entry 25.25 · stop ")
    assert inbox[0]["title"].endswith("· Alert sent")
    assert "OI 300 lots" in inbox[0]["title"] and "spread 0.6%" in inbox[0]["title"] and "· 5 s" in inbox[0]["title"]
    # T-3549: on the live store the alert waits for the Desk's confirmation step (no sound yet, nothing to take back);
    # its NEW_IDEA is held as one CONFIRMING track naming the Desk row (test_t3549_alert_lifecycle drives the send)
    assert _rows(store, "SELECT * FROM alerts") == []
    held = _rows(store, "SELECT state, alert_kind, held_ref FROM alert_lifecycle")
    assert held == [{"state": "CONFIRMING", "alert_kind": "NEW_IDEA", "held_ref": inbox[0]["event_id"]}]
    idea = _rows(store, "SELECT * FROM ideas")
    assert len(idea) == 1 and idea[0]["family"] == "INTRADAY_BREAKOUT" and idea[0]["status"] == "ACTIVE"
    log = _rows(store, "SELECT * FROM option_lane_log")
    assert [(r["state"], r["delay_s"], r["tradingsymbol"]) for r in log] == [("ALERTED", 5.0, "RELIANCE26NOV1520CE")]
    assert log[0]["bar_close_at"] == (OPENED + timedelta(minutes=10)).isoformat()
    assert json.loads(log[0]["quote_json"])["oi_lots"] == 300.0
    assert store.own_levels_open(before=DAY)[0]["idea_id"] == idea[0]["idea_id"]   # its exits walk its stored levels


def test_the_same_trigger_on_later_closes_is_never_a_second_alert(store):
    lane = Lane(store, _good)
    _run(lane, 10)
    for minute in (11, 12, 13):
        assert _run(lane, minute) == []
    # T-3549: one held alert (sent by the Desk's confirmation step), one lane decision
    assert len(_rows(store, "SELECT * FROM alert_lifecycle")) == 1 and len(_rows(store, "SELECT * FROM option_lane_log")) == 1
    assert lane.quote_reads == 1


def test_a_stale_quote_is_retried_on_the_next_close_never_sticky(store):
    ages = iter([40.0, 1.0])
    lane = Lane(store, lambda c, now: _good(c, now, age_s=next(ages)))
    (first,) = _run(lane, 10)
    assert first.state == "RETRY" and first.check["failed_check"] == "price" and not first.check["passed"]
    assert _rows(store, "SELECT state, words FROM option_lane_log") == [
        {"state": "RETRY", "words": "Price could not be read: quote 40 s old (max 15 s)"}]
    assert not _rows(store, "SELECT * FROM notification_inbox")
    (second,) = _run(lane, 11)
    assert second.state == "ALERTED" and second.delay_s == 65.0   # the same 09:25 trigger, written at 09:26:05
    assert [r["state"] for r in _rows(store, "SELECT state FROM option_lane_log ORDER BY id")] == ["RETRY", "ALERTED"]


def test_a_refusal_is_one_not_alerted_row_with_its_quote_and_never_a_sound(store):
    lane = Lane(store, lambda c, now: _good(c, now, bid=24.0, ask=26.0))
    (refused,) = _run(lane, 10)
    assert refused.state == "REFUSED" and refused.check["failed_check"] == "spread" and refused.quote["ask"] == 26.0
    rows = _rows(store, "SELECT * FROM notification_inbox WHERE category = 'OPTION_IDEA'")   # + the stock's watch notice (12 Dec 2026)
    assert len(rows) == 1 and rows[0]["status"] == "ALERT_ONLY"
    assert rows[0]["title"].endswith("Not alerted: spread 4% (max 1%)") and "ask 26" in rows[0]["title"]
    (paper,) = _rows(store, "SELECT * FROM ideas")   # T-4012: the refusal's levels are kept as a silent paper idea
    assert json.loads(paper["payload_json"])["silent_reasons"]["*"]["reason"] == "lane_refused"
    # the option itself never sounds; the stock's watch notice (owner 12 Dec 2026) is the one action row
    assert all(a["severity"] == "info" for a in _rows(store, "SELECT * FROM alerts WHERE kind != 'STOCK_WATCH'"))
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
    assert asyncio.run(runner.run_bar_close(saturday, lane.deps(saturday))) == []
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


def _live(item: dict, price: float | None, verdict: str = "OK", chase: str | None = "PASS") -> dict:
    """This Desk pass's live read of a lane row as card_annotation stamps it: item["liquidity"] (the fresh quote) and
    the gate's premium_chase check on that quote (SIMULATED prices)."""
    out = {**item}
    if price is not None:
        out["liquidity"] = {"verdict": verdict, "bid": price - 0.1, "ask": price + 0.1, "ltp": price, "spread_pct": 0.8}
    if chase is not None:
        out["risk_gate"] = {"verdict": "PASS", "checks": [{"name": "premium_chase", "status": chase, "value": 12.0,
                                                           "limit": 10.0, "reason": "chase"}]}
    return out


def test_a_lane_row_is_ready_while_its_check_passed_and_the_window_is_open(store):
    from ideas.ideas import desk_action
    _run(Lane(store, _good), 10)
    item = _desk_row(store)
    facts = item["payload"]["option_lane"]
    end = datetime.fromisoformat(facts["window_end"])
    lv = desk_action.levels_of(item)
    inside = round((lv["stop"] + lv["t1"]) / 2, 2)
    ready, group = desk_action.lane_verdict(_live(item, inside), facts, item["status"], now=end - timedelta(minutes=1))
    assert ready["desk_action"] == desk_action.TAKE and group == "take" and ready["why_take"].startswith("Alert sent")
    late, group = desk_action.lane_verdict(_live(item, inside), facts, item["status"], now=end)
    assert late["desk_action"] == desk_action.WATCH and group == "too_late"
    assert desk_action.verdict(item, "items")["desk_action"] == desk_action.WATCH   # the real clock is past that window


def test_t3489_a_passed_lane_row_is_watch_once_the_live_quote_fails_its_price_checks(store):
    """T-3489: 8 minutes after firing (10:08 on the fixed clock) the row is judged on THIS pass's live quote, never its
    firing-time facts: a premium through the stop, at T1, past the chase limit, or no fresh OK quote is WATCH."""
    from ideas.ideas import desk_action
    _run(Lane(store, _good), 10)
    item = _desk_row(store)
    facts = item["payload"]["option_lane"]
    at = datetime.fromisoformat(facts["fired_at"]) + timedelta(minutes=8)
    assert at < datetime.fromisoformat(facts["window_end"])
    lv = desk_action.levels_of(item)
    inside = round((lv["stop"] + lv["t1"]) / 2, 2)

    def judge(row):
        return desk_action.lane_verdict(row, facts, item["status"], now=at)
    below, group = judge(_live(item, round(lv["stop"] - 1, 2)))
    assert below["desk_action"] == desk_action.WATCH and group == "stopped" and "through the stop" in below["watch_reason"]
    assert judge(_live(item, lv["t1"]))[1] == "target_hit"
    assert judge(_live(item, inside, chase="FAIL")) [1] == "chased"
    assert judge(_live(item, inside, chase=None))[1] == "no_price"            # the chase was not judged: fails closed
    assert judge(_live(item, inside, chase="UNAVAILABLE"))[1] == "no_price"   # a stale / future quote at the gate
    assert judge(_live(item, inside, verdict="THIN"))[1] == "liquidity"
    assert judge(_live(item, inside, verdict="NO_QUOTE"))[1] == "no_price"
    assert judge(_live(item, None, chase=None))[0]["desk_action"] == desk_action.WATCH   # no live read at all
    assert judge(_live(item, inside))[0]["desk_action"] == desk_action.TAKE


def test_a_refused_lane_row_stays_watch_with_its_words(store):
    from ideas.ideas import desk_action
    _run(Lane(store, lambda c, now: _good(c, now, bid=24.0, ask=26.0)), 10)
    item = _desk_row(store)
    out, group = desk_action.lane_verdict(item, item["payload"]["option_lane"], item["status"],
                                          now=OPENED + timedelta(minutes=11))
    assert out == {"desk_action": desk_action.WATCH, "watch_reason": "Not alerted: spread 4% (max 1%)"}
    assert group == "liquidity"


def _rereading(lane: Lane, at: datetime, waited: list) -> LaneDeps:
    """The lane's deps with a sleep that moves the fixed clock (3 s after ``at``) by what it waits."""
    from dataclasses import replace
    now = [at + timedelta(seconds=3)]

    async def sleep(seconds):
        waited.append(seconds)
        now[0] += timedelta(seconds=seconds)
    return replace(lane.deps(at), sleep=sleep, clock=lambda: now[0])


def test_t3658_a_failed_price_read_is_read_again_within_the_close_not_a_minute_later(store):
    """Live 16 Nov 2026: a contract picked this close gave "no quote came back" and waited for the next one-minute close
    (alerts 70-127 s after their candle). Now it is read again ``QUOTE_REREAD_S`` later in the same close and judged
    by the same four checks: written 7 s after the candle, one decision, no RETRY. Fails on the code before T-3658."""
    answers = iter([(None, "no quote came back")])
    lane = Lane(store, lambda c, now: next(answers, None) or _good(c, now))
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    (result,) = asyncio.run(runner.run_bar_close(at, _rereading(lane, at, waited)))
    assert waited == [rereads.QUOTE_REREAD_S] and lane.quote_reads == 2
    assert result.state == "ALERTED" and result.delay_s == 5.0 + rereads.QUOTE_REREAD_S
    assert [r["state"] for r in _rows(store, "SELECT state FROM option_lane_log")] == ["ALERTED"]


def test_t4012_a_quote_that_arrives_late_is_read_again_every_few_seconds_inside_the_budget(store):
    """T-4012: no fixed ten-second sleep. The third read of a new contract's quote gives the price: two short waits, one
    decision, and the per-stage record on the stored row counts the two re-reads."""
    answers = iter([(None, "no quote came back"), (None, "no quote came back")])
    lane = Lane(store, lambda c, now: next(answers, None) or _good(c, now))
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    (result,) = asyncio.run(runner.run_bar_close(at, _rereading(lane, at, waited)))
    assert waited == [rereads.QUOTE_REREAD_S] * 2 and lane.quote_reads == 3 and result.state == "ALERTED"
    (row,) = _rows(store, "SELECT quote_json FROM option_lane_log")
    stages = json.loads(row["quote_json"])["stages"]
    assert stages["counts"]["rereads"] == 2 and stages["decisions"] == 1
    assert stages["seconds"]["wait"] == 5.0
    assert {"wait", "bars", "triggers", "choose", "qualify", "quotes", "reread", "checks"} <= set(stages["seconds"])


def test_t3658_a_quote_that_never_reads_ends_the_decision_inside_its_budget_not_on_the_next_close(store):
    """T-4012 (19 Nov 2026: 65 s and 125 s clusters = one and two one-minute retries): a stale quote is read again until
    the decision budget (candle close + hard_delay_s) is spent, then the decision is FINAL and says how long was tried.
    No RETRY row, nothing waits for the next close, and no single wait is a minute."""
    lane = Lane(store, lambda c, now: _good(c, now, age_s=40.0))   # stale every time: the price gate holds
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    deps = _rereading(lane, at, waited)
    (result,) = asyncio.run(runner.run_bar_close(at, deps))
    hard = load_params()["option_lane"]["hard_delay_s"]
    assert result.state == "REFUSED" and result.check["failed_check"] == "price"
    assert result.check["words"].startswith("Not alerted: could not read the quote within ")
    assert max(waited) <= rereads.QUOTE_REREAD_S and 1 <= len(waited) <= rereads.MAX_REREADS and sum(waited) <= hard
    assert lane.quote_reads == 1 + len(waited) and deps.pending == {}
    assert [r["state"] for r in _rows(store, "SELECT state FROM option_lane_log")] == ["REFUSED"]
    assert result.delay_s <= hard + rereads.QUOTE_REREAD_S


def test_t3658_without_a_sleep_a_failed_read_still_retries_on_the_next_close(store):
    """A replay or a test has no sleep: the one-minute retry as before (the replay's decisions are unchanged)."""
    lane = Lane(store, lambda c, now: _good(c, now, age_s=40.0))
    (result,) = _run(lane, 10)
    assert result.state == "RETRY" and result.check["failed_check"] == "price" and lane.quote_reads == 1


def test_t4012_the_confirmation_step_is_woken_when_the_baseline_is_written_not_after_the_whole_close(store):
    woken = []
    lane = Lane(store, _good)
    at = OPENED + timedelta(minutes=10, seconds=2)
    from dataclasses import replace
    deps = replace(lane.deps(at), alerted=woken.append)
    (result,) = asyncio.run(runner.run_bar_close(at, deps))
    assert result.state == "ALERTED" and [[r.state for r in rows] for rows in woken] == [["ALERTED"]]


def test_t3658_a_good_read_never_waits(store):
    lane = Lane(store, _good)
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    (result,) = asyncio.run(runner.run_bar_close(at, _rereading(lane, at, waited)))
    assert result.state == "ALERTED" and result.delay_s == 5.0 and waited == [] and lane.quote_reads == 1


def test_review_a_f4_a_good_quote_is_judged_at_its_own_read_time_not_aged_by_another_contracts_re_read(store):
    """Review A F-4: two triggers on one close; one contract's first read fails, the other's quote is 6 s old. Before,
    the lane slept QUOTE_REREAD_S and judged EVERY contract at the later clock: the good quote became 16 s old (> the
    15 s limit) and waited a minute as RETRY. Now each quote is judged at its own read time: both are alerted."""
    from dataclasses import replace
    tcs = [Contract(f"TCS26NOV{k}CE", 2000 + k, "TCS", EXPIRY, float(k), "CE", 500, 0.05, "NFO")
           for k in range(1460, 1560, 20)]
    body = {**BODY, "picks": [*BODY["picks"], {**BODY["picks"][0], "symbol": "TCS", "daily_key": "TCS"}]}
    first = {"TCS": True}

    def answer(c, now):
        if c["tradingsymbol"].startswith("TCS") and first["TCS"]:
            first["TCS"] = False
            return None, "no quote came back"
        return _good(c, now, age_s=6.0)
    lane = Lane(store, answer)
    at, waited = OPENED + timedelta(minutes=10, seconds=2), []
    deps = _rereading(lane, at, waited)

    async def bars(token, interval, since):
        return _bars(int((at - OPENED).total_seconds() // 60))
    clock = deps.clock

    async def quotes(contracts):   # each answer stamped 6 s before the moment it is read
        return {c["tradingsymbol"]: answer(c, clock()) for c in contracts}
    deps = replace(deps, bars=bars, quote_reader=quotes, tokens={"RELIANCE": 7, "TCS": 8}, contracts={"RELIANCE": CHAIN, "TCS": tcs},
                   watchlist=lambda day: body)
    results = asyncio.run(runner.run_bar_close(at, deps))
    assert waited == [rereads.QUOTE_REREAD_S]
    assert sorted((r.symbol, r.state) for r in results) == [("RELIANCE", "ALERTED"), ("TCS", "ALERTED")]
