"""T-620 (G8, D-04): ONE per-leg P&L contract in the Tracker API.

Live 9 Oct 2026: the same closed leg read "loss Rs 1,036.75 before charges (charges UNKNOWN)" on the desk and
"Rs 1,181.42 after Rs 144.67 charges" on Personal trades, because the closed-trades read added charges while the
positions body (which the Orchestrator passes to the desk) carried only the gross `realised`. The contract
(fills_basis.pnl_contract) is now on every positions item AND every closed-trades item, with the same values:
gross / charges / net since entry and today, each with a basis, unknown = None + reason (never 0).

Old code: positions items had no gross_since_entry / charges_since_entry / net_since_entry / charges_today /
net_today, so every test here fails on it. All data is SIMULATED (mocked Kite)."""
from datetime import timedelta

from trade_tracker import fills_basis
from trade_tracker.personal_trades import PersonalTracker
from trade_tracker.tests.test_personal_trades import NOW, fill, kite_row, run, scenario, setup, sync  # noqa: F401

FIGURES = fills_basis.PNL_CONTRACT_FIELDS


def closed_leg_opened_today(tracker, upstream):
    """Buy 350 @ 50 (two orders), sell 350 @ 47: gross -1,050, charges from config/costs.yaml on 3 orders."""
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    fills = [fill("BUY", 175, 50.0, t[0], "b1"), fill("BUY", 175, 50.0, t[0] + timedelta(seconds=30), "b2"),
             fill("SELL", 350, 47.0, t[1], "s1")]
    scenario(upstream, [kite_row(0, 0.0, 47.0, pnl=-1050.0, close=49.0)], fills)
    run(sync(upstream, tracker, t[1], price_alerts=False))
    return t[2]


def test_closed_leg_contract_is_on_the_positions_item_and_equals_the_closed_trades_figures(setup):
    tracker, upstream, _ = setup
    at = closed_leg_opened_today(tracker, upstream)
    body = tracker.positions(at, "all")
    [leg] = body["items"]
    [trade] = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    expected_charges = fills_basis.charges("OPTION", "NRML", 350 * 50.0, 350 * 47.0, [175 * 50.0, 175 * 50.0, 350 * 47.0],
                                           tracker._costs())["total"]
    assert expected_charges and expected_charges > 0
    assert leg["pnl_contract"] == trade["pnl_contract"] == fills_basis.PNL_CONTRACT_VERSION
    assert leg["gross_since_entry"] == trade["gross_since_entry"] == trade["gross_pnl"] == -1050.0
    assert leg["charges_since_entry"] == trade["charges_since_entry"] == trade["costs"]["total"] == expected_charges
    net = round(-1050.0 - expected_charges, 2)
    assert leg["net_since_entry"] == trade["net_since_entry"] == trade["net_pnl"] == net
    # a leg opened today: today's figures are the since-entry figures
    assert leg["pnl_today"] == -1050.0 and leg["charges_today"] == expected_charges and leg["net_today"] == net
    for f in FIGURES:
        assert leg[f + "_reason"] is None, f
        assert leg[f] == trade[f], f
    assert "costs.yaml" in leg["charges_source"] and leg["charges_today_scope"] == fills_basis.CHARGES_OPENED_TODAY
    # old names are aliases of the contract, never a second calculation
    assert leg["pnl_since_entry"] == leg["gross_since_entry"]
    inputs = leg["risk_inputs"]
    assert inputs["realised_gross"] == leg["pnl_today"] and inputs["charges"] == leg["charges_today"]
    assert inputs["net_today"] == net and inputs["net_since_entry"] == net
    # the day block sums the same contract figures
    day = body["day"]
    assert day["closed_gross"] == -1050.0 and day["costs"] == expected_charges and day["closed_net"] == net
    assert day["budget"]["realised_net"] == net


def test_carried_leg_today_and_since_entry_are_consistent(setup):
    """Carried long 350 (bought earlier at 100), previous close 98; today buy 350 @ 96, sell 700 @ 105.
    Since entry 4,900; today 5,600. Charges since entry cover the whole leg record; today's only today's orders."""
    tracker, upstream, _ = setup
    upstream.budget = {"one_r": 1000.0, "daily_limit_r": 2, "equity": 100000.0}
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 10, 11)]
    scenario(upstream, [kite_row(350, 100.0, 97.0, overnight=350, close=98.0)], [])
    run(sync(upstream, tracker, t[0], price_alerts=False))
    buys = [fill("BUY", 350, 96.0, t[1], "b1")]
    scenario(upstream, [kite_row(700, 98.0, 97.0, overnight=350, close=98.0)], buys)
    run(sync(upstream, tracker, t[1], price_alerts=False))
    flat = kite_row(0, 0.0, 105.0, overnight=350, realised=0.0, pnl=4900.0, close=98.0)
    scenario(upstream, [flat], buys + [fill("SELL", 700, 105.0, t[2], "s1")])
    run(sync(upstream, tracker, t[2], price_alerts=False))
    run(sync(upstream, tracker, t[3], price_alerts=False))

    body = tracker.positions(t[3], "all")
    [leg] = body["items"]
    [trade] = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    today_only = fills_basis.charges("OPTION", "NRML", 350 * 96.0, 700 * 105.0, [350 * 96.0, 700 * 105.0],
                                     tracker._costs())["total"]
    assert leg["gross_since_entry"] == 4900.0 and leg["pnl_today"] == 5600.0
    assert leg["charges_today"] == today_only and leg["charges_today_scope"] == fills_basis.CHARGES_TODAY_ONLY
    assert leg["charges_since_entry"] is not None and leg["charges_since_entry"] >= today_only
    assert leg["net_since_entry"] == round(4900.0 - leg["charges_since_entry"], 2)
    assert leg["net_today"] == round(5600.0 - today_only, 2)
    for f in FIGURES:
        assert leg[f] == trade[f], f
    # the day block and the advisory budget are TODAY's figures of the same contract
    assert body["day"]["closed_gross"] == 5600.0 and body["day"]["costs"] == today_only
    assert body["day"]["closed_net"] == leg["net_today"] == body["day"]["budget"]["realised_net"]
    assert leg["risk_inputs"]["gross_since_entry"] == 4900.0
    assert leg["risk_inputs"]["charges_since_entry"] == leg["charges_since_entry"]


def test_unknown_charges_stay_null_with_a_reason_never_zero(setup, monkeypatch):
    monkeypatch.setattr(PersonalTracker, "_costs_cfg", staticmethod(lambda: None))
    tracker, upstream, _ = setup
    at = closed_leg_opened_today(tracker, upstream)
    body = tracker.positions(at, "all")
    [leg] = body["items"]
    [trade] = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert leg["gross_since_entry"] == -1050.0 and leg["pnl_today"] == -1050.0
    for item in (leg, trade):
        for f in ("charges_since_entry", "net_since_entry", "charges_today", "net_today"):
            assert item[f] is None, f
            assert item[f + "_reason"] == "costs config unavailable", f
    assert trade["net_pnl"] is None and trade["net_pnl_reason"] == "costs config unavailable"
    assert body["day"]["costs"] is None and body["day"]["closed_net"] is None
    assert leg["risk_inputs"]["charges"] is None


def test_open_leg_has_gross_and_today_but_no_charges_or_net_with_the_reason(setup):
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 1)]
    scenario(upstream, [kite_row(350, 50.0, 52.0, close=49.0)], [fill("BUY", 350, 50.0, t[0], "b1")])
    run(sync(upstream, tracker, t[0], price_alerts=False))
    [leg] = tracker.positions(t[1], "open")["items"]
    assert leg["gross_since_entry"] == 700.0 == leg["pnl_since_entry"] and leg["pnl_today"] == 700.0
    for f in ("charges_since_entry", "net_since_entry", "charges_today", "net_today"):
        assert leg[f] is None and leg[f + "_reason"] == fills_basis.OPEN_CHARGES_REASON, f


def test_contract_includes_a_broker_exit_square_off_charge_in_both_charges_figures():
    """Pure: an MIS leg exited by the broker pays Zerodha's square-off charge; both charges figures carry it."""
    pos = {"status": "CLOSED", "side": "BUY", "kind": "OPTION", "product": "MIS", "exchange": "NFO",
           "tradingsymbol": "X", "realised": -500.0, "buy_value": 5000.0, "sell_value": 4500.0,
           "order_values": [5000.0, 4500.0],
           "fill_list": [{"side": "BUY", "qty": 100, "price": 50.0, "order_id": "o1", "effect": "OPEN",
                          "placed_by": "U1", "user_id": "U1"},
                         {"side": "SELL", "qty": 100, "price": 45.0, "order_id": "o2", "effect": "CLOSE",
                          "placed_by": "ADMINSQF", "user_id": "U1"}]}
    cfg = PersonalTracker._costs_cfg()
    c = fills_basis.pnl_contract(pos, cfg, False, {"rupees_per_order": 50.0, "gst_pct": 18.0})
    base = fills_basis.leg_charges(pos, cfg)["total"]
    assert c["square_off_charge"]["total"] == 59.0
    assert c["charges_since_entry"] == c["charges_today"] == round(base + 59.0, 2)
    assert c["net_since_entry"] == c["net_today"] == round(-500.0 - base - 59.0, 2)
    assert c["charges_since_entry_parts"]["square_off"] == 59.0
