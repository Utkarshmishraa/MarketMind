"""T-2512 (the T-391.3 gap): each personal leg records the idea it came from, and History gets the net per idea type.

The rule (trades/idea_match.py): same contract, same side, first fill at or after the idea was shown and within the
window (config/tracker.yaml, UNCALIBRATED); the closest earlier idea wins; none = Own call. Fixed clock, SIMULATED
ideas and legs; no Kite, no network (httpx MockTransport), no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from trades import analytics, analytics_router, idea_match
from trades.personal_trades import PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

UTC = timezone.utc
SHOWN = datetime(2026, 10, 29, 4, 30, tzinfo=UTC)          # 10:00 IST, SIMULATED
WINDOW = 60.0


def _idea(idea_id: str, shown: datetime, *, symbol="NIFTY26NOV24500CE", side="BUY", family="ORB_BREAKOUT",
          kind="OPTION", exchange="NFO") -> dict:
    contract = {"tradingsymbol": symbol, "exchange": exchange} if kind != "STOCK" else None
    return {"idea_id": idea_id, "kind": kind, "symbol": symbol if kind == "STOCK" else "NIFTY", "side": side,
            "family": family, "contract": contract,
            "events": [{"event_id": f"e-{idea_id}", "type": "IDEA", "at": shown.isoformat()}]}


def _leg(entered: datetime, *, symbol="NIFTY26NOV24500CE", side="BUY", exchange="NFO", leg_id="p1") -> dict:
    return {"id": leg_id, "tradingsymbol": symbol, "exchange": exchange, "side": side,
            "opened_at": entered.isoformat(), "first_seen": entered.isoformat()}


# ── the matching rule ─────────────────────────────────────────────────────────────────────────────────────────────

def test_rule_matches_the_idea_on_the_same_contract_and_side_within_the_window():
    found = idea_match.match_leg(_leg(SHOWN + timedelta(minutes=4)), [_idea("i1", SHOWN)], WINDOW)
    assert found["state"] == "IDEA" and found["idea_id"] == "i1" and found["idea_type"] == "ORB_BREAKOUT"
    assert found["shown_at"] == SHOWN.isoformat()


def test_rule_no_matching_idea_is_own_call_never_a_guess():
    ideas = [_idea("i1", SHOWN, symbol="NIFTY26NOV24600CE"),        # another strike
             _idea("i2", SHOWN, side="SELL"),                         # the other side
             _idea("i3", SHOWN, exchange="BFO")]                      # another exchange
    found = idea_match.match_leg(_leg(SHOWN + timedelta(minutes=4)), ideas, WINDOW)
    assert found["state"] == "OWN_CALL" and found["idea_id"] is None and found["idea_type"] is None
    late = idea_match.match_leg(_leg(SHOWN + timedelta(minutes=61)), [_idea("i1", SHOWN)], WINDOW)
    assert late["state"] == "OWN_CALL", "a fill after the window is not credited to the idea"
    assert idea_match.match_leg({"id": "x", "tradingsymbol": "NIFTY26NOV24500CE", "side": "BUY"},
                                [_idea("i1", SHOWN)], WINDOW)["state"] == "OWN_CALL"   # no entry time
    no_side = _idea("i1", SHOWN, side=None)
    assert idea_match.match_leg(_leg(SHOWN + timedelta(minutes=4)), [no_side], WINDOW)["state"] == "OWN_CALL", \
        "an idea with no stated side is never assumed to be a BUY"


def test_rule_two_ideas_on_the_same_contract_take_the_closest_earlier_one():
    ideas = [_idea("early", SHOWN, family="ORB_BREAKOUT"),
             _idea("closer", SHOWN + timedelta(minutes=20), family="VWAP_RECLAIM"),
             _idea("after", SHOWN + timedelta(minutes=40), family="GAP_FADE")]   # shown after the fill: never
    found = idea_match.match_leg(_leg(SHOWN + timedelta(minutes=30)), ideas, WINDOW)
    assert found["idea_id"] == "closer" and found["idea_type"] == "VWAP_RECLAIM"


def test_rule_an_entry_before_the_idea_was_shown_does_not_match():
    found = idea_match.match_leg(_leg(SHOWN - timedelta(minutes=1)), [_idea("i1", SHOWN)], WINDOW)
    assert found["state"] == "OWN_CALL"


@pytest.mark.parametrize("idea,leg", [
    (_idea("sell", SHOWN, symbol="BANKNIFTY26NOV52000PE", side="SELL", family="PREMIUM_SELL"),
     _leg(SHOWN + timedelta(minutes=2), symbol="BANKNIFTY26NOV52000PE", side="SELL")),               # option sell
    (_idea("fut", SHOWN, symbol="NIFTY26NOVFUT", family="TREND_PULLBACK", kind="FUTURE"),
     _leg(SHOWN + timedelta(minutes=2), symbol="NIFTY26NOVFUT")),                                    # futures
    (_idea("eq", SHOWN, symbol="RELIANCE", family="STOCK_BREAKOUT", kind="STOCK"),
     _leg(SHOWN + timedelta(minutes=2), symbol="RELIANCE", exchange="NSE")),                         # equity
])
def test_rule_is_segment_generic(idea, leg):
    assert idea_match.match_leg(leg, [idea], WINDOW)["idea_id"] == idea["idea_id"]


def test_rule_ignores_a_voided_alert_event():
    idea = _idea("v", SHOWN)
    idea["events"][0]["void_reason"] = "replayed into live"
    assert idea_match.match_leg(_leg(SHOWN + timedelta(minutes=2)), [idea], WINDOW)["state"] == "OWN_CALL"


def test_window_is_the_one_config_value():
    assert idea_match.load_window() == 60.0


def test_days_for_spans_the_window_start():
    # 09:20 IST fill, 60 min window: the window starts the same day; a 600 min window reaches the day before
    entered = datetime(2026, 10, 29, 3, 50, tzinfo=UTC)
    assert idea_match.days_for(_leg(entered), 60) == ["2026-10-29"]
    assert idea_match.days_for(_leg(entered), 600) == ["2026-10-28", "2026-10-29"]


# ── recording on the leg (new legs and the backfill) ──────────────────────────────────────────────────────────────

def _store_leg(tracker, leg_id: str, entered: datetime, **kw) -> None:
    payload = {**_leg(entered, leg_id=leg_id, **kw), "position_key": f"NFO|{kw.get('symbol', 'NIFTY26NOV24500CE')}|NRML",
               "status": "CLOSED", "closed_at": (entered + timedelta(minutes=30)).isoformat()}
    with tracker.repo.connect() as conn:
        conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, closed_at, "
                     "updated_at, payload) VALUES (?,?,?,?,?,?,?,?)",
                     (leg_id, payload["position_key"], "CLOSED", payload["opened_at"], payload["first_seen"],
                      payload["closed_at"], payload["closed_at"], json.dumps(payload)))


def _tracker(tmp_path, ideas_by_day: dict, fail: set | None = None, calls: list | None = None) -> PersonalTracker:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ideas/list" and request.method == "GET"
        day = request.url.params["session"]
        assert request.url.params["mode"] == "live"
        if calls is not None:
            calls.append(day)
        if day in (fail or set()):
            return httpx.Response(503, json={"detail": "down"})
        items = ideas_by_day.get(day, [])
        if request.url.params.get("notified_only") == "true":   # the ideas service leaves never-alerted ideas out
            items = [i for i in items if not i.get("_never_alerted")]
        return httpx.Response(200, json={"items": [{k: v for k, v in i.items() if k != "_never_alerted"} for i in items]})
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(handler))
    t.initialize()
    return t


def _rows(tracker) -> dict:
    with tracker.repo.connect() as conn:
        return {r["position_id"]: dict(r) for r in conn.execute("SELECT * FROM personal_idea_match")}


def test_tracker_records_the_match_once_and_backfills_past_legs(tmp_path):
    past = SHOWN - timedelta(days=7)            # a leg from an earlier session: the backfill, same rule
    calls: list = []
    t = _tracker(tmp_path, {"2026-10-29": [_idea("i1", SHOWN)], "2026-10-22": [_idea("old", past, family="GAP_FADE")]},
                 calls=calls)
    _store_leg(t, "new", SHOWN + timedelta(minutes=3))
    _store_leg(t, "own", SHOWN + timedelta(minutes=3), symbol="NIFTY26NOV24000PE")
    _store_leg(t, "back", past + timedelta(minutes=10))
    now = SHOWN + timedelta(hours=2)
    assert asyncio.run(t.match_ideas(now)) == 3
    rows = _rows(t)
    assert (rows["new"]["state"], rows["new"]["idea_id"], rows["new"]["idea_type"]) == ("IDEA", "i1", "ORB_BREAKOUT")
    assert (rows["own"]["state"], rows["own"]["idea_id"]) == ("OWN_CALL", None)
    assert (rows["back"]["state"], rows["back"]["idea_type"]) == ("IDEA", "GAP_FADE")
    assert rows["new"]["basis"] == "RULE" and rows["new"]["window_minutes"] == 60.0
    calls.clear()
    assert asyncio.run(t.match_ideas(now)) == 0 and calls == [], "idempotent: a recorded leg is never read again"


def test_tracker_writes_nothing_when_the_ideas_read_fails(tmp_path):
    t = _tracker(tmp_path, {}, fail={"2026-10-29"})
    _store_leg(t, "p1", SHOWN + timedelta(minutes=3))
    assert asyncio.run(t.match_ideas(SHOWN + timedelta(hours=1))) == 0
    assert _rows(t) == {}, "an unreachable ideas service is never an Own call"


def test_owner_unlink_wins_and_a_new_link_is_recorded_again(tmp_path):
    t = _tracker(tmp_path, {"2026-10-29": [_idea("i1", SHOWN), _idea("i2", SHOWN - timedelta(minutes=5),
                                                                     family="VWAP_RECLAIM")]})
    _store_leg(t, "p1", SHOWN + timedelta(minutes=3))
    t.record_idea_link("p1", {"action": "UNLINK"})
    asyncio.run(t.match_ideas(SHOWN + timedelta(hours=1)))
    assert (_rows(t)["p1"]["state"], _rows(t)["p1"]["basis"]) == ("OWN_CALL", "USER_UNLINK")
    t.record_idea_link("p1", {"action": "LINK", "idea_id": "i2"})
    assert _rows(t) == {}, "the owner's link clears the recorded match"
    asyncio.run(t.match_ideas(SHOWN + timedelta(hours=1)))
    assert (_rows(t)["p1"]["idea_id"], _rows(t)["p1"]["basis"]) == ("i2", "USER_LINK")


# ── the read model: net per idea type on the one P&L basis ────────────────────────────────────────────────────────

def _closed(leg_id: str, net: float | None, gross: float | None = None) -> dict:
    return {"id": leg_id, "tradingsymbol": "NIFTY26NOV24500CE", "entry_at": "2026-10-29T04:35:00+00:00",
            "exit_at": "2026-10-29T05:35:00+00:00", "net_pnl": net, "gross_pnl": gross if gross is not None else net,
            "costs": {"total": 40.0}, "side": "BUY", "kind": "OPTION"}


def test_read_model_net_per_idea_type_with_own_call_and_not_checked():
    rows = [_closed("a", 1200.0), _closed("b", -300.0), _closed("c", 500.0), _closed("d", -900.0),
            _closed("e", None), _closed("f", 50.0)]
    matches = {"a": {"state": "IDEA", "idea_type": "ORB_BREAKOUT"}, "b": {"state": "IDEA", "idea_type": "ORB_BREAKOUT"},
               "c": {"state": "IDEA", "idea_type": "VWAP_RECLAIM"}, "d": {"state": "OWN_CALL", "idea_type": None},
               "e": {"state": "OWN_CALL", "idea_type": None}}
    body = analytics.report(rows, date(2026, 10, 29), date(2026, 10, 29), "today", "net",
                            datetime(2026, 10, 29, 12, tzinfo=UTC), idea_matches=matches)["by_idea_type"]
    assert body["rows"] == [
        {"kind": "IDEA", "idea_type": "ORB_BREAKOUT", "trades": 2, "wins": 1, "losses": 1, "net_pnl": 900.0,
         "n_unpriced": 0},
        {"kind": "IDEA", "idea_type": "VWAP_RECLAIM", "trades": 1, "wins": 1, "losses": 0, "net_pnl": 500.0,
         "n_unpriced": 0},
        {"kind": "OWN_CALL", "idea_type": None, "trades": 2, "wins": 0, "losses": 1, "net_pnl": -900.0,
         "n_unpriced": 1}]
    assert body["not_checked"] == 1 and body["trades"] == 6


def test_analytics_route_reads_the_recorded_matches(tmp_path, monkeypatch):
    t = _tracker(tmp_path, {"2026-10-29": [_idea("i1", SHOWN)]})
    _store_leg(t, "a", SHOWN + timedelta(minutes=3))
    asyncio.run(t.match_ideas(SHOWN + timedelta(hours=1)))
    monkeypatch.setattr(t, "closed_trades", lambda start, end: {"items": [_closed("a", 700.0), _closed("z", -100.0)]})
    body = analytics_router.compute(t, "today", now=datetime(2026, 10, 29, 12, tzinfo=UTC))["by_idea_type"]
    assert body["rows"][0] == {"kind": "IDEA", "idea_type": "ORB_BREAKOUT", "trades": 1, "wins": 1, "losses": 0,
                               "net_pnl": 700.0, "n_unpriced": 0}
    assert body["not_checked"] == 1


def test_t2909_a_leg_on_a_never_alerted_idea_matches_it(tmp_path):
    """T-2909 (5 Nov, QPOWER: 11 such legs): the Tracker read only notified ideas (notified_only=true), so a trade on
    an idea the Desk showed but never alerted (the Desk reads every idea since T-2877) was an own call."""
    t = _tracker(tmp_path, {"2026-10-29": [{**_idea("quiet", SHOWN), "_never_alerted": True}]})
    _store_leg(t, "p1", SHOWN + timedelta(minutes=3))
    assert asyncio.run(t.match_ideas(SHOWN + timedelta(hours=1))) == 1
    assert (_rows(t)["p1"]["state"], _rows(t)["p1"]["idea_id"]) == ("IDEA", "quiet")


# ── T-2928 / T-2929: the ideas service's link is kept after the idea ended; the chase check uses the idea's entry ─────

def _linked_idea(position_id: str, state: str = "CLOSED") -> dict:
    """MUTHOOTFIN 2850 CE, 5 Nov (SIMULATED): alerted 09:45, linked automatically to the 14:28 buy, expired 15:00."""
    idea = _idea("d1a2", SHOWN, family="STAGED_BREAKOUT")
    idea["events"].append({"event_id": "x-d1a2", "type": "IDEA_EXPIRED", "at": (SHOWN + timedelta(hours=5)).isoformat()})
    return {**idea, "status": "EXPIRED", "entry": 88.5,
            "approval": {"link_state": state, "link_id": "L1", "position_id": position_id, "close_kind": "EARLY_EXIT"}}


def test_t2928_the_ideas_service_link_wins_over_the_window_and_keeps_the_idea_entry():
    late = _leg(SHOWN + timedelta(hours=4, minutes=43), leg_id="mut")   # outside the 60 min rule window
    assert idea_match.match_leg(late, [_linked_idea("mut")], WINDOW)["state"] == "OWN_CALL"
    found, basis = idea_match.decide(late, [_linked_idea("mut")], WINDOW)
    assert (found["state"], found["idea_id"], found["idea_entry"], basis) == ("IDEA", "d1a2", 88.5, "IDEA_LINK")
    other, basis = idea_match.decide(late, [_linked_idea("someone-else")], WINDOW)
    assert (other["state"], basis) == ("OWN_CALL", "RULE")
    skipped, _ = idea_match.decide(late, [_linked_idea("mut", state="SKIPPED")], WINDOW)
    assert skipped["state"] == "OWN_CALL", "only a link that held the leg (ENTERED / CLOSED) counts"


def test_t2928_an_own_call_recorded_while_open_is_matched_again_once_after_the_close(tmp_path):
    """The old code wrote the match once at the first pass after the fill (before the ideas service linked it), so the
    closed leg stayed 'personal trade, no alert linked'."""
    t = _tracker(tmp_path, {"2026-10-29": [_linked_idea("mut")]})
    entered = SHOWN + timedelta(hours=4, minutes=43)
    _store_leg(t, "mut", entered)   # closed 30 min after the entry
    with t.repo.connect() as conn:   # the first pass, while the leg was open and not linked yet
        idea_match.record(conn, "mut", idea_match.match_leg(_leg(entered, leg_id="mut"), [], WINDOW), "RULE", WINDOW,
                          entered + timedelta(seconds=20))
    assert asyncio.run(t.match_ideas(entered + timedelta(hours=1))) == 1
    row = _rows(t)["mut"]
    assert (row["state"], row["idea_id"], row["basis"], row["idea_entry"]) == ("IDEA", "d1a2", "IDEA_LINK", 88.5)
    assert t.trade_idea("mut") == {"idea_id": "d1a2", "basis": "IDEA_LINK", "idea_entry": 88.5}
    calls: list = []
    t2 = _tracker(tmp_path, {"2026-10-29": []}, calls=calls)
    assert asyncio.run(t2.match_ideas(entered + timedelta(hours=2))) == 0 and calls == [], "re-checked once, then never"


def test_t2928_an_own_call_rechecked_after_close_with_no_link_stays_own_call_and_is_not_read_again(tmp_path):
    calls: list = []
    t = _tracker(tmp_path, {"2026-10-29": []}, calls=calls)
    entered = SHOWN + timedelta(minutes=3)
    _store_leg(t, "own", entered)
    with t.repo.connect() as conn:
        idea_match.record(conn, "own", idea_match.match_leg(_leg(entered, leg_id="own"), [], WINDOW), "RULE", WINDOW,
                          entered + timedelta(seconds=20))
    assert asyncio.run(t.match_ideas(entered + timedelta(hours=1))) == 0 and calls == ["2026-10-29"]
    assert _rows(t)["own"]["state"] == "OWN_CALL"
    calls.clear()
    assert asyncio.run(t.match_ideas(entered + timedelta(hours=2))) == 0 and calls == []


def test_t2929_the_closed_leg_chase_check_is_measured_against_the_linked_idea_entry():
    from trades.personal_rules import chase_check
    label = "Fill within the chase limit 10%"
    leg = {"side": "BUY", "entry_price": 72.075}
    kept = chase_check(leg, label, 10.0, True, 88.5)
    assert kept["status"] == "KEPT" and "fill 72.08 vs the idea's entry 88.5" in kept["detail"]
    assert "18.6% better than the entry" in kept["detail"]   # old: "(-18.6% against you)"
    assert "11.9% against you" in chase_check({"side": "BUY", "entry_price": 99.0}, label, 10.0, True, 88.5)["detail"]
    assert chase_check({"side": "BUY", "entry_price": 99.0}, label, 10.0, True, 88.5)["status"] == "BROKEN"
    assert chase_check({"side": "SELL", "entry_price": 79.0}, label, 10.0, True, 88.5)["status"] == "BROKEN"
    assert chase_check(leg, label, 10.0, True, None)["status"] == "UNAVAILABLE"
    assert chase_check(leg, label, 10.0, False, 88.5) == {"id": "chase", "label": label, "status": "N/A",
                                                         "detail": "personal trade, no alert linked"}
