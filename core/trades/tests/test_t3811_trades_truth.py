"""T-3811 (owner live pass 17 Nov 2026: "verify content on ui ... data seems incorrect"): three served figures of the Trades
page that were wrong. Fails on the old code:

* the open row's Target was the trailing stop when the stop had moved up to a target's price ("Stop 125.25 Target
  125.25"): the next target is beyond the price now AND beyond the stop;
* "Kite M2M · Mon 16 Nov ₹0 from Kite" at 08:25 the next morning: Kite's day figures restart each morning, so a read
  made on a later calendar day than the session is not that session's move (unknown from Kite; ours the labelled
  fallback);
* the portfolio risk read covered every account's legs whatever account the page showed: ``?account=`` now scopes it
  and the answer names the accounts; each margin block names its account.

Fixed rows shaped like the tracker's; a fixed clock; no Kite, no network, no orders."""
from __future__ import annotations

from datetime import datetime, timezone

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import kite_session
from trades import portfolio_risk as pr
from trades import view_parts
from trades.kite_calcs import BasketMargins

NOW = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)
ROLES = (kite_session.KiteAccount("primary", "Account A", "tracked"),
         kite_session.KiteAccount("second", "Account B (main)", "book"))


def test_the_next_target_is_beyond_the_stop_in_force():
    item = {"side": "BUY", "levels": {"targets": [116.55, 125.25, 139.7, 157.1]}}
    assert view_parts._next_target(item, 122.45) == 125.25                  # the old answer: the stop's price
    assert view_parts._next_target(item, 122.45, 125.25) == 139.7            # T-3811: beyond the stop too
    assert view_parts._next_target(item, 110.0, 99.15) == 116.55             # an ordinary stop: unchanged
    short = {"side": "SELL", "levels": {"targets": [90.0, 80.0, 70.0]}}
    assert view_parts._next_target(short, 95.0, 90.0) == 80.0               # a short: below the price and the stop


def _body() -> dict:
    return {"day": {"date": "2026-11-16", "view": {"session": "2026-11-16", "words": "Mon 16 Nov", "is_today": False},
                    "day_net": {"value": -149279.61, "charges": 3929.35, "m2m": {"gross": -73395.25}}},
            "items": []}


def _read(as_of: str) -> dict:
    return {"body": {"net": [{"tradingsymbol": "SIMA", "m2m": 0.0, "account_id": "second"}], "as_of": as_of,
                     "book_current": True, "book_session": "2026-11-16", "accounts_read": ["primary", "second"]},
            "at": as_of, "error": None}


def test_a_kite_read_of_the_next_morning_is_not_the_sessions_m2m(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    morning = view_parts.totals(_body(), [], "second", _read("2026-11-17T02:33:00+00:00"))["today"]   # Tue 08:03 IST
    assert morning["m2m"] == -73395.25 and morning["m2m_source"] == "fills"   # was 0.0 "from Kite"
    assert "restart each morning" in morning["m2m_kite_reason"]
    evening = view_parts.totals(_body(), [], "second", _read("2026-11-16T14:00:00+00:00"))["today"]   # Mon 19:30 IST
    assert evening["m2m"] == 0.0 and evening["m2m_source"] == "kite"          # the same day's read still counts


def _leg(pid: str, account: str) -> dict:
    return {"id": pid, "position_key": f"NFO|{pid}|NRML", "status": "OPEN", "kind": "OPTION", "underlying": "NIFTY",
            "tradingsymbol": f"NIFTY{pid}", "exchange": "NFO", "side": "BUY", "quantity": 75, "lot_size": 75,
            "expiry": "2026-11-24", "strike": 25000.0, "option_type": "CE", "avg_price": 100.0, "ltp": 100.0,
            "price_at": NOW.isoformat(), "product": "NRML", "account_id": account, "opened_at": NOW.isoformat(),
            "underlying_quote": {"ltp": 25000.0, "as_of": NOW.isoformat()}}


class _Tracker:
    cfg = None

    def __init__(self, positions):
        self.positions = positions

    def _stored_open(self):
        return {p["position_key"]: p for p in self.positions}


class _Book:
    def view(self, now=None):
        return {"strategies": []}


class _Clock:
    def now(self):
        return NOW


def test_portfolio_risk_reads_only_the_chosen_account(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "SESSION_INVALID"}))
    engine = pr.PortfolioRisk(_Tracker([_leg("A1", "primary"), _leg("B1", "second"), _leg("B2", "second")]), _Book(),
                              clock=_Clock(), transport=transport,
                              margins=BasketMargins(transport=transport, spawn=lambda fn: fn()))
    app = FastAPI()
    app.include_router(pr.portfolio_risk_router(engine))
    client = TestClient(app)
    legs = lambda body: sorted(n for u in body["greeks"]["by_underlying"] for n in u["legs"])   # noqa: E731
    every = client.get(pr.ROUTE).json()
    assert len(legs(every)) == 3 and "accounts" not in every                 # no choice: the old answer
    b = client.get(pr.ROUTE, params={"account": "b"}).json()
    assert len(legs(b)) == 2 and [a["label"] for a in b["accounts"]] == ["Account B (main)"]
    assert list(b["margin"]) == ["second"] and b["margin"]["second"]["account"]["label"] == "Account B (main)"
    both = client.get(pr.ROUTE, params={"account": "both"}).json()
    assert len(legs(both)) == 3 and [a["letter"] for a in both["accounts"]] == ["a", "b"]
    assert client.get(pr.ROUTE, params={"account": "zz!"}).status_code == 422


def test_the_workbench_keeps_only_the_chosen_accounts(monkeypatch):
    """T-3811 (live 17 Nov: Strategies showed 6 legs while Open of account B showed 2): ?account= scopes the workbench."""
    from trades import strategy_workbench as wb
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)

    class _Bench:
        def read(self):
            return {"as_of": "x", "strategies": [], "suggestions": [{"suggestion_id": "s", "account_id": None}],
                    "single_legs": [{"strategy_id": "a1", "account_id": None}, {"strategy_id": "b1", "account_id": "second"}]}

    app = FastAPI()
    app.include_router(wb.workbench_router(_Bench()))
    client = TestClient(app)
    every = client.get(wb.ROUTE).json()
    assert [s["strategy_id"] for s in every["single_legs"]] == ["a1", "b1"] and "accounts" not in every
    b = client.get(wb.ROUTE, params={"account": "b"}).json()
    assert [s["strategy_id"] for s in b["single_legs"]] == ["b1"] and b["suggestions"] == []
    assert [a["label"] for a in b["accounts"]] == ["Account B (main)"]
    assert [c["letter"] for c in b["account_choices"]] == ["a", "b"]           # the page draws its selector from these
    a = client.get(wb.ROUTE, params={"account": "a"}).json()
    assert [s["strategy_id"] for s in a["single_legs"]] == ["a1"] and len(a["suggestions"]) == 1


def _no_quote(pid: str, expiry: str, **over) -> dict:
    leg = {**_leg(pid, "primary"), "expiry": expiry, **over}
    leg.pop("underlying_quote", None)
    return leg


def _future(expiry: str, ltp: float) -> dict:
    return {**_no_quote("FUT", expiry), "kind": "FUTURE", "strike": None, "option_type": None, "ltp": ltp}


def test_a_future_prices_only_the_options_of_its_own_expiry():
    """T-3811 (live 17 Nov, Both accounts: the Jan NIFTY future 25,605.70 priced the 17 Nov weekly call, which then read
    'under the no-arbitrage floor 405.68'). Old code: any held future was the underlying price of every option."""
    jan = _future("2027-01-25", 25605.7)
    weekly = _no_quote("CE", "2026-11-17")
    quote, kind, words = pr.spot_of([weekly, jan])
    assert quote is None and kind == "SPOT" and "another expiry" in words      # was 25605.7, FUTURE
    same = pr.spot_of([_no_quote("PE", "2027-01-25"), jan])
    assert same[0].price == 25605.7 and same[1] == "FUTURE"                     # the Jan put: its own future
    close = (pr.sm.Quote(25291.1, NOW), "its last close (as of close Mon 16 Nov 15:30)")
    fell = pr.spot_of([weekly, jan], close)
    assert fell[0].price == 25291.1 and fell[1] == "SPOT" and "last close" in fell[2]
    assert pr.spot_of([_no_quote("CE", "2026-11-17")])[2] == pr.NO_SPOT


def test_the_read_uses_the_last_close_when_no_leg_holds_a_usable_price(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    transport = httpx.MockTransport(lambda request: httpx.Response(503, json={"detail": "SESSION_INVALID"}))
    asked = []

    def last_close(root, now, schedule):
        asked.append(root)
        return {"price": 25000.0, "at": NOW, "label": "as of close Fri 13 Nov 15:30"}

    engine = pr.PortfolioRisk(_Tracker([_no_quote("CE", "2026-11-24"), _future("2027-01-25", 25300.0)]), _Book(),
                              clock=_Clock(), transport=transport, last_close=last_close,
                              margins=BasketMargins(transport=transport, spawn=lambda fn: fn()))
    monkeypatch.setattr(pr, "shared_session_load", lambda: None)
    nifty = engine.read(NOW)["greeks"]["by_underlying"][0]
    assert asked == ["NIFTY"]
    assert nifty["spot"] == 25000.0 and nifty["spot_kind"] == "SPOT" and "last close" in nifty["spot_source"]
