"""Owner 5 Nov 2026 (live 02:38 IST, /personal-trades): every open card's P&L showed "—", the Open P&L KPI "Not
available" and the top bar "4 open · risk not known" on legs whose fills were never stored (carried legs recorded before
T-391.BE1), although the price, average entry and quantity were known and each leg's risk_now had its risk at the stop.

Root causes: (1) the P&L contract built gross_since_entry only from the fills basis (realised None -> gross None), so a
leg without stored fills had no open P&L at all; (2) the open risk of the day block and /risk-day was built from the
TODAY-basis inputs, which never estimate the entry charges, and any unknown realised part ("no fills") nulled it too.

Now: gross since entry = side x (row price - average entry) x quantity, labelled ESTIMATE (fills not stored), with the
net if closed at that price (entry + exit charges estimated as one order per side); the open risk is the sum of each
leg's own risk_now (since entry), a locked-profit leg counting 0. Fixed clock, mocked upstream."""
from __future__ import annotations

from datetime import timedelta

from shared.contracts import daily_budget
from trades import fills_basis
from trades.tests.test_personal_trades import NOW, run, setup, sync  # noqa: F401 - the shared fixture


def test_open_leg_without_stored_fills_gets_an_estimated_gross_and_net(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                       # trade-journal 404: no fills stored for the leg
    item = tracker.positions(NOW)["items"][0]
    assert item["pnl_basis"] == fills_basis.NO_FILLS_BASIS and item["fill_count"] is None
    # old: gross_since_entry None ("no fills-based P&L for this leg") -> the card showed "—"
    assert item["gross_since_entry"] == round((52.0 - 51.0) * 700, 2)
    assert item["gross_since_entry_basis"] == fills_basis.GROSS_NO_FILLS_BASIS
    assert "average entry (fills not stored)" in item["gross_since_entry_basis"]
    est = item["charges_since_entry_estimate"]
    assert est is not None and est > 0
    assert item["net_since_entry_estimate"] == round(item["gross_since_entry"] - est, 2)
    assert item["net_since_entry_estimate_basis"].startswith("ESTIMATE")
    # the fills-basis fields stay unknown (Kite's blended average is not a fills figure) and the final net waits for
    # the close
    assert item["pnl"] is None and item["unrealised"] is None and item["net_since_entry"] is None


def test_the_estimate_follows_the_row_price_and_its_side(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    pos = {"status": "OPEN", "pnl_basis": fills_basis.NO_FILLS_BASIS, "avg_price": 100.0, "ltp": 90.0,
           "quantity": -50, "side": "SELL", "kind": "OPTION", "product": "NRML", "exchange": "NFO",
           "tradingsymbol": "NIFTY26NOV23450CE"}
    est = fills_basis.open_estimate(pos, tracker._costs())
    assert est["gross"] == 500.0 and est["charges"] > 0 and est["net"] == round(500.0 - est["charges"], 2)
    assert fills_basis.open_estimate({**pos, "ltp": None}, tracker._costs()) is None
    assert fills_basis.open_estimate({**pos, "pnl_basis": fills_basis.BASIS}, tracker._costs()) is None


def test_open_risk_of_the_day_is_the_legs_risk_now_when_fills_are_not_stored(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    body = tracker.positions(NOW, "all")
    leg_risk = body["items"][0]["risk_now"]["risk_at_stop"]
    assert leg_risk is not None and leg_risk > 0
    budget = body["day"]["budget"]
    # old: open_risk None ("realised P&L unknown ... (no fills); entry charges unknown ...")
    assert budget["open_risk"] == leg_risk
    assert budget["used"] is None and "no fills" in budget["unavailable"]["used"]   # today's realised stays unknown
    assert "open_risk" not in budget["unavailable"]


def _open_leg(name, stop, avg=100.0, since=None):
    leg = {"status": "OPEN", "name": name, "side": "BUY", "kind": "OPTION", "exchange": "NFO",
           "tradingsymbol": "NIFTY26NOV23450CE", "realised_gross": 0.0, "partial_exit_charges": 0.0,
           "entry_charges": 20.0, "avg_entry": avg, "open_quantity": 75, "current_stop": stop}
    if since is not None:
        leg["since_entry"] = since
    return leg


def test_locked_profit_counts_zero_risk_never_negative(setup):
    tracker, _, _ = setup
    costs = tracker._costs()
    losing = _open_leg("A", 80.0)
    locked = _open_leg("B", 130.0)        # stop above the entry: the stop keeps a gain
    out = daily_budget.day_facts([losing, locked], costs)
    a = daily_budget.leg_at_stop(losing, costs)
    assert daily_budget.leg_at_stop(locked, costs)["pnl_at_stop"] > 0
    assert out["open_risk"] == round(-a["pnl_at_stop"], 2)


def test_open_risk_reads_the_since_entry_inputs_and_survives_an_unknown_day_basis(setup):
    tracker, _, _ = setup
    costs = tracker._costs()
    # a carried leg whose today-basis average is unknown (no previous close) and entry charges unknown today
    day = {**_open_leg("C", 80.0, avg=None), "entry_charges": None, "realised_gross": None,
           "since_entry": {"avg_entry": 100.0, "entry_charges": 20.0, "entry_charges_basis": "ESTIMATE",
                           "entry_charges_reason": "estimate"}}
    out = daily_budget.day_facts([day], costs)
    expected = daily_budget.leg_at_stop({**day, **day["since_entry"]}, costs)
    assert out["open_risk"] == round(-expected["pnl_at_stop"], 2) and out["open_risk"] > 0
    assert out["used"] is None and out["unavailable"]["used"]
    assert out["legs"][0]["pnl_at_stop"] == expected["pnl_at_stop"]


def test_open_risk_unknown_names_its_own_reason(setup):
    tracker, _, _ = setup
    out = daily_budget.day_facts([_open_leg("D", None)], tracker._costs())
    assert out["open_risk"] is None and "no stop set on D" in out["unavailable"]["open_risk"]


def test_a_later_price_moves_the_estimate(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 55.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    item = tracker.positions(NOW + timedelta(minutes=1))["items"][0]
    assert item["gross_since_entry"] == round((55.0 - 51.0) * 700, 2)
