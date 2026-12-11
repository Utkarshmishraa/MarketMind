"""T-3528 (owner 14 Nov 2026, multi-leg strategy platform Phase 3; supersedes T-3517): the portfolio risk read.
Fails on the old code: there was no portfolio risk module or route (each leg's risk stood alone, and a stress of the
whole book did not exist). Every value is SIMULATED (shaped like the tracker's stored legs); a fixed clock (Saturday
14 Nov 2026 10:30 IST, off-market: the last good prices, labelled), no Kite, no network, no orders."""
from __future__ import annotations

import ast
import math
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import is_index
from trades import portfolio_risk as pr
from trades.kite_calcs import BasketMargins

NOW = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)
EXPIRY = "2026-11-24"
CFG = sm.load_config()
R, Q = CFG["risk_free_rate"], CFG["model"]["dividend_yield"]
SPOTS = {"NIFTY": 25000.0, "BANKNIFTY": 55000.0, "RELIANCE": 1400.0}
NO_GAP_CONFIG = (lambda u: (1.0, None, None, False))


def leg(pid, root, *, kind="OPTION", right="CE", strike=None, qty=75, side="BUY", avg=100.0, ltp=100.0,
        spot=None, account="primary", **over):
    sign = 1 if side == "BUY" else -1
    pos = {"id": pid, "position_key": f"NFO|{pid}|NRML", "status": "OPEN", "kind": kind, "underlying": root,
           "tradingsymbol": f"{root}{pid}", "exchange": "NFO", "side": side, "quantity": sign * qty, "lot_size": qty,
           "expiry": EXPIRY if kind != "EQUITY" else None, "strike": strike if kind == "OPTION" else None,
           "option_type": right if kind == "OPTION" else None, "avg_price": avg, "ltp": ltp,
           "price_at": NOW.isoformat(), "product": "NRML", "account_id": account, "opened_at": NOW.isoformat()}
    if kind == "OPTION":
        pos["underlying_quote"] = {"ltp": SPOTS[root] if spot is None else spot, "as_of": NOW.isoformat()}
    return {**pos, **over}


def run(positions, *, closes=None, groups=(), margins=None):
    return pr.assess(positions, list(groups), NOW, closes=closes or {}, sectors={}, margins=margins or {},
                     sessions=60, cfg=CFG, gap_beta=NO_GAP_CONFIG)


# ── an independent model of each leg (the shared BSM formula, nothing from the module under test) ──
def years(pos):
    return sm.years_left(NOW, date.fromisoformat(EXPIRY), index=is_index(pos["underlying"]))


def iv_of(pos):
    spot = pos["underlying_quote"]["ltp"]
    return sm.solve_iv(pos["ltp"], spot, pos["strike"], years(pos), R, Q, pos["option_type"])["iv"]


def value(pos, move_pct, shift=0.0):
    sign, qty = (1 if pos["side"] == "BUY" else -1), abs(pos["quantity"])
    if pos["kind"] != "OPTION":
        return sign * qty * pos["ltp"] * (1 + move_pct / 100.0)
    spot = pos["underlying_quote"]["ltp"] * (1 + move_pct / 100.0)
    vol = iv_of(pos) + shift / 100.0
    return sign * qty * sm.bsm_price(spot, pos["strike"], years(pos), vol, R, Q, pos["option_type"])


def change(positions, move_pct, shift=0.0):
    return sum(value(p, move_pct, shift) - value(p, 0.0) for p in positions)


def delta(positions):
    total = 0.0
    for p in positions:
        sign, qty = (1 if p["side"] == "BUY" else -1), abs(p["quantity"])
        g = sm.bsm_greeks(p["underlying_quote"]["ltp"], p["strike"], years(p), iv_of(p), R, Q, p["option_type"])
        total += sign * qty * g["delta"]
    return total


def closes_with_betas(betas: dict[str, float], n=70):
    """Recorded daily closes whose log returns are exactly beta x NIFTY's (so the 60-session beta is that number)."""
    start = date(2026, 7, 1)
    days = [start + timedelta(days=i) for i in range(n)]
    ref = [0.01 * math.sin(1.7 * i) + 0.002 * math.cos(0.3 * i) for i in range(n - 1)]
    out = {}
    for root, b in {"NIFTY": 1.0, **betas}.items():
        level, series = 100.0, [(days[0], 100.0)]
        for d, r in zip(days[1:], ref):
            level *= math.exp(b * r)
            series.append((d, level))
        out[root] = series
    return out


BOOK = [leg("n1", "NIFTY", strike=25000, ltp=210.0), leg("n2", "NIFTY", strike=25200, side="SELL", ltp=130.0),
        leg("n3", "NIFTY", right="PE", strike=24800, qty=150, ltp=95.0),
        leg("b1", "BANKNIFTY", right="PE", strike=55000, qty=35, ltp=420.0),
        leg("r1", "RELIANCE", strike=1400, qty=500, ltp=31.0)]


def test_overlapping_index_and_stock_options_give_net_greeks_and_one_correlated_stress():
    closes = closes_with_betas({"BANKNIFTY": 2.0, "RELIANCE": 0.5})
    out = run(BOOK, closes=closes, groups=[{"id": "strat:spread", "label": "spread", "origin": "CONFIRMED",
                                             "leg_ids": ["n1", "n2"]}])
    by = {r["underlying"]: r for r in out["greeks"]["by_underlying"]}
    for root, ids in (("NIFTY", ("n1", "n2", "n3")), ("BANKNIFTY", ("b1",)), ("RELIANCE", ("r1",))):
        mine = [p for p in BOOK if p["id"] in ids]
        assert by[root]["delta"] == pytest.approx(delta(mine), abs=1e-3)
        assert by[root]["delta_rupees_1pct"] == pytest.approx(delta(mine) * SPOTS[root] / 100, rel=1e-6)
    assert out["greeks"]["complete"] and out["greeks"]["total"]["delta_rupees_1pct"] == pytest.approx(
        sum(delta([p for p in BOOK if p["underlying"] == u]) * s / 100 for u, s in SPOTS.items()), rel=1e-6)
    # the confirmed spread nets its two legs; the others are their own one-leg strategies
    spread = next(s for s in out["strategies"] if s["id"] == "strat:spread")
    assert spread["delta"] == pytest.approx(delta(BOOK[:2]), abs=0.01)
    assert {s["id"] for s in out["strategies"]} == {"strat:spread", "one:n3", "one:b1", "one:r1"}
    # the correlated -3 %: NIFTY -3 %, BANKNIFTY by its beta 2 (-6 %), RELIANCE by 0.5 (-1.5 %), all legs repriced
    assert out["betas"]["BANKNIFTY"]["beta"] == pytest.approx(2.0) and out["betas"]["RELIANCE"]["beta"] == pytest.approx(0.5)
    scen = next(s for s in out["stress"]["scenarios"] if s["kind"] == "correlated" and s["move_pct"] == -3.0
                and s["iv_shift_points"] == 0.0)
    expected = (change(BOOK[:3], -3.0) + change([BOOK[3]], -6.0) + change([BOOK[4]], -1.5))
    assert scen["change"] == pytest.approx(expected, abs=0.05)
    together = next(s for s in out["stress"]["scenarios"] if s["kind"] == "together" and s["move_pct"] == -3.0
                    and s["iv_shift_points"] == 5.0)
    assert together["change"] == pytest.approx(change(BOOK, -3.0, 5.0), abs=0.05)
    # never a sum of independent one-lot outcomes: each leg's own worst loss added is far larger than the book's
    moves = [0.0] + CFG["stress"]["underlying_moves_pct"]
    one_by_one = sum(min(change([p], m) for m in moves) for p in BOOK)
    assert out["stress"]["worst"]["change"] > one_by_one + 1000
    assert out["information_only"] is True and "drawdown" in out["measures"]["drawdowns"]


def test_a_protective_put_lowers_the_stressed_loss_by_the_puts_gain():
    fut = leg("f1", "NIFTY", kind="FUTURE", qty=75, avg=25000.0, ltp=25000.0)
    put = leg("p1", "NIFTY", right="PE", strike=25000, qty=75, ltp=150.0)
    out = run([fut, put], closes=closes_with_betas({}))
    [hedge] = out["hedges"]
    row = next(r for r in hedge["rows"] if r["move_pct"] == -3.0)
    assert row["without"] == pytest.approx(-75 * 25000 * 0.03, abs=0.01)   # the future alone: -56,250
    assert row["saves"] == pytest.approx(change([put], -3.0), abs=0.05)       # the put's own gain at -3 %
    assert row["with"] == pytest.approx(row["without"] + change([put], -3.0), abs=0.05)
    assert hedge["saves"] > 0 and hedge["worst_with"] > hedge["worst_without"]
    assert hedge["premium_paid"] == 75 * 100.0 and hedge["decay_session"] < 0
    assert not [line for line in out["lines"] if line["rank"] == "act"]


def test_a_leg_without_iv_makes_the_totals_incomplete_with_the_leg_named_never_zero():
    blind = leg("x1", "BANKNIFTY", right="CE", strike=56000, qty=35, ltp=None, tradingsymbol="BANKNIFTY56000CE")
    out = run(BOOK + [blind], closes=closes_with_betas({"BANKNIFTY": 2.0, "RELIANCE": 0.5}))
    bank = next(r for r in out["greeks"]["by_underlying"] if r["underlying"] == "BANKNIFTY")
    assert bank["delta"] is None and any("BANKNIFTY56000CE" in line for line in bank["incomplete"])
    assert out["greeks"]["complete"] is False
    assert all(v is None for v in out["greeks"]["total"].values())
    assert any("BANKNIFTY56000CE" in line for line in out["greeks"]["incomplete"])
    assert out["stress"]["worst"] is None and out["stress"]["scenarios"] == []
    assert any("BANKNIFTY56000CE" in line for line in out["stress"]["incomplete"])
    assert out["concentration"]["reason"] and all(r["share_pct"] is None for r in out["concentration"]["by_underlying"])
    assert out["lines"][0]["rank"] == "watch"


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


def _down(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, json={"detail": "SESSION_INVALID"})


def test_margin_unavailable_stays_unavailable_and_the_route_serves_the_read(monkeypatch):
    # This test is about a failed margin read, not expiry settlement.  Its minimal tracker has no calendar config.
    monkeypatch.setattr(pr, "contract_expired", lambda _pos, _now, _cfg: None)
    transport = httpx.MockTransport(_down)
    margins = BasketMargins(transport=transport, spawn=lambda fn: fn())
    engine = pr.PortfolioRisk(_Tracker(BOOK[:2] + BOOK[3:]), _Book(), clock=_Clock(), transport=transport, margins=margins)
    first = engine.read(NOW)["margin"]["primary"]
    assert first["state"] == "reading" and first.get("margin") is None   # being read: no figure
    again = engine.read(NOW)
    block = again["margin"]["primary"]
    assert block["state"] == "not_read" and block["reason"] == "Kite is not logged in"
    assert block.get("margin") is None and block["legs"] == 4
    assert again["betas"]["BANKNIFTY"]["beta"] is None   # no recorded closes read: unknown, never assumed
    assert any(s["kind"] == "correlated" and s["change"] is None for s in again["stress"]["scenarios"])
    sectors = {r["underlying"]: r["sector"] for r in again["concentration"]["by_underlying"]}
    assert sectors == {"NIFTY": "index", "BANKNIFTY": "index", "RELIANCE": "unknown"}   # list not read: never guessed
    app = FastAPI()
    app.include_router(pr.portfolio_risk_router(engine))
    body = TestClient(app).get(pr.ROUTE).json()
    assert body["information_only"] is True and body["margin"]["primary"]["state"] == "not_read"


def test_independent_upstream_reads_run_together(monkeypatch):
    engine = pr.PortfolioRisk(_Tracker([BOOK[0]]), _Book(), clock=_Clock())
    engine.open_positions = lambda _now, _accounts=None: [BOOK[0]]
    barrier = threading.Barrier(5)

    def read(*_args):
        barrier.wait(timeout=2)
        return {}

    engine.closes_for = read
    engine.sectors_for = read
    engine.margins_for = read
    engine.event_inputs = read
    engine.fallbacks = read
    monkeypatch.setattr(pr, "assess", lambda *_args, **kwargs: kwargs)
    out = engine.read(NOW)
    assert out["closes"] == out["sectors"] == out["margins"] == out["fallbacks"] == {}
    assert out["event_inputs"] == {}


def _basket(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/kite/basket-margin":
            return _down(request)
        seen.append(request.url.params.get_list("leg"))
        return httpx.Response(200, json={"initial": 90000.0, "final": 90000.0, "benefit": 0.0, "legs": [],
                                         "fetched_at": "x"})
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("book", [[BOOK[0]], BOOK])
def test_a_one_leg_account_and_a_book_over_four_legs_are_each_one_kite_basket(book):
    """T-3551: old code said "not read: 2 to 4 legs" for a one-leg account and for a book of 5 legs."""
    seen: list = []
    transport = _basket(seen)
    engine = pr.PortfolioRisk(_Tracker(book), _Book(), transport=transport,
                              margins=BasketMargins(transport=transport, spawn=lambda fn: fn()))
    engine.read(NOW)
    block = engine.read(NOW)["margin"]["primary"]
    assert block["state"] == "ok" and block["margin"] == 90000.0 and block["legs"] == len(book)
    assert "not the maximum loss" in block["note"]
    assert [len(legs) for legs in seen] == [len(book)]


CORE = Path(__file__).resolve().parents[2]


def test_nothing_that_gates_or_orders_imports_the_portfolio_risk_read():
    """Information only (D-006): the only importers outside tests are the trades app that serves the read and the carry
    check (T-3772, information only too: the leg and underlying-price rules, guarded the same way in its own test)."""
    importers = []
    for path in CORE.rglob("*.py"):
        if "tests" in path.parts or "node_modules" in path.parts or path.name == "portfolio_risk.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "portfolio_risk" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any("portfolio_risk" in n for n in names):
                importers.append(path.relative_to(CORE).as_posix())
    assert sorted(importers) == ["trades/api.py", "trades/carry_check.py"]
    tree = ast.parse((CORE / "trades" / "portfolio_risk.py").read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not [m for m in imported if m and ("gate" in m or "order" in m or m.startswith("ideas"))]
