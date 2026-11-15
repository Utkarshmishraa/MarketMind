"""T-3517 (owner 15 Nov 2026): the portfolio stress report on the portfolio risk read. Fails on the old code: the read
had no index-move rows, no drivers of the worst case, no margin-after-the-move and no events before expiry. Every value
is SIMULATED (the T-3528 fixture book); a fixed clock (Saturday 14 Nov 2026 10:30 IST, off-market), no Kite, no
network, no orders."""
from __future__ import annotations

import ast
from datetime import date, datetime
from pathlib import Path

import pytest

from trades import portfolio_risk as pr
from trades import portfolio_stress as ps
from trades.tests.test_t3528_portfolio_risk import BOOK, CFG, NO_GAP_CONFIG, NOW, change, closes_with_betas, leg

CLOSES = closes_with_betas({"BANKNIFTY": 2.0, "RELIANCE": 0.5})


def run(positions, *, margins=None, events=None):
    return pr.assess(positions, [], NOW, closes=CLOSES, sectors={}, margins=margins or {}, sessions=60, cfg=CFG,
                     gap_beta=NO_GAP_CONFIG, event_inputs=events)


def test_index_moves_give_the_book_change_together_with_the_iv_shifts():
    out = run(BOOK)
    rows = {r["move_pct"]: r for r in out["moves"]}
    assert sorted(rows) == sorted(CFG["stress"]["underlying_moves_pct"])
    # NIFTY -2 %: BANKNIFTY by its beta 2 (-4 %), RELIANCE by 0.5 (-1 %)
    expected = change(BOOK[:3], -2.0) + change([BOOK[3]], -4.0) + change([BOOK[4]], -1.0)
    assert rows[-2.0]["change"] == pytest.approx(expected, abs=0.05) and "beta" in rows[-2.0]["basis"]
    up = next(r for r in rows[-2.0]["iv"] if r["iv_shift_points"] == 5.0)
    assert up["change"] == pytest.approx(change(BOOK[:3], -2.0, 5.0) + change([BOOK[3]], -4.0, 5.0)
                                         + change([BOOK[4]], -1.0, 5.0), abs=0.05)


def test_the_drivers_sum_to_the_worst_case_and_the_biggest_loser_is_named():
    out = run(BOOK)
    worst = out["stress"]["worst"]
    assert worst["scenario"]["change"] == worst["change"]
    assert sum(d["change"] for d in out["drivers"]) == pytest.approx(worst["change"], abs=0.1)
    assert [d["change"] for d in out["drivers"]] == sorted(d["change"] for d in out["drivers"])
    top = out["drivers"][0]
    assert any(line["text"].startswith(f"Worst case driven most by {top['name']}") for line in out["lines"])


def test_margin_after_the_move_is_unknown_never_guessed_and_funds_needed_add_the_loss():
    out = run(BOOK, margins={"primary": {"state": "ok", "margin": 150000.0}})
    m = out["margin_after"]
    assert m["now"] == 150000.0 and m["after_move"] is None and "not modelled" in m["after_reason"]
    assert m["funds_needed"] == pytest.approx(150000.0 + out["stress"]["worst"]["loss"], abs=0.01)
    unread = run(BOOK, margins={"primary": {"state": "not_read", "reason": "Kite is not logged in"}})["margin_after"]
    assert unread["now"] is None and unread["funds_needed"] is None and "Kite is not logged in" in unread["now_reason"]


def test_events_before_expiry_carry_a_modelled_gap_and_a_failed_read_is_unknown_never_none():
    inputs = {"symbols": {"NIFTY": {"state": "OK", "scheduled": [
        {"kind": "RBI_POLICY", "label": "RBI policy decision", "date": "2026-11-20"},
        {"kind": "RBI_POLICY", "label": "RBI after expiry", "date": "2026-12-05"}], "history": {}}}}
    out = run(BOOK, events=inputs)
    nifty = next(e for e in out["events"] if e["underlying"] == "NIFTY")
    assert nifty["expiry"] == "2026-11-24" and len(nifty["scheduled"]) == 1   # the December one is after expiry
    sc = nifty["scheduled"][0]["scenario"]
    assert sc["down"] is not None and sc["up"] is not None
    assert any(line["rank"] == "watch" and line["text"].startswith("NIFTY: RBI policy decision 20 Nov")
               for line in out["lines"])
    bank = next(e for e in out["events"] if e["underlying"] == "BANKNIFTY")
    assert bank["state"] == "unavailable" and bank["scheduled"] == []
    assert any("Events before BANKNIFTY expiry unknown" in line["text"] for line in out["lines"])


def test_the_engine_asks_one_event_read_to_the_last_expiry_since_the_first_entry():
    seen = []

    class _Tracker:
        cfg = None

        def _stored_open(self):
            return {p["position_key"]: p for p in BOOK}

    def events(symbols, until, since, now):
        seen.append((symbols, until, since))
        return {"symbols": {}, "reason": "the event read could not be reached (ConnectError)"}

    engine = pr.PortfolioRisk(_Tracker(), None, events=events)
    got = engine.event_inputs(BOOK, ["BANKNIFTY", "NIFTY", "RELIANCE"], NOW)
    assert seen == [(["BANKNIFTY", "NIFTY", "RELIANCE"], date(2026, 11, 24), datetime.fromisoformat(NOW.isoformat()))]
    assert got["reason"].startswith("the event read could not be reached")
    assert pr.PortfolioRisk(_Tracker(), None).event_inputs(BOOK, ["NIFTY"], NOW) is None


def test_a_leg_without_iv_leaves_moves_and_drivers_unknown():
    blind = leg("x1", "BANKNIFTY", right="CE", strike=56000, qty=35, ltp=None)
    out = run(BOOK + [blind], margins={"primary": {"state": "ok", "margin": 1.0}})
    assert all(r["change"] is None for r in out["moves"]) and out["drivers"] == []
    assert out["margin_after"]["funds_needed"] is None and out["margin_after"]["now"] == 1.0


def test_the_stress_report_imports_nothing_that_gates_or_orders():
    path = Path(__file__).resolve().parents[1] / "portfolio_stress.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not [m for m in imported if m and ("gate" in m or "order" in m or m.startswith("ideas"))]
