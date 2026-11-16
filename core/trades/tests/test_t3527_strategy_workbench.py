"""T-3527 (owner 14 Nov 2026, multi-leg strategy platform, Phase 2): the strategy workbench backend.

Fails on the old code: POST took personal legs only (an idea's or paper strategy could not be stored), no life event
was written from the legs (a strategy stayed ENTERED after its legs closed or expired), a confirmed strategy could not be
dissolved, and no read joined a strategy with its payoff, Greeks, stress and margin.
Every value is SIMULATED (shaped like the tracker's stored legs and market-data's basket-margin answer); fixed clock,
no Kite, no network (market-data is an httpx MockTransport), no orders."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from shared.contracts import strategy_math as sm
from trades import strategies, strategy_workbench as wb
from trades.migrations import MIGRATIONS
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)   # Fri 10:30 IST, in session; a fixed clock
EXPIRY = "2026-11-24"
QUOTED = (NOW - timedelta(seconds=10)).isoformat()


def _pos(pid, *, side="BUY", strike=25000, right="CE", avg=100.0, ltp=100.0, status="OPEN", qty=75, closed_at=None,
         opened="2026-11-13T04:00:00+00:00", unrealised=0.0, kind="OPTION"):
    sign = 1 if side == "BUY" else -1
    return {"id": pid, "position_key": f"NFO|{pid}|NRML", "status": status, "kind": kind, "underlying": "NIFTY",
            "tradingsymbol": f"NIFTY26NOV{strike}{right}" if kind == "OPTION" else "NIFTY26NOVFUT", "exchange": "NFO",
            "side": side, "quantity": sign * qty, "lot_size": 75, "expiry": EXPIRY, "product": "NRML",
            "strike": strike if kind == "OPTION" else None, "option_type": right if kind == "OPTION" else None,
            "opened_at": opened, "first_seen": opened, "closed_at": closed_at, "realised": 0.0,
            "unrealised": unrealised, "avg_price": avg, "ltp": ltp, "price_at": QUOTED, "price_source": "KITE_TICK",
            "underlying_quote": {"ltp": 25050.0, "price_at": QUOTED}, "account_id": "primary"}


def _store(repo, *legs):
    with repo.connect() as conn:
        for pos in legs:
            conn.execute("INSERT OR REPLACE INTO personal_positions (id, position_key, status, opened_at, first_seen, "
                         "closed_at, updated_at, payload, account_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (pos["id"], pos["position_key"], pos["status"], pos["opened_at"], pos["first_seen"],
                          pos.get("closed_at"), NOW.isoformat(), json.dumps(pos), pos["account_id"]))


class _Clock:
    @staticmethod
    def now() -> datetime:
        return NOW


@pytest.fixture()
def book(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    return strategies.StrategyBook(repo, clock=_Clock())


def _idea_leg(ref, *, side="BUY", strike=25000, right="CE", price=100.0, qty=75, **over):
    return {"ref": ref, "instrument_type": "OPTION", "side": side, "option_right": right, "strike": strike,
            "expiry": EXPIRY, "quantity": qty, "lot_size": 75, "price": price, "underlying": "NIFTY", "exchange": "NFO",
            "tradingsymbol": f"NIFTY26NOV{strike}{right}", **over}


def _bull_call(book):
    _store(book.repo, _pos("lc", avg=100.0, ltp=110.0), _pos("sc", side="SELL", strike=25200, avg=40.0, ltp=45.0,
                                                            opened="2026-11-13T04:05:00+00:00"))
    return book.confirm({"legs": [{"position_id": "lc", "role": "LONG_WING"}, {"position_id": "sc", "role": "SHORT_WING"}]},
                        NOW)


# ── (a) ideas and paper strategies through the same store ──
def test_idea_and_paper_strategies_store_their_stated_legs(book):
    idea = book.confirm({"source": "IDEA", "source_ref": "idea-77", "thesis": "bull call spread",
                         "legs": [_idea_leg("idea-77:long"), _idea_leg("idea-77:short", side="SELL", strike=25200,
                                                                        price=40.0)]}, NOW)
    assert idea["source"] == "IDEA" and idea["status"] == "PROPOSED" and idea["source_ref"] == "idea-77"
    assert [e["type"] for e in idea["events"]] == ["PROPOSED"]
    assert [(leg["leg_key"], leg["transaction_side"], leg["entry_price"], leg["quantity"]) for leg in idea["legs"]] == [
        ("IDEA:idea-77:long", "BUY", 100.0, 75.0), ("IDEA:idea-77:short", "SELL", 40.0, 75.0)]
    assert idea["structure"] == "LONG_CALL + SHORT_CALL" and idea["underlying"] == "NIFTY"
    assert idea["pnl"]["total"] is None and "modelled mark" in idea["pnl"]["reason"]   # no fill: never a booked 0
    paper = book.confirm({"source": "PAPER", "legs": [_idea_leg("run-1:p", right="PE", strike=24800, price=80.0)]}, NOW)
    assert paper["status"] == "PAPER" and paper["legs"][0]["ref_kind"] == "PAPER"
    view = book.view(NOW)
    assert {s["source"] for s in view["strategies"]} == {"IDEA", "PAPER"}


@pytest.mark.parametrize("leg, words", [
    (_idea_leg("x", side="BUY", qty=-75), "contradicts"),                 # a negative quantity is a SELL
    (_idea_leg("x", strike=None), "right"),                               # an option needs its strike
    (_idea_leg("x", price=None), "entry price"),
    (_idea_leg("x", expiry=None), "expiry"),
    (_idea_leg("x", side=None), "side"),
    (_idea_leg("x", qty=0), "positive quantity"),
    ({**_idea_leg("x"), "ref": ""}, "references"),
])
def test_a_stated_leg_that_cannot_say_what_it_is_is_refused(book, leg, words):
    with pytest.raises(ValueError, match=words):
        book.confirm({"source": "IDEA", "legs": [leg]}, NOW)


def test_stated_legs_follow_the_personal_rules_over_the_route(book):
    app = FastAPI()
    app.include_router(strategies.strategies_router(book))
    client = TestClient(app)
    url = "/api/trades/personal/strategies"
    two_roots = [_idea_leg("a"), {**_idea_leg("b"), "underlying": "BANKNIFTY"}]
    assert client.post(url, json={"source": "IDEA", "legs": two_roots}).status_code == 422
    assert client.post(url, json={"source": "BROKER", "legs": [_idea_leg("a")]}).status_code == 422
    assert client.post(url, json={"source": "PAPER", "legs": [_idea_leg("a"), _idea_leg("b", strike=25100)]}).status_code == 200
    taken = client.post(url, json={"source": "PAPER", "legs": [_idea_leg("b", strike=25100), _idea_leg("c")]})
    assert taken.status_code == 409 and "PAPER:b" in taken.json()["detail"]   # a leg is in one strategy only
    short_put = client.post(url, json={"source": "IDEA", "legs": [_idea_leg("sp", side="SELL", right="PE", qty=-75)]})
    assert short_put.status_code == 200 and short_put.json()["structure"] == "SHORT_PUT"   # never a long put


# ── (b) the life written from the legs ──
def test_closed_legs_write_closed_once(book):
    made = _bull_call(book)
    assert book.settle(NOW) == []                                                     # both legs still open
    _store(book.repo, _pos("lc", status="CLOSED", closed_at="2026-11-13T05:30:00+00:00", qty=0),
           _pos("sc", side="SELL", strike=25200, status="CLOSED", closed_at="2026-11-13T05:40:00+00:00", qty=0))
    written = book.settle(NOW + timedelta(hours=1))
    assert written == [{"strategy_id": made["strategy_id"], "type": "CLOSED", "at": "2026-11-13T05:40:00+00:00"}]
    assert book.settle(NOW + timedelta(hours=2)) == [] and book.settle(NOW + timedelta(days=30)) == []   # idempotent; closed stays closed
    one = book.one(made["strategy_id"])
    assert one["status"] == "CLOSED" and [e["type"] for e in one["events"]] == ["ENTERED", "CLOSED"]


def test_expiry_writes_expired_then_settled_from_the_session_calendar(book):
    made = _bull_call(book)
    ends = shared.session.option_expiry_at(datetime.fromisoformat(EXPIRY).date(), index=True)   # NIFTY
    assert book.settle(ends - timedelta(minutes=1)) == []                             # before the expiry instant
    [expired] = book.settle(ends + timedelta(minutes=1))
    assert expired["type"] == "EXPIRED" and expired["at"] == strategies._iso(ends)
    assert book.settle(ends + timedelta(minutes=2)) == []                             # once
    later = ends + timedelta(days=1)
    _store(book.repo, _pos("lc", status="CLOSED", closed_at=later.isoformat(), qty=0),
           _pos("sc", side="SELL", strike=25200, status="CLOSED", closed_at=later.isoformat(), qty=0))
    [settled] = book.settle(later + timedelta(hours=1))
    assert settled["type"] == "SETTLED"
    one = book.one(made["strategy_id"])
    assert one["status"] == "SETTLED" and [e["type"] for e in one["events"]] == ["ENTERED", "EXPIRED", "SETTLED"]


def test_an_idea_strategy_can_only_expire(book):
    made = book.confirm({"source": "IDEA", "legs": [_idea_leg("i:1")]}, NOW)
    assert book.settle(NOW) == []
    ends = shared.session.option_expiry_at(datetime.fromisoformat(EXPIRY).date(), index=True)   # NIFTY
    assert [w["type"] for w in book.settle(ends + timedelta(hours=1))] == ["EXPIRED"]
    assert book.one(made["strategy_id"])["status"] == "EXPIRED"


# ── (c) dissolve ──
def test_dissolve_keeps_an_event_and_frees_the_legs(book):
    made = _bull_call(book)
    app = FastAPI()
    app.include_router(strategies.strategies_router(book))
    client = TestClient(app)
    url = f"/api/trades/personal/strategies/{made['strategy_id']}/dissolve"
    out = client.post(url, json={"reason": "not one trade"})
    assert out.status_code == 200 and out.json()["status"] == "DISSOLVED" and out.json()["legs"] == []
    [event] = [e for e in out.json()["events"] if e["type"] == "DISSOLVED"]
    assert event["detail"]["reason"] == "not one trade"
    assert [leg["leg_key"] for leg in event["detail"]["legs"]] == ["PERSONAL_LEG:lc", "PERSONAL_LEG:sc"]
    assert out.json()["pnl"]["total"] is None                                         # no figure of its own any more
    view = book.view(NOW)
    assert view["strategies"] == [] and len(view["single_legs"]) == 2 and len(view["suggestions"]) == 1
    again = client.post(url, json={})
    assert again.status_code == 200 and sum(e["type"] == "DISSOLVED" for e in again.json()["events"]) == 1
    assert client.post("/api/trades/personal/strategies/strat:none/dissolve").status_code == 404
    back = book.confirm({"legs": [{"position_id": "lc"}, {"position_id": "sc"}]}, NOW + timedelta(minutes=5))
    assert back["strategy_id"] == made["strategy_id"] and back["status"] == "ENTERED" and len(back["legs"]) == 2


def test_migration_15_keeps_the_events_and_allows_dissolved(tmp_path):
    repo = TradeRepository(tmp_path / "m.sqlite3")
    repo.initialize()
    with repo.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == MIGRATIONS[-1].version >= 15
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(strategy_legs)")}
        assert {"quantity", "entry_price", "underlying"} <= cols
        conn.execute("INSERT INTO strategy_events VALUES ('e','s','DISSOLVED','x','{}')")
        with pytest.raises(Exception):
            conn.execute("INSERT INTO strategy_events VALUES ('f','s','CANCELLED','x','{}')")


# ── (d) the joined read ──
CHARGES = {"orders": [{"tradingsymbol": "X", "status": "OK"}], "kite_state": "OK", "source": "KITE_CHARGES_CALCULATION",
           "summary": {"kite_total": 55.2, "model_total": 54.9, "diff": -0.3}, "basis": "entry side"}


def _margin_transport(seen):
    """SIMULATED market-data: the basket margin and (T-3551) the strategy charges read."""
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/kite/charges/legs":
            return httpx.Response(200, json=CHARGES)
        return httpx.Response(200, json={"initial": 52000.0, "final": 31000.0, "benefit": 21000.0, "legs": [],
                                         "fetched_at": NOW.isoformat(), "source": "KITE", "basis": "calculation"})
    return httpx.MockTransport(handler)


def _paths(seen):
    return sorted(r.url.path for r in seen)


def test_the_workbench_joins_payoff_greeks_stress_and_margin(book):
    made = _bull_call(book)
    _store(book.repo, _pos("naked", side="SELL", right="CE", strike=26000, avg=20.0, ltp=18.0,
                           opened="2026-11-13T02:00:00+00:00"))
    seen: list[httpx.Request] = []
    bench = wb.Workbench(book, wb.KiteReads(transport=_margin_transport(seen)))
    app = FastAPI()
    app.include_router(wb.workbench_router(bench))
    body = TestClient(app).get(wb.ROUTE).json()
    assert body["information_only"] is True and "no orders" in body["label"]
    [spread] = body["strategies"]
    assert spread["strategy_id"] == made["strategy_id"]
    pay = spread["math"]["payoff"]
    assert pay["state"] == "ok" and pay["net"] == "DEBIT" and pay["net_premium"] == 4500.0   # (100 - 40) x 75
    assert pay["max_profit"] == 10500.0 and pay["max_loss"] == 4500.0 and pay["breakevens"] == [25060.0]
    assert spread["math"]["curve"] and any(p["spot"] == 25060.0 and p["pnl"] == 0.0 for p in spread["math"]["curve"])
    mark = spread["math"]["mark"]
    assert mark["quality"] == "LIVE" and mark["totals"]["pnl"] == (10.0 - 5.0) * 75             # quotes vs entries
    assert mark["totals"]["delta"] is not None and mark["greeks_label"] == "MODELLED"
    assert spread["math"]["stress"]["state"] == "ok" and spread["math"]["stress"]["grid"]
    margin = spread["math"]["margin"]
    assert margin["state"] == "ok" and margin["final"] == 31000.0 and "not the maximum loss" in margin["note"]
    assert margin["final"] != pay["max_loss"]
    charges = spread["math"]["charges"]                                             # T-3551: Kite's contract note
    assert charges["state"] == "ok" and charges["total"] == 55.2 and charges["source"] == "KITE"
    margin_asks = [r for r in seen if r.url.path == "/api/kite/basket-margin"]
    # DB audit 17 Nov 2026: the calculations run concurrently, so they are compared in any order
    assert sorted(len(r.url.params.get_list("leg")) for r in margin_asks) == [1, 2]   # one calculation each
    [naked] = body["single_legs"]
    assert naked["math"]["payoff"]["max_loss"] == sm.UNLIMITED                      # said in words, never a number
    # T-3551: a single leg gets Kite's margin too (old code: "read for a strategy of 2 to 4 legs")
    assert naked["math"]["margin"]["state"] == "ok" and "not the maximum loss" in naked["math"]["margin"]["note"]
    assert _paths(seen) == ["/api/kite/basket-margin"] * 2 + ["/api/kite/charges/legs"] * 2
    TestClient(app).get(wb.ROUTE)
    assert len(seen) == 4                                                           # kept answers are reused


def test_unknown_stays_unknown_with_its_reason(book):
    book.confirm({"source": "IDEA", "legs": [_idea_leg("i:l"), _idea_leg("i:s", side="SELL", strike=25200, price=40.0)]},
                 NOW)
    failing = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "kite_session_expired"}))
    body = wb.Workbench(book, wb.KiteReads(transport=failing)).read(NOW)
    [idea] = body["strategies"]
    assert idea["math"]["payoff"]["max_loss"] == 4500.0                             # the exact part still stands
    mark = idea["math"]["mark"]
    assert mark["quality"] == "MISSING" and mark["totals"] == {} and mark["incomplete"]["underlying"]
    assert idea["math"]["stress"]["state"] == "unavailable" and idea["math"]["stress"]["reason"]
    assert idea["math"]["margin"] == {"state": "not_read", "reason": "market-data answered 503 (kite_session_expired)",
                                      "note": sm.MARGIN_NOTE}
    assert idea["math"]["charges"] == {"state": "not_read",                         # never a 0
                                       "reason": "market-data answered 503 (kite_session_expired)"}
    _bull_call(book)
    _store(book.repo, _pos("sc", side="SELL", strike=25200, status="CLOSED", qty=0))
    closed = [s for s in wb.Workbench(book, wb.KiteReads(transport=failing)).read(NOW)["strategies"]
              if s["source"] == "PERSONAL"][0]
    assert closed["math"]["state"] == "unavailable" and "closed" in closed["math"]["reason"]
    assert closed["math"]["payoff"]["state"] == "unavailable"


def test_suggestions_carry_their_legs_and_payoff_but_no_margin_read(book):
    _store(book.repo, _pos("lc", avg=100.0), _pos("sc", side="SELL", strike=25200, avg=40.0,
                                                  opened="2026-11-13T04:05:00+00:00"))
    seen: list[httpx.Request] = []
    body = wb.Workbench(book, wb.KiteReads(transport=_margin_transport(seen))).read(NOW)
    [suggestion] = body["suggestions"]
    assert suggestion["structure"] == "LONG_CALL + SHORT_CALL" and len(suggestion["legs"]) == 2
    assert suggestion["math"]["payoff"]["max_profit"] == 10500.0
    assert suggestion["math"]["margin"]["reason"] == wb.SUGGESTION_MARGIN
    assert suggestion["math"]["charges"]["reason"] == wb.SUGGESTION_MARGIN
    # T-3551: only the two open single legs are asked (one leg each); the unconfirmed grouping itself never is
    assert [len(r.url.params.get_list("leg")) for r in seen] == [1, 1, 1, 1]
