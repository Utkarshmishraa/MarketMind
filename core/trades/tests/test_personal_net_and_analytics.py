"""6 Oct user feedback: net figures, 'no levels' outcome, user stop, and the T-353 analytics backend.

Charges are hand-computed below from config/costs.yaml (zerodha.com/charges, as_of 2026-10-06):
brokerage Rs 20 per EXECUTED order; STT 0.15 % of sell premium; NSE txn 0.03553 % of turnover; SEBI Rs 10/crore;
IPFT Rs 0.01/crore; stamp 0.003 % of buy value; GST 18 % on (brokerage + txn + SEBI + IPFT). Each part rounded to
paise, total = sum of the rounded parts. No slippage on real fills.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from trades import analytics, fills_basis as fb
from trades.analytics_router import analytics_router, compute
from trades.personal_routes import personal_router
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository
from fixtures.personal_synth import digest, generate
from option_charges import load_costs

COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
KEY = ("NFO", "NIFTY26O0725000CE", "NRML")


def _fill(tid, oid, side, qty, price, minute):
    at = datetime(2026, 10, 6, 9, 30, tzinfo=IST) + timedelta(minutes=minute)
    return {"trade_id": tid, "order_id": oid, "exchange": KEY[0], "symbol": KEY[1], "product": KEY[2], "side": side,
            "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat()}


# Leg 1: buy order A partly filled 75 @ 100 then 75 @ 101 (ONE order, two fills); sell order B 75 @ 110, order C 75 @ 95.
# Leg 2 (re-entry, same contract, same day): buy order D 75 @ 50; sell order E 75 @ 40.
FILLS = [_fill("t1", "A", "BUY", 75, 100.0, 0), _fill("t2", "A", "BUY", 75, 101.0, 0.5),
         _fill("t3", "B", "SELL", 75, 110.0, 10), _fill("t4", "C", "SELL", 75, 95.0, 20),
         _fill("t5", "D", "BUY", 75, 50.0, 40), _fill("t6", "E", "SELL", 75, 40.0, 55)]


def _legs():
    return fb.build_legs(FILLS)["|".join(KEY)]


def test_partial_fills_multi_leg_gross_charges_net_by_hand():
    leg1, leg2 = _legs()
    # FIFO gross: (110 - 100) x 75 = +750 ; (95 - 101) x 75 = -450  -> +300
    assert leg1["realised"] == 300.0 and leg1["status"] == "CLOSED"
    assert len(leg1["order_values"]) == 3                       # orders A, B, C (A's two partial fills = one order)
    assert leg1["buy_value"] == 15075.0 and leg1["sell_value"] == 15375.0   # 75x100+75x101 ; 75x110+75x95
    c1 = fb.leg_charges({**leg1, "kind": "OPTION", "product": "NRML"}, COSTS)
    # brokerage 3 x 20 = 60.00
    # STT 15375 x 0.15 % = 23.0625 -> 23.06
    # txn (15075 + 15375 = 30450) x 0.03553 % = 10.818885 -> 10.82
    # SEBI 30450 x 10 / 1e7 = 0.03045 -> 0.03 ; IPFT 30450 x 0.01 / 1e7 = 0.0000305 -> 0.00
    # stamp 15075 x 0.003 % = 0.45225 -> 0.45
    # GST 18 % x (60 + 10.818885 + 0.03045 + 0.0000305) = 18 % x 70.8493655 = 12.75288579 -> 12.75
    # total = 60 + 23.06 + 10.82 + 0.03 + 0.00 + 0.45 + 12.75 = 107.11 ; net = 300 - 107.11 = 192.89
    assert (c1["brokerage"], c1["stt"], c1["exchange"], c1["sebi"], c1["ipft"], c1["stamp_duty"], c1["gst"]) == \
        (60.0, 23.06, 10.82, 0.03, 0.0, 0.45, 12.75)
    assert c1["total"] == 107.11 and round(300 - c1["total"], 2) == 192.89
    assert c1["orders"] == 3 and "not added" in c1["slippage"]
    # Leg 2: gross (40 - 50) x 75 = -750
    assert leg2["realised"] == -750.0 and leg2["leg_no"] == 2
    c2 = fb.leg_charges({**leg2, "kind": "OPTION", "product": "NRML"}, COSTS)
    # brokerage 2 x 20 = 40 ; STT 3000 x 0.15 % = 4.50 ; txn 6750 x 0.03553 % = 2.398275 -> 2.40
    # SEBI 6750 x 10/1e7 = 0.00675 -> 0.01 ; IPFT -> 0.00 ; stamp 3750 x 0.003 % = 0.1125 -> 0.11
    # GST 18 % x (40 + 2.398275 + 0.00675 + 0.00000675) = 18 % x 42.40503 = 7.6329 -> 7.63
    # total = 40 + 4.50 + 2.40 + 0.01 + 0.00 + 0.11 + 7.63 = 54.65 ; net = -750 - 54.65 = -804.65
    assert c2["total"] == 54.65
    # Day: gross 300 - 750 = -450 ; charges 107.11 + 54.65 = 161.76 ; net -450 - 161.76 = -611.76
    items = [{**l, "kind": "OPTION", "product": "NRML", "unrealised": 0.0, "costs": c["total"], "charges": c}
             for l, c in ((leg1, c1), (leg2, c2))]
    day = fb.day_summary(items, "2026-10-06")
    assert day["closed_gross"] == -450.0 and day["costs"] == 161.76 and day["closed_net"] == -611.76
    assert day["charges_breakdown"]["brokerage"] == 100.0 and day["charges_breakdown"]["gst"] == 20.38


def test_old_model_overstated_charges_slippage_and_two_orders():
    """The pre-fix net used replay_lab.costs_for (backtest model: +0.5 % slippage per side, 2 orders) on real
    fills. For leg 1 that is Rs 40 brokerage + Rs 152.25 slippage instead of Rs 60 brokerage + none."""
    from option_charges import costs_for
    old = costs_for(100.5, 102.5, 75, 2, COSTS)
    assert old["slippage"] == 152.25          # (100.5 + 102.5) x 0.5 % x 150
    assert old["total"] > fb.leg_charges({**_legs()[0], "kind": "OPTION", "product": "NRML"}, COSTS)["total"] + 100


def test_legacy_record_without_order_values_assumes_one_order_per_side():
    rec = {"kind": "OPTION", "product": "NRML", "side": "BUY", "realised": 750.0, "entry_price": 100.0,
           "exit_price": 110.0, "closed_quantity": 75}
    c = fb.leg_charges(rec, COSTS)
    assert c["orders_basis"] == "ASSUMED_ONE_ORDER_PER_SIDE" and c["brokerage"] == 40.0
    assert fb.leg_charges({**rec, "kind": "EQUITY", "product": "NRML"}, COSTS)["total"] is None   # not modelled
    assert fb.leg_charges({**rec, "realised": None}, COSTS)["total"] is None


def test_equity_intraday_brokerage_capped_per_order():
    # MIS: brokerage min(0.03 % x order value, 20): order 1 value 100000 -> 30 capped at 20 ; order 2 value 20000 -> 6
    c = fb.charges("EQUITY", "MIS", 100000.0, 20000.0, [100000.0, 20000.0], COSTS)
    assert c["brokerage"] == 26.0
    assert c["stt"] == 5.0                      # 20000 x 0.025 %


# ── 'no levels' outcome and the user's own stop ─────────────────────────────────────────────────────────────

@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def _store(t, pos):
    with t.repo.connect() as conn:
        t._save(conn, pos, datetime(2026, 10, 6, 10, 0, tzinfo=IST))


def _closed_pos(pid, **extra):
    leg = _legs()[0]
    pos = {"id": pid, "position_key": "|".join(KEY), "status": "CLOSED", "first_seen": "2026-10-06T04:00:00+00:00",
           "tradingsymbol": KEY[1], "exchange": KEY[0], "product": KEY[2], "kind": "OPTION", "side": "BUY",
           "lot_size": 75, "levels": None, "levels_at_entry": None, "levels_requested_at": None}
    PersonalTracker._close_fields(pos, leg, datetime(2026, 10, 6, 10, 0, tzinfo=IST))
    pos.update(extra)
    return pos


def test_closed_leg_without_stop_says_why_and_net_is_fills_based(tracker):
    _store(tracker, _closed_pos("a"))
    _store(tracker, _closed_pos("b", levels_requested_at="2026-10-06T04:01:00+00:00",
                                levels={"status": "UNAVAILABLE", "reasons": ["Orchestrator levels unreachable"]}))
    items = {i["id"]: i for i in tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"]}
    assert items["a"]["outcome"] == "NO_STOP_RECORDED" and "between two Tracker reads" in items["a"]["no_stop_reason"]
    assert items["b"]["no_stop_reason"] == "Orchestrator levels unreachable"
    assert items["a"]["gross_pnl"] == 300.0 and items["a"]["costs"]["total"] == 107.11 and items["a"]["net_pnl"] == 192.89
    assert items["a"]["r_multiple"] is None and items["a"]["lots"] == 2


def test_user_stop_only_while_open_and_used_for_r(tracker):
    open_pos = {"id": "o", "position_key": "|".join(KEY), "status": "OPEN", "first_seen": "2026-10-06T04:00:00+00:00",
                "tradingsymbol": KEY[1], "exchange": KEY[0], "product": KEY[2], "kind": "OPTION", "side": "BUY",
                "anchor_entry": 100.0, "avg_price": 100.5, "quantity": 150}
    _store(tracker, open_pos)
    with pytest.raises(ValueError):
        tracker.set_plan("o", 105.0)               # a long's stop must be below the entry
    assert tracker.set_plan("o", 90.0, [120])["user_plan"]["stop"] == 90.0
    with pytest.raises(ValueError):
        tracker.set_plan("o", -1)                 # not a price
    with pytest.raises(LookupError):
        tracker.set_plan("nope", 90.0)
    closed = _closed_pos("o", user_plan={"stop": 90.0, "targets": [120], "set_at": "x", "source": "USER"},
                         anchor_entry=100.0)
    _store(tracker, closed)
    with pytest.raises(ValueError):
        tracker.set_plan("o", 90.0)               # closed: never after the outcome is known
    row = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    # T-512: R from the leg's AVERAGE entry (75 @ 100 + 75 @ 101 = 100.5), not the first fill (anchor 100):
    # (exit avg 102.5 - 100.5) / (100.5 - 90) = 0.1905 -> 0.19
    assert row["stop_source"] == "USER_AT_ENTRY" and row["r_multiple"] == 0.19 and row["outcome"] == "NEITHER"


def test_r_uses_the_user_stop_recorded_first_and_a_move_is_an_event(tracker):
    """Trader review (T-400): R was measured against the LATEST user stop (personal_trades.py _closed_view). It must
    use the stop recorded at entry; the current stop is a separate field and every move is an event."""
    open_pos = {"id": "m", "position_key": "|".join(KEY), "status": "OPEN", "first_seen": "2026-10-06T04:00:00+00:00",
                "tradingsymbol": KEY[1], "exchange": KEY[0], "product": KEY[2], "kind": "OPTION", "side": "BUY",
                "anchor_entry": 100.0, "avg_price": 100.0, "quantity": 150}
    _store(tracker, open_pos)
    first = tracker.set_plan("m", 90.0)["user_plan"]
    assert first["initial_stop"] == 90.0 and first["moves"] == []
    moved = tracker.set_plan("m", 95.0)["user_plan"]
    assert moved["stop"] == 95.0 and moved["initial_stop"] == 90.0
    assert moved["moves"][0]["from"] == 90.0 and moved["moves"][0]["to"] == 95.0
    assert [e["event_type"] for e in tracker.events_for("m")] == ["USER_STOP_MOVED"]
    closed = _closed_pos("m", user_plan=moved, anchor_entry=100.0)
    _store(tracker, closed)
    row = tracker.closed_trades(date(2026, 10, 6), date(2026, 10, 6))["items"][0]
    # R = (exit avg 102.5 - average entry 100.5) / (100.5 - 90) = 0.19 from the FIRST stop (the latest, 95, would
    # give 0.36); T-512: the average entry, not the first fill
    assert row["stop"] == 90.0 and row["r_multiple"] == 0.19 and row["user_stop_moves"][0]["to"] == 95.0
    assert "trade's own risk" in row["r_basis"] and "1R" not in row["r_basis"]   # T-887: no 1R wording


def test_plan_route_and_cross_site_guard(tracker):
    from shared.observability.web_guard import install_cross_site_guard
    _store(tracker, {"id": "o", "position_key": "k", "status": "OPEN", "first_seen": "2026-10-06T04:00:00+00:00",
                     "tradingsymbol": "X", "exchange": "NFO", "side": "BUY", "anchor_entry": 100.0})
    app = FastAPI()
    install_cross_site_guard(app)
    app.include_router(personal_router(tracker))
    client = TestClient(app)
    assert client.post("/api/trades/personal/positions/o/plan", json={"stop": 95},
                       headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/trades/personal/positions/o/plan", json={"stop": 95}).status_code == 200
    assert client.post("/api/trades/personal/positions/o/plan", json={"stop": 120}).status_code == 422
    assert client.post("/api/trades/personal/positions/zz/plan", json={"stop": 95}).status_code == 404


# ── analytics (T-353) ───────────────────────────────────────────────────────────────────────────────────────

def _t(i, day, hh, mm, pnl, hold=10, lots=1, r=None, cost=40.0):
    e = datetime(2026, 9, day, hh, mm, tzinfo=IST)
    return {"id": f"T{i}", "tradingsymbol": "NIFTYX", "kind": "OPTION", "underlying": "NIFTY", "option_type": "CE",
            "product": "NRML", "entry_at": e.isoformat(), "exit_at": (e + timedelta(minutes=hold)).isoformat(),
            "gross_pnl": pnl + cost, "costs": {"total": cost}, "net_pnl": pnl, "r_multiple": r, "lots": lots,
            "hold_minutes": hold}


def test_metrics_by_hand_small_sample():
    # net P&L in exit order: +500, -200, -300, +100  (gross = net + 40 each)
    rows = [_t(1, 1, 10, 0, 500), _t(2, 1, 11, 0, -200), _t(3, 2, 10, 0, -300), _t(4, 2, 11, 0, 100)]
    rep = analytics.report(rows, date(2026, 9, 1), date(2026, 9, 30), "month")
    o = rep["overview"]
    assert o["net_pnl"]["value"] == 100.0 and o["gross_pnl"]["value"] == 260.0      # 100 + 4 x 40
    assert o["charges"]["value"] == 160.0
    # drag = 160 / (540 + 160 + 260 + 140) = 160 / 1100 = 14.545 %
    assert o["charges"]["drag_pct_of_gross"] == 14.55
    assert o["win_rate"]["value"] == 0.5 and o["win_rate"]["n"] == 4 and o["win_rate"]["headline"] is False
    # Wilson 95 % for 2/4: centre (0.5 + 0.9604/4)/(1 + 3.8416/4) = 0.5 ; half = 1.96 sqrt(0.0625 + 0.0600)/1.9604
    assert o["win_rate"]["ci95"] == [0.15, 0.85]
    for k in ("expectancy", "profit_factor", "expectancy_r", "avg_win", "payoff_ratio"):
        assert o[k]["value"] is None and o[k]["reason"] == "LOW_SAMPLE" and "min_n" in o[k]
    # equity 500, 300, 0, 100 ; peak 500 ; max drawdown 0 - 500 = -500 at T3 ; not recovered
    assert [p["equity"] for p in rep["equity"]] == [500.0, 300.0, 0.0, 100.0]
    assert o["max_drawdown"]["value"] == -500.0 and o["max_drawdown"]["recovered"] is False
    assert o["streaks"]["longest_loss"] == 2 and o["streaks"]["current"] == {"kind": "W", "length": 1}
    assert [c["net_pnl"] for c in rep["calendar"]] == [300.0, -200.0]
    assert all(f["status"] in ("LOW_SAMPLE", "NOT_MEASURABLE") for f in rep["behaviour"])
    assert rep["fixes"] == []


def test_net_null_when_any_trade_lacks_costs():
    rows = [_t(1, 1, 10, 0, 500), {**_t(2, 1, 11, 0, -200), "net_pnl": None, "costs": None}]
    o = analytics.report(rows, date(2026, 9, 1), date(2026, 9, 30), "month")["overview"]
    assert o["net_pnl"]["value"] is None and o["net_pnl"]["n_missing_costs"] == 1 and o["n_excluded"] == 1


def test_synthetic_generator_is_deterministic():
    assert digest(generate(seed=3)) == digest(generate(seed=3)) != digest(generate(seed=4))


def test_behaviour_checks_find_injected_patterns():
    rows = generate(seed=11, days=40, revenge=True, opening=True, oversize=True)
    rep = analytics.report(rows, date(2026, 1, 1), date(2026, 12, 31), "all")
    by = {f["id"]: f for f in rep["behaviour"]}
    assert by["REVENGE"]["status"] == "OK" and by["REVENGE"]["n_flagged"] > 0
    assert by["REVENGE"]["effect"]["expectancy_flagged"] < by["REVENGE"]["effect"]["expectancy_rest"]
    assert by["OPENING_MINUTES"]["status"] == "OK" and by["OPENING_MINUTES"]["impact_inr"] < 0
    assert by["AVERAGING_DOWN"]["status"] == "NOT_MEASURABLE"
    assert 1 <= len(rep["fixes"]) <= 3 and all(f["trades"] for f in rep["fixes"])
    assert rep["fixes"] == sorted(rep["fixes"], key=lambda f: f["impact_inr"])
    assert rep["overview"]["expectancy"]["n"] >= 20 and len(rep["overview"]["expectancy"]["ci95"]) == 2


def test_period_bounds_and_route(tracker):
    assert analytics.period_bounds("week", date(2026, 10, 7)) == (date(2026, 10, 5), date(2026, 10, 7))
    assert analytics.period_bounds("month", date(2026, 10, 7))[0] == date(2026, 10, 1)
    _store(tracker, _closed_pos("a"))
    body = compute(tracker, "all", now=datetime(2026, 10, 6, 12, 0, tzinfo=IST))
    assert body["overview"]["n_trades"] == 1 and body["overview"]["net_pnl"]["value"] == 192.89
    app = FastAPI()
    app.include_router(analytics_router(tracker))
    client = TestClient(app)
    assert client.get("/api/trades/analytics", params={"period": "all"}).status_code == 200
    assert client.get("/api/trades/analytics", params={"period": "year"}).status_code == 422


def test_trade_number_of_day_and_after_loss_buckets():
    # T-460: 17 trades on 1 Sep, 10 min apart from 09:30 (each held 5 min); trade 1 loses (exit 09:35).
    rows = [_t(i + 1, 1, 9 + (30 + 10 * i) // 60, (30 + 10 * i) % 60, -100 if i == 0 else 50, hold=5) for i in range(17)]
    bd = analytics.report(rows, date(2026, 9, 1), date(2026, 9, 30), "month")["breakdowns"]
    by_no = {r["key"]: r for r in bd["trade_no_of_day"]}
    assert [r["key"] for r in bd["trade_no_of_day"]] == ["1-5", "6-15", "16+"]
    assert by_no["1-5"]["n"] == 5 and by_no["6-15"]["n"] == 10 and by_no["16+"]["n"] == 2
    assert by_no["16+"]["win_rate"] is None and by_no["16+"]["low_sample"] is True     # small bucket: null, never 0
    after = {r["key"]: r["n"] for r in bd["after_loss_30m"]}
    assert after == {"no": 14, "yes": 3}      # trade 1 exits 09:35: trades 2-4 enter 5 / 15 / 25 min later


def test_after_loss_needs_the_loss_to_have_exited_first_and_within_30_min():
    rows = [_t(1, 2, 10, 0, -100, hold=5), _t(2, 2, 10, 40, 50, hold=5),     # 35 min after the losing exit: no
            _t(3, 2, 11, 0, -80, hold=30), _t(4, 2, 11, 10, 20, hold=5)]     # loss still open at entry: no
    after = {r["key"]: r["n"] for r in analytics.breakdowns(analytics.normalise(rows))["after_loss_30m"]}
    assert after == {"no": 4}


def test_t2761_the_report_notes_are_plain_words():
    """T-2761: the notes said "the Trade Tracker's stored personal legs" and "config/costs.yaml" on screen."""
    notes = " ".join(analytics.report([], date(2026, 9, 1), date(2026, 9, 30), "month")["limitations"])
    assert "Tracker" not in notes and ".yaml" not in notes and "n_missing_costs" not in notes
    assert "your recorded trades" in notes
