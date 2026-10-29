"""T-620 (G8, D-04): every surface shows the same gross, charges and net for one closed leg.

Live 9 Oct 2026: the desk read "loss Rs 1,036.75 before charges (charges UNKNOWN)" while Personal trades read
"Rs 1,181.42 after Rs 144.67 charges" for the same leg: /monitor's closed rows (desk) and /personal/closed (desk
Review card) passed only the gross `realised`, and the personal summary (AIAD desk) gave gross only, while the
Tracker's closed-trades read (Personal trades, served to the server through the Tracker proxy) added charges.

Here ONE real Tracker (mocked Kite, SIMULATED fills) feeds the real Orchestrator readers. Old code: the monitor and
/personal/closed items had no net_pnl / charges and the summary's closed legs had no realised_net, so this fails."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import personal_closed_router, personal_summary_router, pnl_contract
from market_contracts import daily_budget
from orchestrator.ideas import monitor
from orchestrator.ideas.store import IdeaStore
from trade_tracker.personal_trades import personal_router
from trade_tracker.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401


def _closed_leg(tracker, upstream):
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    fills = [fill("BUY", 350, 50.0, t[0], "b1"), fill("SELL", 350, 47.0, t[1], "s1")]
    scenario(upstream, [kite_row(0, 0.0, 47.0, pnl=-1050.0, close=49.0)], fills)
    run(sync(upstream, tracker, t[1], price_alerts=False))
    return t[2]


def _figures(gross, charges, net):
    return {"gross": gross, "charges": charges, "net": net}


def test_one_closed_leg_has_the_same_gross_charges_and_net_on_every_surface(setup, tmp_path, monkeypatch):
    tracker, upstream, _ = setup
    at = _closed_leg(tracker, upstream)
    client = TestClient(_app(tracker))
    # the positions route reads the wall clock; the same body at the test clock, through JSON as on the wire
    positions = json.loads(json.dumps(tracker.positions(at, "all")))
    trades = client.get("/api/tracker/personal/trades",
                        params={"from": NOW.date().isoformat(), "to": NOW.date().isoformat()}).json()
    [leg] = positions["items"]
    [trade] = trades["items"]
    assert leg["charges_since_entry"] and leg["charges_since_entry"] > 0
    truth = _figures(-1050.0, leg["charges_since_entry"], round(-1050.0 - leg["charges_since_entry"], 2))

    # Tracker contract (positions item) and the server Personal trades (Tracker closed-trades item, old names = aliases)
    assert _figures(leg["gross_since_entry"], leg["charges_since_entry"], leg["net_since_entry"]) == truth
    assert _figures(trade["gross_pnl"], trade["costs"]["total"], trade["net_pnl"]) == truth
    assert _figures(trade["gross_since_entry"], trade["charges_since_entry"], trade["net_since_entry"]) == truth

    # Orchestrator GET /personal/closed (desk Review card)
    [closed] = personal_closed_router.closed_items(positions, NOW.date().isoformat())[0]
    assert _figures(closed["gross_pnl"], closed["charges"], closed["net_pnl"]) == truth
    assert _figures(closed["gross_since_entry"], closed["charges_since_entry"], closed["net_since_entry"]) == truth

    # Orchestrator GET /personal/summary (AIAD trade desk)
    summary = personal_summary_router.summarise(positions, None)
    [row] = summary["closed_legs_latest"]
    assert _figures(row["realised_gross"], row["charges"], row["realised_net"]) == truth
    totals = summary["day_totals"]
    assert _figures(totals["closed_realised_gross"], totals["closed_charges"], totals["closed_realised_net"]) == truth

    # Orchestrator GET /monitor closed rows (desk "Closed today": desk-v2 reads pnl / charges / net_pnl)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()

    async def stub(url, timeout):
        return positions, None

    async def no_gate(items):
        return None

    monkeypatch.setattr(monitor, "tracker_positions", stub)
    body = asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), no_gate,
                                             now=at + timedelta(minutes=1)))
    [desk] = body["closed_today"]["items"]
    assert _figures(desk["pnl"], desk["charges"], desk["net_pnl"]) == truth
    assert desk["net_pnl_reason"] is None and desk["charges_source"] == leg["charges_source"]

    # Orchestrator daily budget (risk-day) over the Tracker's risk inputs: today's net of the same contract
    out = daily_budget.compute(1000.0, 2, [leg["risk_inputs"]], tracker._costs(), None, 100000.0)
    assert out["realised_net"] == truth["net"] == leg["net_today"]


def test_readers_keep_unknown_charges_null_with_the_reason(setup, monkeypatch):
    from trade_tracker.personal_trades import PersonalTracker
    monkeypatch.setattr(PersonalTracker, "_costs_cfg", staticmethod(lambda: None))
    tracker, upstream, _ = setup
    at = _closed_leg(tracker, upstream)
    positions = tracker.positions(at, "all")
    [closed] = personal_closed_router.closed_items(positions, NOW.date().isoformat())[0]
    assert closed["gross_pnl"] == -1050.0
    assert closed["charges"] is None and closed["net_pnl"] is None
    assert closed["net_pnl_reason"] == "costs config unavailable"
    [row] = personal_summary_router.summarise(positions, None)["closed_legs_latest"]
    assert row["charges"] is None and row["realised_net"] is None and row["net_reason"] == "costs config unavailable"


def test_an_older_tracker_without_the_contract_gives_null_with_a_reason_never_zero():
    item = {"id": "x", "status": "CLOSED", "realised": -100.0}
    c = pnl_contract.contract_of(item)
    assert all(c[f] is None and c[f + "_reason"] == pnl_contract.NO_CONTRACT for f in pnl_contract.FIGURES)
    assert pnl_contract.closed_aliases(item) == {"gross_pnl": None, "net_pnl": None,
                                                 "net_pnl_reason": pnl_contract.NO_CONTRACT, "charges": None,
                                                 "charges_reason": pnl_contract.NO_CONTRACT}


def _app(tracker):
    app = FastAPI()
    app.include_router(personal_router(tracker))
    return app
