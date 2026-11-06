"""T-3111 (owner 6 Nov 2026 evening): alert words and records that told the truth about nothing.

* A liquidity alert never borrows an idea's title; a leg's IMPROVED is info tier; a failed read never opens "Harder to exit".
* Held entry cards name their real reason; lifecycle rows never read "lapsed"; history shows the idea's contract now.
* History joins acks through the alert they name; `shown` is gone; recorded_at is stated not to be a delivery time.
* The Desk verdict, its failing check and the pass counts are stored when they change; the day's story reads them.
* First strike refusals survive a restart; rules unreadable inside a save raise a monitoring cause.
Every quote, idea and position here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas import alert_history
from ideas.alert_history import AlertHistory, default_source, default_states, idea_contracts
from ideas.alerts import service
from ideas.alerts.facts import LIQUIDITY_IMPROVED, LIQUIDITY_WORSENED
from ideas.ideas import liquidity, monitor, quiet_log
from ideas.ideas.store import IdeaStore
from ideas.inbox import ALERT_ONLY, LAPSED, hold_note

UTC = timezone.utc
T0 = datetime(2026, 11, 6, 5, 5, 13, tzinfo=UTC)   # 10:35:13 IST, SIMULATED
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 500}
DAY = "2026-11-06"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _quote(spread=1.0, bid=9.9, verdict="OK", reasons=()):
    return {"verdict": verdict, "bid": bid, "ask": 10.0, "spread_pct": spread, "volume_lots": 200, "oi_lots": 900,
            "limits": LIMITS, "as_of": T0.isoformat(), "reasons": list(reasons)}


def _leg(quote, fresh=True):
    return {"subject": "pos:P1", "position_id": "P1", "tradingsymbol": "X26NOV100CE", "quote": quote, "fresh": fresh,
            "why": None if fresh else "pending", "age_s": 1.0, "title": "SIMULATED X NOV 100 CE"}


def _alerts(conn):
    rows = conn.execute("SELECT kind, severity, title, state, detail_json FROM alerts").fetchall()
    return {r[0]: {"severity": r[1], "title": r[2], "state": r[3], "detail": json.loads(r[4] or "{}")} for r in rows}


# ── item 1: no idea branch, titles from the kind, a leg's IMPROVED is info ──────────────────────────────────────────

def test_an_idea_card_never_raises_a_liquidity_alert_whatever_its_first_quote(store):
    from ideas.ideas import journal
    journal.ensure_schema(store)
    with store.connect() as conn:
        conn.execute("INSERT INTO idea_alert_snapshots (event_id, idea_id, mode, first_shown_at, quote_verdict)"
                     " VALUES ('e1', 'I1', 'LIVE', ?, 'THIN')", (T0.isoformat(),))
        card = {"subject": "idea:I1", "idea_id": "I1", "tradingsymbol": "HAVELLS26NOV1080CE", "quote": _quote(), "fresh": True,
                "age_s": 1.0, "title": "APPROACHING · HAVELLS NOV 1080 CE"}
        service.report_liquidity_in(conn, [card], T0)
        assert _alerts(conn) == {}, "old code: LIQUIDITY_IMPROVED at action tier with the notice's title"


def test_a_legs_titles_come_from_the_kind_and_improved_is_info(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg(_quote(3.0, verdict="THIN"))], T0)
        service.report_liquidity_in(conn, [_leg(_quote(1.0))], T0 + timedelta(minutes=1))
        got = _alerts(conn)
    assert got[LIQUIDITY_WORSENED]["title"] == "Harder to exit · SIMULATED X NOV 100 CE"
    assert got[LIQUIDITY_WORSENED]["severity"] == "action"
    assert got[LIQUIDITY_IMPROVED]["title"] == "Easier to exit · SIMULATED X NOV 100 CE"
    assert got[LIQUIDITY_IMPROVED]["severity"] == "info", "old code: action tier for good news nobody must act on"


# ── item 2: our failed read is not a thin book ──────────────────────────────────────────────────────────────────────

NOT_FOUND = _quote(None, None, "NO_QUOTE", ["contract not found in the live option chain"])


def test_a_failed_read_never_opens_harder_to_exit(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg(NOT_FOUND)], T0)
        assert _alerts(conn) == {}, "old code: all 6 legs WORSENED on 'contract not found', cleared 66 s later"


def test_a_failed_read_holds_an_open_alert_and_never_clears_it(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg(_quote(3.0, verdict="THIN"))], T0)
        service.report_liquidity_in(conn, [_leg(NOT_FOUND)], T0 + timedelta(minutes=1))
        got = _alerts(conn)
    assert got[LIQUIDITY_WORSENED]["state"] == "FIRING" and got[LIQUIDITY_WORSENED]["detail"]["read"] == "UNAVAILABLE"
    assert "contract not found" in got[LIQUIDITY_WORSENED]["detail"]["reason"] and LIQUIDITY_IMPROVED not in got


def test_a_real_no_bid_with_a_good_lookup_still_fires(store):
    chain = {"source": "KITE_WS_LIVE", "timestamp": T0.isoformat(), "lot_size": 1000, "strikes": [{"strikePrice": 100.0, "CE": {
        "tradingsymbol": "X26NOV100CE", "bidprice": 0, "askPrice": 10.0, "lastPrice": 9.0, "totalTradedVolume": 500000,
        "openInterest": 900000}}]}
    limits = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
    real = liquidity.build_quote(chain, {"tradingsymbol": "X26NOV100CE", "lot_size": 1000}, limits, T0)
    assert real["verdict"] == "NO_QUOTE", "the words facts.NO_BID_REASON recognises must stay liquidity._judge's own"
    with store.connect() as conn:
        service.report_liquidity_in(conn, [_leg(real)], T0)
        assert _alerts(conn)[LIQUIDITY_WORSENED]["state"] == "FIRING"


def test_a_quote_without_a_side_is_still_found_by_its_tradingsymbol(monkeypatch):
    """The found cause of the 10:35:13 burst's words: a quote without option_type makes a one-row chain under the key ''."""
    monkeypatch.setattr(monitor, "option_quality", lambda: {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100,
                                                            "min_option_oi": 500})
    quote = {"tradingsymbol": "X26NOV100CE", "source": "KITE_WS_LIVE", "timestamp": (T0 - timedelta(seconds=1)).isoformat(),
             "lot_size": 1000, "strike": None, "option_type": None,
             "leg": {"tradingsymbol": "X26NOV100CE", "bidprice": 9.9, "askPrice": 10.0, "lastPrice": 10.0,
                     "totalTradedVolume": 500000, "openInterest": 900000}}
    asked = []

    async def quotes(contracts):
        asked.extend(contracts)
        return {"X26NOV100CE": (quote, None)}
    state = {"active": [{"position_id": "P1", "key": "P1", "tradingsymbol": "X26NOV100CE", "lot_size": 1000, "quantity": 1000,
                         "side": "BUY", "ltp": 10.0, "underlying": "X"}], "pending": []}
    asyncio.run(monitor._exit_values(state, quotes, T0))
    assert asked[0]["option_type"] == "CE", "the side comes from the tradingsymbol when the row has none"
    assert state["liquidity_watch"][0]["quote"]["verdict"] == "OK", "old code: NO_QUOTE 'contract not found'"


# ── item 3: words ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_held_entry_card_names_its_real_reason(store):
    label = "Against the market now: NIFTY down."
    row = store.inbox.accept(event_id="e1", source="IDEAS", category="OPTION_IDEA", title="IDEA · X", message="m",
                             payload={"idea_id": "I1", "event_type": "IDEA", "detail": {"market_now": {"held": True, "label": label}}},
                             symbol="X", status=ALERT_ONLY)
    assert row["decision_note"] == f"Information only: {label}", "old code: 'T-229: personal event, not approvable'"
    assert "T-229" not in hold_note("PERSONAL_TRADE", {})
    assert hold_note("OPTION_IDEA", {"event_type": "IDEA_CANCELLED"}).startswith("Cancelled before its entry traded")


def test_a_row_stored_with_the_old_note_reads_its_real_reason(store):
    with store.connect() as conn:
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, source, category, test, title, message,"
                     " payload_json, status, decision_note) VALUES ('old', ?, 'IDEAS', 'OPTION_IDEA', 0, 't', 'm', ?, 'ALERT_ONLY',"
                     " 'T-229: personal event, not approvable')",
                     (T0.isoformat(), json.dumps({"event_type": "ENTRY_MISSED"})))
    assert store.inbox.get("old")["decision_note"].startswith("Seen too late to enter")


def test_a_target_row_never_lapses_an_entry_card_still_does(store):
    cfg = monitor.load_monitoring()
    close = datetime(2026, 11, 6, 10, 10, tzinfo=UTC)   # 15:40 IST: past every lapse rule of the day
    for event_id, kind in (("t1", "TARGET_1_HIT"), ("n1", "NEW_IDEA")):
        store.inbox.accept(event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"{kind} · X", message="m",
                           payload={"idea_id": "I1", "event_type": kind}, symbol="X", event_at=T0.isoformat())
    items = store.inbox.select(statuses=["PENDING_APPROVAL"])
    projected = {i["event_id"]: dict(i) for i in items}
    monitor.project_lapses(store, list(projected.values()), close, None, cfg)
    assert projected["t1"]["status"] == ALERT_ONLY and "lapsed" not in projected["t1"]["decision_note"].lower()
    monitor.sweep(store, close, None, cfg)
    target, entry = store.inbox.get("t1"), store.inbox.get("n1")
    assert target["status"] == ALERT_ONLY and "lapsed" not in target["decision_note"].lower(), "old code: 'lapsed: end of session'"
    assert entry["status"] == LAPSED and entry["decision_note"].startswith("lapsed: ")
    assert projected["t1"]["decision_note"] == target["decision_note"], "the read shows what the sweep stores"


def test_history_shows_the_contract_the_idea_has_now_and_keeps_the_first():
    row = {"tradingsymbol": "HAVELLS26NOV1080CE", "summary": "APPROACHING · HAVELLS NOV 1080 CE · LATE 3 min", "name": "x"}
    alert_history._with_current_contract(row, {"tradingsymbol": "HAVELLS26NOV1090CE", "display_name": "HAVELLS NOV 1090 CE"})
    assert row["summary"] == "APPROACHING · HAVELLS NOV 1090 CE · LATE 3 min" and row["name"] == "HAVELLS NOV 1090 CE"
    assert row["tradingsymbol"] == "HAVELLS26NOV1090CE" and row["first_contract"] == "HAVELLS26NOV1080CE"


# ── item 4: history ─────────────────────────────────────────────────────────────────────────────────────────────────

class _Clock:
    def __call__(self):
        return T0 + timedelta(hours=1)


def _history(store):
    return AlertHistory(store, default_source(store), clock=_Clock(), states=default_states(store), contracts=idea_contracts(store))


def _fire(store, ref="ref-1", subject="pos:P1", at=T0, kind="STOP_HIT"):
    from ideas.alerts.model import Fact
    with store.connect() as conn:
        return service.report_in(conn, Fact(kind=kind, subject=subject, severity="critical", producer="T", producer_ref=ref, at=at,
                                            title="SIMULATED", category="PERSONAL_TRADE", position_id="P1"), at)


def test_history_counts_an_ack_stored_by_alert_key(store):
    fired = _fire(store)
    with store.connect() as conn:
        service.record_ack(conn, fired["alert_key"], "ACK", now=T0 + timedelta(minutes=2))
    body = _history(store).day(DAY)
    assert body["by_state"]["acked"] == 1 and body["items"][0]["acked"] is True, "old code: joined on the producer ref: acked 0"


def test_an_ack_before_a_refire_does_not_cover_the_new_firing(store):
    history = _history(store)
    fired = _fire(store, "ref-1", "pos:P9", T0, "STOP_HIT")
    history.day(DAY)   # the mirror holds one row per firing it saw
    with store.connect() as conn:
        service.record_ack(conn, fired["alert_key"], "ACK", now=T0 + timedelta(minutes=2))
        conn.execute("UPDATE alerts SET cooldown_s=0 WHERE alert_id=?", (fired["alert_id"],))
        service._resolve(conn, fired["alert_id"], T0 + timedelta(minutes=3), "CONDITION_CLEARED", "T")
    again = _fire(store, "ref-2", "pos:P9", T0 + timedelta(hours=1), "STOP_HIT")
    assert again["decision"] in ("REFIRED", "FIRED", "REFIRE"), again
    rows = {r["event_id"]: r for r in history.day(DAY)["items"]}
    assert rows["ref-1"]["acked"] is True and rows["ref-2"]["acked"] is False


def test_shown_is_gone_and_recorded_at_is_stated(store):
    _fire(store)
    history = _history(store)
    body = history.day(DAY)
    assert "shown" not in body["by_state"] and "shown" not in body["items"][0]
    assert "shown" not in alert_history.CSV_FIELDS
    assert "recorded_at is when this list copied it" in body["note"]
    with pytest.raises(alert_history.HistoryError):
        history.mark([{"event_id": "x", "state": "SHOWN"}])


# ── item 5: stored verdicts and the day's story ─────────────────────────────────────────────────────────────────────

def _card(event_id="e1", idea="I1", action="WATCH", reason="Idea type not proven on paper"):
    return {"event_id": event_id, "symbol": "X", "desk_action": action, "watch_reason": reason, "event_at": T0.isoformat(),
            "payload": {"idea_id": idea, "symbol": "X", "contract": {"display_name": "X NOV 100 CE"}}}


WHY = {"setups": 1, "ready": 0, "counts": [{"reason": "idea type not proven on paper", "count": 1}]}


def test_a_verdict_is_stored_once_per_change_with_its_failing_check(store):
    assert quiet_log.record_verdicts(store, [(_card(), "unproven")], WHY, T0) == 1
    assert quiet_log.record_verdicts(store, [(_card(), "unproven")], WHY, T0 + timedelta(seconds=30)) == 0, "no change, no row"
    assert quiet_log.record_verdicts(store, [(_card(reason="Failed liquidity"), "liquidity")], WHY, T0 + timedelta(minutes=1)) == 1
    with store.connect() as conn:
        rows = conn.execute("SELECT failing_check, reason FROM card_verdict_log ORDER BY id").fetchall()
        passes = conn.execute("SELECT COUNT(*) FROM desk_pass_counts WHERE lane='desk'").fetchone()[0]
    assert [r[0] for r in rows] == ["unproven", "liquidity"] and rows[1][1] == "Failed liquidity"
    assert passes == 1, "the same counts are one row"


def test_only_the_worker_pass_writes_a_verdict(store, monkeypatch):
    from ideas.ideas import desk_action

    def fake_stamp(lanes, ready=None, advisory=None, seen=None):
        seen.append((_card(), "unproven"))
        return []
    monkeypatch.setattr(desk_action, "stamp", fake_stamp)
    now = T0
    monitor._stamp_desk(store, {}, now, False)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM card_verdict_log").fetchone()[0] == 0, "a GET never writes (T-442)"
    monitor._stamp_desk(store, {}, now, True)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM card_verdict_log").fetchone()[0] == 1


def test_the_day_story_says_what_fired_what_it_did_and_why_it_was_held(store):
    from ideas.alerts.model import Fact
    with store.connect() as conn:
        service.report_in(conn, Fact(kind="NEW_IDEA", subject="idea:I1", severity="action", producer="T", producer_ref="r1", at=T0,
                                     title="NEW IDEA · X", category="OPTION_IDEA", idea_id="I1"), T0)
    quiet_log.record_verdicts(store, [(_card(), "unproven")], WHY, T0)
    story = quiet_log.day_story(store, None, date(2026, 11, 6), T0)
    row = story["ideas"][0]
    assert row["idea_id"] == "I1" and row["fired"][0]["kind"] == "NEW_IDEA"
    assert row["held"]["check"] == "unproven" and row["held"]["words"] == "idea type not proven on paper"
    assert row["paper"]["label"] == "PAPER / SIMULATED" and row["paper"]["net_r"] is None
    assert story["desk_counts"]["setups"] == 1


def test_the_lane_counters_of_a_pass_are_stored(store):
    quiet_log.record_lane_pass(store, {"fast_universe": 739, "fast_checked": 120, "other": 1}, T0)
    story = quiet_log.day_story(store, None, date(2026, 11, 6), T0)
    assert story["lane_counts"]["fast_universe"] == 739 and story["lane_passes"] == 1 and "other" not in story["lane_counts"]


# ── item 6: first refusals survive a restart; unreadable rules are never silent ─────────────────────────────────────

def test_the_first_refusal_survives_a_restart_and_is_never_moved_later(store):
    day = date(2026, 11, 6)
    first = {"HAVELLS CE": {"session": DAY, "at": "2026-11-06T09:50:00+05:30", "tried": ["A"]}}
    quiet_log.remember_refusals(store, first, day)
    later = {"HAVELLS CE": {"session": DAY, "at": "2026-11-06T10:35:00+05:30", "tried": ["B"]}}
    quiet_log.remember_refusals(store, later, day)
    assert quiet_log.stored_refusals(store, day)["HAVELLS CE"]["at"] == "2026-11-06T09:50:00+05:30", "old code: memory: '10:35'"


def test_rules_unreadable_in_a_save_become_a_monitoring_cause(store, monkeypatch, caplog):
    from ideas.ideas import params, risk_gate

    def boom(*a, **k):
        raise OSError("SIMULATED unreadable")
    monkeypatch.setattr(risk_gate, "load_config", boom)
    monkeypatch.setattr(params, "load_params", boom)
    store.save_ideas([])
    assert {"idea settings", "risk settings"} <= set(store.last_save["rules_unreadable"]), "old code: swallowed, no log"
    assert "save_ideas_rules_unreadable" in caplog.text
    causes = monitor.monitoring_causes(store, {}, None)
    assert "RULES_UNREADABLE: risk settings" in causes and "RULES_UNREADABLE: idea settings" in causes
    monkeypatch.undo()
    store.save_ideas([])
    assert monitor.monitoring_causes(store, {}, None) == [], "a save that reads them clears the cause (and the alert)"
