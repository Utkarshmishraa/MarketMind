"""T-3739 (17 Nov review: account A's closed total +4,23,460 against +3,34,902 rebuilt from the closed records' fill
lists). The gap is 88,557.75 = the two carried legs' part exits of Fri 6 Nov (NIFTY 24800 CE 44,313.75, BANKNIFTY
58000 CE 44,244): real money FIFO books inside the leg, kept as booked_earlier, whose fills are in the earlier session's
record and not in the closing record's fill list (only the carried remainder is). Nothing is counted twice; what was
wrong is the charges: the closed net took off only the closing record's orders (the carried lot and the last sale), so
the earlier session's sale and the buy it closed were never charged anywhere and the net was too high by their charges.

Fixture: the T-3177 Friday (two buys and a part exit of NIFTY 24800 CE), carried over the weekend, sold Monday. The leg's
net must equal every fill FIFO minus the charges of every order of the leg. Mocked Kite, fixed clock."""
from trades import fills_basis
from trades.personal_views import ViewsMixin
from trades.tests.test_personal_trades import fill, run, setup, sync  # noqa: F401
from trades.tests.test_t3180_kite_book_basis import A, at, friday, reset_book, row

FILLS = [("BUY", 325, 200.0, "a1"), ("BUY", 65, 370.2, "a2"), ("SELL", 325, 336.35, "a3"), ("SELL", 65, 500.0, "m1")]


def _close_monday(tracker, upstream):
    friday(tracker, upstream, "2026-10-30")
    reset_book(upstream)
    run(sync(upstream, tracker, at("2026-11-02", 9, 16), price_alerts=False))
    upstream.fills = [fill("SELL", 65, 500.0, at("2026-11-02", 10), "m1", A)]
    rows = [row(A, 1, 65, 0, 0.0, 500.0, overnight=65, pnl=round((500.0 - 370.2) * 65, 2))]
    upstream.positions_body = {"open": [], "net": rows, "day": []}
    run(sync(upstream, tracker, at("2026-11-02", 10, 5), price_alerts=False))
    run(sync(upstream, tracker, at("2026-11-02", 16, 0), price_alerts=False))
    items = [i for i in tracker.closed_trades(at("2026-11-02", 0).date(), at("2026-11-02", 0).date())["items"]
             if i["tradingsymbol"] == A]
    assert len(items) == 1, items
    return items[0]


def test_a_carried_leg_s_net_is_every_fill_minus_the_charges_of_every_order(setup):
    tracker, upstream, _ = setup
    leg = _close_monday(tracker, upstream)
    gross = round(325 * (336.35 - 200.0) + 65 * (500.0 - 370.2), 2)   # FIFO over all four fills
    assert leg["gross_since_entry"] == gross and leg["booked_earlier"] == 44313.75
    buy = sum(q * p for s, q, p, _ in FILLS if s == "BUY")
    sell = sum(q * p for s, q, p, _ in FILLS if s == "SELL")
    whole = fills_basis.charges("OPTION", "NRML", buy, sell, [q * p for _, q, p, _ in FILLS],
                                ViewsMixin._costs_cfg(), exchange="NFO", tradingsymbol=A)["total"]
    assert whole and whole > 0
    # old code: only the carried lot's and Monday's orders were charged (net higher by Friday's orders' charges)
    assert abs(leg["charges_since_entry"] - whole) <= 0.05, (leg["charges_since_entry"], whole)
    assert abs(leg["net_since_entry"] - (gross - whole)) <= 0.05
    assert leg["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL and leg["charges_before"] > 0


def test_a_carry_in_recorded_before_the_charges_were_kept_says_its_net_leaves_them_out():
    pos = {"status": "CLOSED", "side": "BUY", "realised": 8437.0, "kind": "OPTION", "product": "NRML",
           "exchange": "NFO", "tradingsymbol": A, "order_values": [24063.0, 32500.0], "buy_value": 24063.0,
           "sell_value": 32500.0, "carry_in": {"realised_before": 44313.75}}
    c = fills_basis.pnl_contract(pos, ViewsMixin._costs_cfg(), True)
    assert c["gross_since_entry"] == round(8437.0 + 44313.75, 2) and c["net_since_entry"] is not None
    assert c["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_WITHOUT_EARLIER
    assert c["charges_since_entry_scope_reason"] == fills_basis.CHARGES_BEFORE_NOT_RECORDED
    # nothing booked earlier: nothing to charge, the scope is the whole leg
    c0 = fills_basis.pnl_contract({**pos, "carry_in": {"realised_before": 0.0}}, ViewsMixin._costs_cfg(), True)
    assert c0["charges_before"] == 0.0 and c0["charges_since_entry_scope"] == fills_basis.CHARGES_SCOPE_ALL


def test_booked_part_charges_leave_out_the_lots_still_held():
    rows = [{"time": "t1", "side": "BUY", "qty": 325, "price": 200.0, "order_id": "a1", "effect": "OPEN"},
            {"time": "t2", "side": "BUY", "qty": 65, "price": 370.2, "order_id": "a2", "effect": "OPEN"},
            {"time": "t3", "side": "SELL", "qty": 325, "price": 336.35, "order_id": "a3", "effect": "CLOSE"}]
    cfg = ViewsMixin._costs_cfg()
    pos = {"fill_list": rows, "kind": "OPTION", "product": "NRML", "exchange": "NFO", "tradingsymbol": A}
    got = fills_basis.booked_part_charges(pos, 65, cfg)
    want = fills_basis.charges("OPTION", "NRML", 65000.0, 325 * 336.35, [65000.0, 325 * 336.35], cfg,
                               exchange="NFO", tradingsymbol=A)["total"]
    assert got == {"total": want, "reason": None}
    assert fills_basis.booked_part_charges({**pos, "fill_list": rows[:2]}, 390, cfg) == {"total": 0.0, "reason": None}
