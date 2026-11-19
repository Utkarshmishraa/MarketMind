"""T-4054 (owner 17 Nov 2026: "Buy SAGILITY NOV 45 CE- multiple such alerts"): one contract = one card and one alert.

Live 17 Nov (read-only, GET /api/ideas/alerts and /desk/view): READY_TO_TAKE ADANIGREEN NOV 1420 CE fired nine times
(subjects idea:<id>:episode:2..9, each a new alert and a new sound), HDFCAMC NOV 2740 CE seven; the Ideas list carried
'Buy FINNIFTY DEC 28300 CE' six times in Info (one row per candle the lane tried it on), BANKEX DEC 70200 CE four.
Fixed instants, SIMULATED contracts and quotes, a real ideas store. Each test fails on the code before T-4054:

1. a second rule's signal on a contract whose lane alert is running made a second idea and alert (only a same-side My
   strategy joined); after that alert's own exit a new setup alerts again;
2. a re-fire of the same idea (ready again after no longer takeable) was a new alert that sounded; now an update on its
   alert, no new alert;
3. a second idea's READY on a contract with a running alert was its own alert; now an update on that alert;
4. the Desk served one row per lane setup and one per idea on a contract; now one card that counts and names the rules.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ideas import desk_view
from ideas import desk_view_words
from ideas.alerts import lifecycle, service
from ideas.clock import IST
from ideas.ideas import desk_action, monitor_cards
from ideas.ideas.option_lane import agree, check, fire, record
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t3266_desk_view import idea, monitor_result
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 17)
SESSION = DAY.isoformat()
CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}
SAG = Contract("SAGILITY26NOV45CE", 5151, "SAGILITY", date(2026, 11, 25), 45.0, "CE", 4000, 0.05, "NFO")


def at(hhmmss: str) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 11, 17, h, m, s, tzinfo=IST)


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture(autouse=True)
def lifecycle_cfg(monkeypatch):
    monkeypatch.setattr(service, "lifecycle_config", lambda: CFG)
    monkeypatch.setattr(lifecycle, "load", lambda path=None: CFG)
    monkeypatch.setattr(desk_action.clk, "now", lambda tz=None: at("10:30:05"))   # the entry window, never the wall clock


def _decide(store, tid: str, family: str, source: str, close: datetime) -> dict:
    trigger = fire.Trigger(tid, "SAGILITY", "CE", family, source, 44.0 if source != fire.MY_STRATEGY else None, close,
                           44.5, 43.0, "No edge")
    verdict = check.Verdict(True, None, True, "Alert sent", {"ask": 1.2, "oi_lots": 900, "half_spread_pct": 0.3})
    d = record.Decision(trigger, record.ALERTED, "Alert sent", close + timedelta(seconds=8), 0.1, contract=SAG,
                        verdict=verdict, entry=1.2, stop=0.95, targets=(1.6,), window_end=at("14:00:00"))
    return record.record(store, d)


def _row(store, event_id: str, ltp: float) -> dict:
    item = store.inbox.get(event_id)
    item.update(liquidity={"verdict": "OK", "bid": ltp - 0.01, "ask": ltp + 0.01, "ltp": ltp, "spread_pct": 1.0,
                           "as_of": at("10:00:00").isoformat(), "source": "KITE"},
                risk_gate={"checks": [{"name": "premium_chase", "status": "PASS", "reason": "within 20 %"}]})
    return item


def _pass(store, rows: list[dict], now: datetime) -> dict:
    seen: list = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("ideas.clock.now", lambda tz=None: now)
        desk_action.stamp({"items": rows}, {}, seen=seen)
        with store.connect() as conn:
            return service.lifecycle_in(conn, seen, now)


def _alerts(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT alert_id, kind, tradingsymbol FROM alerts ORDER BY first_fired_at")]


# ── 1. the lane: a second rule on the contract joins its running alert ────────────────────────────────────────────────

def test_a_second_rule_on_a_running_contract_joins_it_and_the_card_names_both(store):
    first = _decide(store, "t-idx-1000", "STAGED_BREAKOUT", "index", at("10:00:00"))
    other = _decide(store, "t-my-1015", "MY_EMA_9_20_30_BREAKOUT", fire.MY_STRATEGY, at("10:15:00"))
    assert first["state"] == record.ALERTED
    assert other["state"] == record.SAME_SIDE and other["idea_id"] == first["idea_id"], "old code: a second alert"
    assert other["inbox"] is None
    names = agree.agreeing(store, SESSION)[first["idea_id"]]
    assert len(names) == 2 and names[0] == "Index · staged breakout" and "_" not in names[1]


def test_after_the_contract_alert_exits_a_new_setup_alerts_again(store):
    first = _decide(store, "t-idx-1000", "STAGED_BREAKOUT", "index", at("10:00:00"))
    with store.connect() as conn:
        service.close_track(conn, first["idea_id"], SESSION, at("11:00:00"), "the stop was hit")
    again = _decide(store, "t-idx-1130", "STAGED_BREAKOUT", "index", at("11:30:00"))
    assert again["state"] == record.ALERTED and again["idea_id"] != first["idea_id"]
    # the idea's own close in the store ends it too (a replay has no Desk pass to close its track)
    with store.connect() as conn:
        conn.execute("UPDATE ideas SET status='CLOSED' WHERE idea_id=?", (again["idea_id"],))
    third = _decide(store, "t-idx-1300", "STAGED_BREAKOUT", "index", at("13:00:00"))
    assert third["state"] == record.ALERTED and third["idea_id"] not in (first["idea_id"], again["idea_id"])


# ── 2. the same idea ready again: an update on its alert, no new alert or sound ──────────────────────────────────────

def test_ready_again_updates_the_contract_alert_and_makes_no_new_alert(store):
    ev = _decide(store, "t-idx-1000", "STAGED_BREAKOUT", "index", at("10:00:00"))["event_id"]
    _pass(store, [_row(store, ev, 1.25)], at("10:02:00"))
    assert _pass(store, [_row(store, ev, 1.26)], at("10:02:12")) == {"READY": 1}
    [sent] = _alerts(store)
    assert _pass(store, [_row(store, ev, 0.90)], at("10:08:00")) == {"NO_LONGER_TAKEABLE": 1}
    _pass(store, [_row(store, ev, 1.30)], at("10:30:00"))
    assert _pass(store, [_row(store, ev, 1.30)], at("10:30:12")) == {"READY": 1, "JOINED_CONTRACT": 1}
    assert _alerts(store) == [sent], "old code: a second alert (READY_TO_TAKE 'Ready again'), a second sound"
    with store.connect() as conn:
        said = service.updates(conn, SESSION, record.stable_id("option_lane", "idea", "t-idx-1000"))
    assert [(u["state"], u["episode"], u["alert_id"]) for u in said][-1] == ("READY", 2, sent["alert_id"])
    assert said[-1]["words"] == "Ready again, verified at 10:30: second time today, first at 10:02"


# ── 3. another idea on the same contract: an update on the running alert ─────────────────────────────────────────────

def test_a_second_idea_ready_on_the_contract_is_an_update_on_its_running_alert(store, monkeypatch):
    ev1 = _decide(store, "t-idx-1000", "STAGED_BREAKOUT", "index", at("10:00:00"))["event_id"]
    monkeypatch.setattr(agree, "alerted_contract", lambda *a, **k: None)   # a second idea on the contract (another path)
    ev2 = _decide(store, "t-scn-1015", "OPENING_RANGE", "scenario", at("10:15:00"))["event_id"]
    _pass(store, [_row(store, ev1, 1.25)], at("10:20:00"))
    assert _pass(store, [_row(store, ev1, 1.25)], at("10:20:12")) == {"READY": 1}
    [sent] = _alerts(store)
    _pass(store, [_row(store, ev2, 1.25)], at("10:21:00"))
    assert _pass(store, [_row(store, ev2, 1.25)], at("10:21:12")) == {"READY": 1, "JOINED_CONTRACT": 1}
    assert _alerts(store) == [sent], "old code: the second idea's own alert and sound"
    with store.connect() as conn:
        last = service.updates(conn, SESSION, record.stable_id("option_lane", "idea", "t-scn-1015"))[-1]
    assert last["alert_id"] == sent["alert_id"] and last["words"].startswith(service.AGREES)


# ── 4. the Desk: one card per contract that counts and names the rules ───────────────────────────────────────────────

def _lane(tid: str, ts: str, hm: str, rule: str, idea_id: str | None = None) -> dict:
    return {"trigger_id": tid, "symbol": ts[:8], "tradingsymbol": ts, "side": "CE", "status": "Not alerted",
            "words": "Not alerted: spread 2.5% (max 1%)", "at": f"2026-11-09T{hm}:00+05:30", "idea_id": idea_id,
            "rule": rule}


def _build(items: list[dict], lanes: list[dict], agree: dict | None = None) -> list[dict]:
    queue = {"items": items, "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": [],
             "why_none": {"text": "", "lane_rows": lanes, **({"agree": agree} if agree else {})}}
    return desk_view.build(monitor_result(queue=queue, alerts=[], waiting=[], active=[]), {"version": "m"})["rows"]


def _fact(row: dict, name: str):
    return next((f["value"] for f in row.get("facts") or [] if f["name"] == name), None)


def test_info_rows_of_one_contract_are_one_card_with_the_rules_named():
    fin = "FINNIFTY26DEC28300CE"
    lanes = [_lane(f"f{i}", fin, f"1{i}:30", "Index · staged breakout") for i in range(6)]
    lanes.append(_lane("g", fin, "15:40", "F&O breakout/breakdown"))
    lanes.append(_lane("h", "SAGILITY26NOV45CE", "12:15", "Watchlist · staged breakout"))
    rows = [r for r in _build([], lanes) if r["label"].startswith(("Buy Fin NIFTY", "Buy SAGILITY"))]
    assert [r["label"] for r in rows].count("Buy Fin NIFTY DEC 28300 CE") == 1, "old code: seven rows"
    [card] = [r for r in rows if r["label"] == "Buy Fin NIFTY DEC 28300 CE"]
    assert card["key"] == "lane:g", "the newest speaks for the contract"
    assert _fact(card, desk_view.AGREE_FACT) == "Index · staged breakout, F&O breakout/breakdown"
    assert _fact(card, desk_view.SIGNALS_FACT) == "7"
    assert {"text": "2 rules agree", "tone": "info", "title": "Index · staged breakout, F&O breakout/breakdown"} in card["chips"]
    [sag] = [r for r in rows if r["label"].startswith("Buy SAGILITY")]
    assert "chips" not in sag or not any("agree" in c["text"] for c in sag["chips"]), "one rule: nothing to count"
    assert all("contract_key" not in r and "rule" not in r for r in rows), "the merge keys are never served"


def test_an_idea_card_absorbs_the_info_rows_of_its_contract_and_names_the_joined_rules():
    item = idea("O9", "SAGILITY", "10:05")   # contract SAGILITY26N1025300CE, Ready to take
    ts = item["payload"]["contract"]["tradingsymbol"]
    rows = _build([item], [_lane("x", ts, "11:00", "Index · staged breakout")],
                  agree={"I-O9": ["EMA 9/20 cross, 30 min breakout", "Index · staged breakout"]})
    mine = [r for r in rows if "SAGILITY" in r["label"]]
    assert len(mine) == 1 and mine[0]["key"] == "idea:O9", "old code: the idea and an Info row for one contract"
    assert _fact(mine[0], desk_view.AGREE_FACT) == "EMA 9/20 cross, 30 min breakout, Index · staged breakout"
    # the compact Act now list (the banner and the header count) is the same one card
    result = monitor_result(queue={"items": [item, {**idea("O8", "SAGILITY", "10:10")}], "blocked": [], "hard_to_exit": [],
                                   "held": [], "notices": [], "watch": [], "why_none": {"text": ""}},
                            alerts=[], waiting=[], active=[])
    act = [r for r in desk_view.act_rows(result) if r.get("kind") == "idea"]
    full = [r for r in desk_view.build(result, {"version": "m"})["rows"] if r["band"] == desk_view_words.ACT and r["kind"] == "idea"]
    assert [r["key"] for r in act] == [r["key"] for r in full] == ["idea:O8"], "two ideas on one contract: one card"
