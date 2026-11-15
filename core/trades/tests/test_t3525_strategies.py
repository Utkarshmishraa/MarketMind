"""T-3525 (owner 14 Nov 2026, multi-leg strategy platform, Phase 0): one strategy parent with child legs, one combined
P&L, no double count. Fails on the old code: there was no strategy store, contract or route (each leg stood alone; only
a protective hedge was grouped, and only on screen).
Every value is SIMULATED (shaped like the tracker's stored legs); fixed clock, no Kite, no network, no orders."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import strategy_legs as sl
from trades import hedges, strategies
from trades.migrations import MIGRATIONS
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)   # 10:30 IST, a fixed clock


def _leg(pid, *, kind="OPTION", side="BUY", qty=75, strike=25000, right="CE", opened="2026-11-13T04:00:00+00:00",
         realised=0.0, unrealised=None, status="OPEN", root="NIFTY", account="primary", **over):
    sign = 1 if side == "BUY" else -1
    pos = {"id": pid, "position_key": f"NFO|{pid}|NRML", "status": status, "kind": kind, "underlying": root,
           "tradingsymbol": f"{root}26JAN{strike}{right}" if kind == "OPTION" else f"{root}26JANFUT",
           "exchange": "NFO", "side": side, "quantity": sign * qty, "lot_size": 75, "expiry": "2026-01-27",
           "strike": strike if kind == "OPTION" else None, "option_type": right if kind == "OPTION" else None,
           "opened_at": opened, "first_seen": opened, "realised": realised, "unrealised": unrealised,
           "avg_price": 100.0, "ltp": 100.0, "account_id": account}
    return {**pos, **over}


def _store(repo, *legs):
    with repo.connect() as conn:
        for pos in legs:
            conn.execute("INSERT OR REPLACE INTO personal_positions (id, position_key, status, opened_at, first_seen, "
                         "closed_at, updated_at, payload, account_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (pos["id"], pos["position_key"], pos["status"], pos["opened_at"], pos["first_seen"],
                          pos.get("closed_at"), NOW.isoformat(), json.dumps(pos), pos["account_id"]))


@pytest.fixture()
def book(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    return strategies.StrategyBook(repo)


def _spread(book):
    _store(book.repo, _leg("lc", side="BUY", strike=25000, unrealised=1500.0),
           _leg("sc", side="SELL", strike=25200, unrealised=-600.0, opened="2026-11-13T04:05:00+00:00"))


def test_a_long_ce_and_a_short_ce_are_one_strategy_with_one_combined_pnl(book):
    _spread(book)
    before = book.view(NOW)
    [suggested] = [s for s in before["suggestions"] if s["origin"] == sl.SUGGESTED and s["underlying"] == "NIFTY"]
    assert suggested["leg_keys"] == ["PERSONAL_LEG:lc", "PERSONAL_LEG:sc"]   # suggested only: nothing stored yet
    assert before["strategies"] == [] and len(before["single_legs"]) == 2
    out = book.confirm({"legs": [{"position_id": "lc", "role": "LONG_WING"}, {"position_id": "sc", "role": "SHORT_WING"}],
                        "suggestion_id": suggested["suggestion_id"], "thesis": "bull call spread"}, NOW)
    assert out["structure"] == "LONG_CALL + SHORT_CALL" and out["origin"] == sl.CONFIRMED
    assert [leg["transaction_side"] for leg in out["legs"]] == ["BUY", "SELL"]
    assert [leg["quantity_ratio"] for leg in out["legs"]] == [1, 1]
    assert out["pnl"]["total"] == 900.0 and out["pnl"]["unrealised"] == 900.0 and out["pnl"]["legs_counted"] == 2
    assert [e["type"] for e in out["events"]] == ["ENTERED"]
    after = book.view(NOW)
    assert [s["strategy_id"] for s in after["strategies"]] == [out["strategy_id"]]
    assert after["single_legs"] == [] and after["suggestions"] == []   # the grouped legs are no longer single or suggested


def test_a_short_put_is_never_read_as_a_long_put():
    short_put = _leg("sp", side="SELL", right="PE", strike=24500, unrealised=300.0)
    leg = strategies.leg_of(short_put)
    assert leg["transaction_side"] == "SELL" and leg["option_right"] == "PE" and sl.exposure(leg) == "SHORT_PUT"
    assert leg["quantity"] == 75 and sl.leg_direction(leg) == "BULLISH"
    one = sl.one_leg({**short_put, "side": None}, source="PERSONAL", ref_kind="PERSONAL_LEG", leg_ref="sp")
    assert one["structure"] == "SHORT_PUT" and one["direction"] == "BULLISH"   # the quantity's sign alone says SELL
    with pytest.raises(ValueError, match="contradicts"):
        strategies.leg_of({**short_put, "side": "BUY"})                       # a BUY with a negative quantity: refused
    with pytest.raises(ValueError, match="right"):
        strategies.leg_of({**short_put, "option_type": None, "tradingsymbol": "NIFTY26JAN24500"})
    fut = _leg("f", kind="FUTURE", qty=75, unrealised=0.0, pnl=0.0)
    assert hedges.find([fut, short_put]) == []                                 # a short put protects nothing


def test_a_leg_in_two_strategies_is_refused(book, tmp_path):
    _spread(book)
    _store(book.repo, _leg("third", side="BUY", strike=25400, unrealised=100.0))
    book.confirm({"legs": [{"position_id": "lc"}, {"position_id": "sc"}]}, NOW)
    with pytest.raises(strategies.Conflict, match="PERSONAL_LEG:sc"):
        book.confirm({"legs": [{"position_id": "sc"}, {"position_id": "third"}]}, NOW)
    with pytest.raises(ValueError, match="twice"):
        sl.strategy(strategy_id="x", source="PERSONAL", legs=[strategies.leg_of(_leg("a", unrealised=1.0))] * 2)
    with book.repo.connect() as conn:   # the table refuses it too (leg_key is the primary key)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO strategy_legs (leg_key, strategy_id, ref_kind, leg_ref, transaction_side, "
                         "position_effect, instrument_type, option_right, role, strike, seq, added_at) VALUES "
                         "('PERSONAL_LEG:sc','other','PERSONAL_LEG','sc','SELL','OPEN','OPTION','CE','SINGLE',25200,0,'x')")
    again = book.confirm({"legs": [{"position_id": "sc"}, {"position_id": "lc"}]}, NOW)   # the same pair: nothing new
    with book.repo.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM strategy_instances").fetchone()[0] == 1
    assert again["pnl"]["total"] == 900.0


def test_the_routes_read_and_the_owner_confirms(book):
    _spread(book)
    app = FastAPI()
    app.include_router(strategies.strategies_router(book))
    client = TestClient(app)
    body = client.get("/api/trades/personal/strategies").json()
    assert len(body["suggestions"]) == 1 and body["strategies"] == []
    made = client.post("/api/trades/personal/strategies", json={"legs": [{"position_id": "lc"}, {"position_id": "sc"}]})
    assert made.status_code == 200 and made.json()["pnl"]["total"] == 900.0
    assert client.get(f"/api/trades/personal/strategies/{made.json()['strategy_id']}").json()["legs_state"] == "OPEN"
    assert client.get("/api/trades/personal/strategies/strat:none").status_code == 404
    assert client.post("/api/trades/personal/strategies", json={"legs": [{"position_id": "sc"}]}).status_code == 409
    assert client.post("/api/trades/personal/strategies", json={"legs": [{"position_id": "nope"}]}).status_code == 404
    assert client.post("/api/trades/personal/strategies", json={"legs": []}).status_code == 422


def test_the_protective_hedge_is_a_suggested_strategy_with_the_same_figures(book):
    fut = _leg("nf", kind="FUTURE", qty=75, unrealised=17875.0, avg_price=25900.0, ltp=26138.33)
    put = _leg("npe", right="PE", strike=25000, unrealised=-6503.0, avg_price=470.26, ltp=383.55)
    [group] = hedges.annotate([{**fut, "pnl": 17875.0}, {**put, "pnl": -6503.0}])
    s = group["strategy"]
    assert s["family"] == sl.PROTECTIVE_HEDGE and s["origin"] == sl.SUGGESTED and s["direction"] == "BULLISH"
    assert [(leg["role"], sl.exposure(leg)) for leg in s["legs"]] == [("BASE", "LONG_FUTURE"), ("PROTECTION", "LONG_PUT")]
    assert group["pnl"] == 11372.0                                                    # the pair's figure is unchanged
    _store(book.repo, fut, put)
    [hedge] = [x for x in book.view(NOW)["suggestions"] if x.get("family") == sl.PROTECTIVE_HEDGE]
    assert hedge["roles"] == {"PERSONAL_LEG:nf": "BASE", "PERSONAL_LEG:npe": "PROTECTION"}
    assert sum(1 for x in book.view(NOW)["suggestions"] if set(x["leg_keys"]) == {"PERSONAL_LEG:nf", "PERSONAL_LEG:npe"}) == 1


def test_the_migration_is_idempotent_and_single_legs_are_never_stored(tmp_path):
    path = tmp_path / "t.sqlite3"
    repo = TradeRepository(path)
    repo.initialize()
    book = strategies.StrategyBook(repo)
    _spread(book)
    book.view(NOW)
    book.view(NOW)
    repo.initialize()                       # the chain again: nothing to apply
    with repo.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == MIGRATIONS[-1].version >= 15   # T-3527: + 15; T-3460: + 16
        assert conn.execute("SELECT COUNT(*) FROM strategy_instances").fetchone()[0] == 0   # derived on read only
        assert conn.execute("SELECT COUNT(*) FROM personal_positions").fetchone()[0] == 2
    assert len(strategies.StrategyBook(repo).view(NOW)["single_legs"]) == 2


def test_no_pnl_double_count_between_the_parent_and_its_legs(book):
    _spread(book)
    _store(book.repo, _leg("other", root="BANKNIFTY", strike=60000, unrealised=250.0, realised=100.0))
    book.confirm({"legs": [{"position_id": "lc"}, {"position_id": "sc"}]}, NOW)
    view = book.view(NOW)
    parents = [s["pnl"]["total"] for s in view["strategies"]] + [s["pnl"]["total"] for s in view["single_legs"]]
    assert sum(parents) == 1500.0 - 600.0 + 350.0                          # every leg once, across parents
    keys = [leg["leg_key"] for s in view["strategies"] + view["single_legs"] for leg in s["legs"]]
    assert len(keys) == len(set(keys)) == 3
    with pytest.raises(ValueError, match="twice"):
        sl.combine([{"leg_key": "PERSONAL_LEG:lc", "realised": 0.0, "unrealised": 1.0}] * 2)


def test_an_unknown_leg_pnl_makes_the_strategy_pnl_unknown(book):
    _store(book.repo, _leg("lc", unrealised=1500.0), _leg("sc", side="SELL", strike=25200, unrealised=None))
    out = book.confirm({"legs": [{"position_id": "lc"}, {"position_id": "sc"}]}, NOW)
    assert out["pnl"]["total"] is None and out["pnl"]["unrealised"] is None and out["pnl"]["realised"] == 0.0
    assert out["pnl"]["unknown_legs"] == ["PERSONAL_LEG:sc"] and "PERSONAL_LEG:sc" in out["pnl"]["reason"]
    carried = _leg("c", unrealised=10.0, realised=5.0, carry_in={"realised_before": None})
    assert strategies.figures_of(carried, "k")["realised"] is None              # an earlier session's booking unknown
    assert strategies.figures_of(None, "k")["unrealised"] is None               # a leg the tracker no longer has
    assert out["later"] == {name: None for name in sl.LATER_PHASES}             # marks, Greeks, margin: not yet


def test_suggestions_keep_accounts_and_time_apart():
    legs = [{"leg_key": "a", "underlying": "NIFTY", "account_id": "primary", "opened_at": "2026-11-13T04:00:00+00:00"},
            {"leg_key": "b", "underlying": "NIFTY", "account_id": "second", "opened_at": "2026-11-13T04:01:00+00:00"},
            {"leg_key": "c", "underlying": "NIFTY", "account_id": "primary", "opened_at": "2026-11-13T05:00:00+00:00"},
            {"leg_key": "d", "underlying": "NIFTY", "account_id": "primary", "opened_at": "2026-11-13T05:10:00+00:00"},
            {"leg_key": "e", "underlying": None, "account_id": "primary", "opened_at": "2026-11-13T05:11:00+00:00"}]
    [one] = sl.suggest(legs, strategies.SUGGEST_WINDOW_MINUTES)
    assert one["leg_keys"] == ["c", "d"] and one["account_id"] == "primary"
    assert sl.suggest(legs, strategies.SUGGEST_WINDOW_MINUTES, taken={"d"}) == []
