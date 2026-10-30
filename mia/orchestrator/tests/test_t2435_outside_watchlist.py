"""T-2435 your watchlist of outside calls (owner 30 Oct 2026: "search and add option call to watchlist which i can use as
tracking or buying alerts coming from liquid so both me and system is aware of it").

Before T-2435 a call could only be pasted as text (the Liquide and Telegram apps block copying), had no WATCHING /
BOUGHT state, was never priced live, raised no alert and was never linked to a Kite position: orchestrator.
outside_watchlist did not exist and outside_calls had no marks, so every test here failed on the old code.
SIMULATED fixtures with a fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import clock as clk
from orchestrator import outside_calls as oc
from orchestrator import outside_watchlist as ow
from orchestrator.alerts import feed
from orchestrator.alerts import service as alert_service
from orchestrator.ideas.store import IdeaStore

IST = clk.IST
SESSION = datetime(2026, 11, 2, 10, 30, tzinfo=IST)    # a Monday session, SIMULATED
SUNDAY = datetime(2026, 11, 1, 10, 30, tzinfo=IST)
SYMBOL = "NIFTY26N0322750CE"


def catalogue_row(strike=22750.0, side="CE", expiry="2026-11-03", token=12345, symbol=SYMBOL, name="NIFTY"):
    return {"instrument_token": token, "provider_symbol": f"NFO:{symbol}", "display_name": name, "underlying": name,
            "symbol": symbol, "exchange": "NFO", "segment": "NFO-OPT", "option_type": side, "expiry": expiry,
            "strike": strike, "lot_size": 65, "tick_size": 0.05}


ROWS = [catalogue_row(), catalogue_row(22800.0, token=12346, symbol="NIFTY26N0322800CE"),
        catalogue_row(22750.0, "PE", token=12347, symbol="NIFTY26N0322750PE"),
        catalogue_row(22750.0, expiry="2026-11-10", token=12348, symbol="NIFTY26N1022750CE"),
        catalogue_row(51000.0, "PE", "2026-11-25", 22222, "BANKNIFTY26NOV51000PE", "BANKNIFTY"),
        {**catalogue_row(), "instrument_token": 1, "symbol": "NIFTY 50", "exchange": "NSE", "segment": "INDICES",
         "option_type": None, "expiry": None, "strike": None}]
LEVELS = {"entry_kind": "ABOVE", "entry": 219, "stop": 180, "targets": [250, 270, 300]}


def quote(price, at=SESSION, bid=None, ask=None, source="KITE_WS_LIVE", volume=650000, oi=1300000):
    leg = {"tradingsymbol": SYMBOL, "lastPrice": price, "bidprice": bid if bid is not None else price - 0.5,
           "askPrice": ask if ask is not None else price + 0.5, "totalTradedVolume": volume, "openInterest": oi}
    return ({"source": source, "timestamp": at.isoformat(), "leg": leg, "option_type": "CE", "strike": 22750.0,
             "lot_size": 65}, None)


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    monkeypatch.setattr(ow, "max_open", lambda: (20, None))
    with clk.use(clk.ManualClock(SESSION)):
        yield db, store


def save(db, state="WATCHING", levels=LEVELS, row=None, source=""):
    return oc.save(db, {"instrument_token": 12345, "levels": levels, "state": state, "source": source,
                        "confirm": True}, row or ROWS[0], ROWS)


# -- search ----------------------------------------------------------------------------------------------------------
def test_search_finds_the_contract_in_the_catalogue_nearest_expiry_first():
    hits = ow.search(ROWS, "NIFTY 22750 CE", date(2026, 11, 2))
    assert [h["tradingsymbol"] for h in hits] == [SYMBOL, "NIFTY26N1022750CE"]
    assert hits[0]["label"] == "NIFTY 3 Nov 2026 22750 CE" and hits[0]["lot_size"] == 65
    assert [h["tradingsymbol"] for h in ow.search(ROWS, "nifty 3 nov 22750", date(2026, 11, 2))] == [SYMBOL, "NIFTY26N0322750PE"]
    assert [h["tradingsymbol"] for h in ow.search(ROWS, "bank nifty 51000 pe", date(2026, 11, 2))] == ["BANKNIFTY26NOV51000PE"]
    assert ow.search(ROWS, "NIFTY 22750 CE", date(2026, 11, 4))[0]["tradingsymbol"] == "NIFTY26N1022750CE"   # expired gone
    assert ow.search(ROWS, "  ", date(2026, 11, 2)) == []


# -- save and append-only marks -----------------------------------------------------------------------------------------
def test_save_watching_and_bought_with_liquide_as_the_default_source(env):
    db, _ = env
    a = save(db)
    b = save(db, "BOUGHT", {**LEVELS, "entry": 220}, source="Telegram")
    assert (a["state"], a["source"], b["state"], b["source"]) == ("WATCHING", "Liquide", "BOUGHT", "Telegram")
    assert a["call"]["tradingsymbol"] == SYMBOL and a["paper"] is None
    items = ow.open_items(db, ROWS, SESSION.date())["items"]
    assert [(i["call_id"], i["state"]) for i in items] == [(b["call_id"], "BOUGHT"), (a["call_id"], "WATCHING")]
    with pytest.raises(oc.CallError):
        oc.save(db, {"instrument_token": 12345, "state": "SOLD", "confirm": True}, ROWS[0], ROWS)


def test_marks_are_append_only_and_a_closed_call_leaves_the_watchlist(env):
    db, _ = env
    saved = save(db)
    assert oc.mark(db, saved["call_id"], {"mark": "BOUGHT"})["mark"] == "BOUGHT"
    with pytest.raises(oc.CallError) as same:
        oc.mark(db, saved["call_id"], {"mark": "BOUGHT"})
    assert same.value.status == 409
    oc.mark(db, saved["call_id"], {"mark": "CLOSED"})
    with pytest.raises(oc.CallError):
        oc.mark(db, saved["call_id"], {"mark": "WATCHING"})
    marks = oc.CallStore(oc.calls_path(db)).marks()[saved["call_id"]]
    assert [m["mark"] for m in marks] == ["WATCHING", "BOUGHT", "CLOSED"]
    assert ow.open_items(db, ROWS, SESSION.date())["items"] == []
    conn = sqlite3.connect(oc.calls_path(db))
    for sql in ("UPDATE outside_call_marks SET mark='WATCHING'", "DELETE FROM outside_call_marks",
                "UPDATE outside_calls SET source='x'"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)
    conn.close()


def test_a_call_without_levels_is_watch_only_and_never_followed_on_paper(env, tmp_path):
    db, _ = env
    saved = save(db, levels={})
    assert saved["paper"] == oc.WATCH_ONLY_NOTE and "watch only" in saved["summary"]
    from orchestrator import paper_ledger as pl
    out = oc.run(db, pl.PaperLedger(pl.ledger_path(db)), SESSION.date(), None, contracts=lambda c, d: None,
                 bars_of=lambda *a: [], quote_near=lambda *a: None)
    assert out["tracked"] == 0


def test_the_level_order_rules_of_the_parser_apply_to_the_search_form():
    with pytest.raises(oc.CallError) as bad:
        oc.call_from_contract(ROWS[0], {"entry": 219, "stop": 230, "targets": [250]})
    assert "not below the entry" in bad.value.problem["reasons"][0]
    rng = oc.call_from_contract(ROWS[0], {"entry_kind": "RANGE", "entry_low": 210, "entry_high": 219, "stop": 180,
                                          "targets": "250/270", "lot": 75})
    assert rng["entry"] == {"kind": "RANGE", "low": 210, "high": 219, "level": 219}
    assert rng["targets"] == [250, 270] and rng["lot_size"] == 75


# -- live quotes: capped, in the pass's one read ------------------------------------------------------------------------
def test_only_the_newest_max_open_calls_are_quoted(env, monkeypatch):
    db, _ = env
    for e in (219, 220, 221):
        save(db, levels={**LEVELS, "entry": e})
    monkeypatch.setattr(ow, "max_open", lambda: (2, None))
    listed = ow.open_items(db, ROWS, SESSION.date())
    assert [i["watched"] for i in listed["items"]] == [True, True, False] and listed["capped"] == 1
    assert "newest 2" in listed["items"][2]["not_watched"]
    assert ow.quote_contracts(listed["items"]) == [{"tradingsymbol": SYMBOL, "instrument_token": 12345, "lot_size": 65,
                                                    "strike": 22750.0, "option_type": "CE"}]


def test_the_config_cap_fails_closed(monkeypatch):
    import config_cache
    monkeypatch.setattr(config_cache, "load_yaml", lambda path: {"outside_watchlist": {"max_open": "lots"}})
    assert ow.max_open()[0] == 0
    monkeypatch.setattr(config_cache, "load_yaml", lambda path: {"outside_watchlist": {"max_open": 20}})
    assert ow.max_open() == (20, None)


def test_the_monitor_pass_quotes_the_watchlist_in_its_one_batched_read(env):
    import asyncio
    from orchestrator.ideas import monitor
    asked = []

    async def quotes(contracts):
        asked.append([c["tradingsymbol"] for c in contracts])
        return {SYMBOL: quote(221)}
    state = {"active": [], "pending": [], "outside_contracts": [{"tradingsymbol": SYMBOL, "instrument_token": 12345}]}
    asyncio.run(monitor._exit_values(state, quotes, SESSION, watch=True))
    assert asked == [[SYMBOL]] and state["outside_answers"][SYMBOL][0]["leg"]["lastPrice"] == 221
    asked.clear()
    asyncio.run(monitor._exit_values({"active": [], "pending": [], "outside_contracts": [{"tradingsymbol": SYMBOL}]},
                                     quotes, SESSION, watch=False))
    assert asked == []   # a GET build never adds the watchlist


# -- level alerts --------------------------------------------------------------------------------------------------------
def report(store, db, answers, now):
    items = ow.open_items(db, ROWS, now.date())["items"]
    with store.connect() as conn:
        return ow.report_levels_in(conn, items, answers, now)


def test_entry_then_target_then_stop_alert_once_each_through_the_one_service(env):
    db, store = env
    saved = save(db)
    assert report(store, db, {SYMBOL: quote(210)}, SESSION) == {}          # below the entry: nothing
    assert report(store, db, {SYMBOL: quote(221)}, SESSION) == {"FIRED": 1}
    assert report(store, db, {SYMBOL: quote(222, SESSION + timedelta(minutes=1))}, SESSION + timedelta(minutes=1)) == {}
    later = SESSION + timedelta(minutes=5)
    assert report(store, db, {SYMBOL: quote(251, later)}, later) == {"FIRED": 1}   # T1 once
    stop_at = SESSION + timedelta(minutes=9)
    assert report(store, db, {SYMBOL: quote(179, stop_at)}, stop_at) == {"FIRED": 1}
    with store.connect() as conn:
        rows = alert_service.read(conn, open_only=False, now=stop_at, limit=50)
        listed = feed.service_only(conn, stop_at)
        refs = ow.reported_levels(conn, [saved["call_id"]])
    mine = sorted((r["kind"], r["title"]) for r in rows)
    assert [k for k, _ in mine] == ["OUTSIDE_CALL_LEVEL"] * 3
    assert ("OUTSIDE_CALL_LEVEL", "Your outside call (Liquide): NIFTY 3 Nov 2026 22750 CE reached the entry 219 (now 221)") in mine
    assert all(r.get("idea_id") is None and r.get("category") == "OUTSIDE_CALL" for r in rows)
    assert {r["kind"] for r in listed} == {"OUTSIDE_CALL_LEVEL"} and len(listed) == 3   # in the app's alert feed
    assert sorted(refs) == [
        f"outside:{saved['call_id']}:{k}" for k in ("ENTRY", "STOP", "T1")]


def test_no_level_alert_off_market_or_on_a_stale_price(env):
    db, store = env
    save(db)
    assert report(store, db, {SYMBOL: quote(260, SUNDAY)}, SUNDAY) == {}
    stale = quote(260, SESSION - timedelta(minutes=10))
    assert report(store, db, {SYMBOL: stale}, SESSION) == {}
    with store.connect() as conn:
        assert alert_service.read(conn, open_only=False, now=SESSION, limit=50) == []


def test_a_bought_call_alerts_its_stop_without_an_entry_alert_and_the_stop_is_critical(env):
    db, store = env
    save(db, "BOUGHT", {**LEVELS, "entry": 230})
    assert report(store, db, {SYMBOL: quote(179)}, SESSION) == {"FIRED": 1}
    with store.connect() as conn:
        (row,) = alert_service.read(conn, open_only=False, now=SESSION, limit=50)
    assert row["severity"] == "critical" and "reached the stop 180" in row["title"]


# -- the rule checks and the card ------------------------------------------------------------------------------------------
def test_the_checks_say_skip_when_chasing_and_pass_near_the_entry(env, monkeypatch):
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "option_quality", lambda: {"max_bid_ask_spread_percent": 5, "min_option_volume": 100,
                                                            "min_option_oi": 100})
    call = save(env[0])["call"]
    contract = ow.contract_of_call(call, ROWS)
    ok = ow.verdict(call, contract, quote(218), SESSION)   # short of the entry: no chase
    assert ok["passes"] and ok["text"] == ow.PASSES and ok["label"] == ow.VERDICT_LABEL
    chased = ow.verdict(call, contract, quote(250), SESSION)
    assert not chased["passes"] and chased["text"].startswith("Skip: chasing")
    stale = ow.verdict(call, contract, quote(220, SESSION - timedelta(minutes=10)), SESSION)
    assert not stale["passes"] and "no fresh price" in stale["text"]
    names = [c["check"] for c in ok["checks"]]
    assert names == ["Liquidity", "Chase", "Risk for one lot", "Time left", "Expiry", "Market view"]


def test_the_market_view_is_the_ideas_regime_rule_and_skips_only_when_that_rule_holds(env, monkeypatch):
    from orchestrator.ideas import intraday_regime, monitor
    monkeypatch.setattr(monitor, "option_quality", lambda: {"max_bid_ask_spread_percent": 5, "min_option_volume": 100,
                                                            "min_option_oi": 100})
    call = save(env[0])["call"]
    contract = ow.contract_of_call(call, ROWS)
    down = {"canonical": "TREND_DOWN", "native": "BREAKDOWN_FORMING", "as_of": (SESSION - timedelta(minutes=2)).isoformat()}
    monkeypatch.setattr(intraday_regime, "settings", lambda params=None: {"max_age_minutes": 15.0, "hold_against": False})
    against = ow.verdict(call, contract, quote(218), SESSION, down)
    view = against["checks"][-1]
    assert view["check"] == "Market view" and view["ok"] is False and "AGAINST the market now" in view["text"]
    assert "this call is bullish" in view["text"] and against["passes"]   # hold_against off: a fact, not a skip
    monkeypatch.setattr(intraday_regime, "settings", lambda params=None: {"max_age_minutes": 15.0, "hold_against": True})
    held = ow.verdict(call, contract, quote(218), SESSION, down)
    assert not held["passes"] and "against MarketMind's market view" in held["text"]
    up = ow.verdict(call, contract, quote(218), SESSION, {**down, "canonical": "TREND_UP", "native": "TREND_UP"})
    assert up["checks"][-1]["ok"] is True and up["passes"]
    unknown = ow.verdict(call, contract, quote(218), SESSION, None)
    assert unknown["checks"][-1]["ok"] is None and "unknown" in unknown["checks"][-1]["text"]


def test_a_bought_card_links_the_kite_position_and_shows_the_distances(env):
    db, _ = env
    save(db, "BOUGHT")
    item = ow.open_items(db, ROWS, SESSION.date())["items"][0]
    body = {"items": [{"tradingsymbol": SYMBOL, "status": "OPEN", "quantity": 65, "avg_price": 220.0, "ltp": 230.0,
                       "pnl": 650.0, "position_id": "p-1"},
                      {"tradingsymbol": "OTHER", "status": "OPEN", "pnl": 1.0}]}
    card = ow.card(item, quote(230), SESSION, body)
    assert card["position"]["pnl"] == 650.0 and card["position"]["position_id"] == "p-1"
    assert card["stop"] == {"level": 180, "points": -50.0, "pct": -21.7} and card["targets"][0]["points"] == 20.0
    assert card["label"] == ow.CARD_LABEL and card["fresh"]
    none = ow.card(item, quote(230), SESSION, {"items": []})
    assert none["position"] is None and none["position_note"] == "no Kite position on this contract today"


# -- routes ------------------------------------------------------------------------------------------------------------
class FakeCatalogue:
    async def catalogue(self):
        return ROWS


def test_routes_search_check_save_mark_and_watchlist(env):
    from orchestrator.outside_calls_router import build_router
    db, _ = env
    reads = []

    async def quote_read(contracts, wait):
        reads.append((tuple(c["tradingsymbol"] for c in contracts), wait))
        return {SYMBOL: quote(221)}
    app = FastAPI()
    app.include_router(build_router(db, watch_market=FakeCatalogue(), quote_read=quote_read))
    client = TestClient(app)
    hits = client.get("/api/orchestrator/outside-calls/search", params={"q": "NIFTY 22750 CE"}).json()["items"]
    assert hits[0]["instrument_token"] == 12345 and reads == []          # search never quotes
    body = {"instrument_token": 12345, "levels": LEVELS, "state": "WATCHING"}
    checked = client.post("/api/orchestrator/outside-calls/parse", json=body).json()
    assert checked["ok"] and checked["verdict"]["label"] == ow.VERDICT_LABEL and reads == [((SYMBOL,), True)]
    saved = client.post("/api/orchestrator/outside-calls", json={**body, "confirm": True}).json()["call"]
    assert saved["state"] == "WATCHING" and saved["verdict"]["quote"]["price"] == 221
    pasted = client.post("/api/orchestrator/outside-calls/parse",
                         json={"text": "NIFTY 3 NOV 22800 CE above 150 T 170 SL 130"}).json()
    assert pasted["call"]["tradingsymbol"] == "NIFTY26N0322800CE" and pasted["source"] == "Liquide"
    assert client.post(f"/api/orchestrator/outside-calls/{saved['call_id']}/mark", json={"mark": "BOUGHT"}).status_code == 200
    view = client.get("/api/orchestrator/outside-calls/watchlist").json()
    (card,) = view["cards"]
    assert card["state"] == "BOUGHT" and card["price"] == 221 and reads[-1] == ((SYMBOL,), False)
    assert client.post("/api/orchestrator/outside-calls/nope/mark", json={"mark": "CLOSED"}).status_code == 404
