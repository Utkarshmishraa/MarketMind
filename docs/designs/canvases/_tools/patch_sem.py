from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_semantic_rules.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''def test_g21_entry_equal_to_stop_has_no_rupee_risk_figure():
    subject = {"event_type": "ACTIVATED", "entry": 10.0, "stop": 10.0, "contract": {"lot_size": 65}}
    got = risk_gate._lot_risk(subject, "per_trade_risk", {"lots": 1})
    assert isinstance(got, dict) and got["status"] == "UNAVAILABLE"      # zero risk is "unknown", never Rs 0 that passes''',
    '''def test_g21_entry_equal_to_stop_has_no_rupee_risk_figure():
    # T-400: the per-trade gate helper is deleted (review M5); the sizing block keeps the rule: zero risk is unknown
    out = rb.idea_sizing({"one_r": 3000.0}, {"allowance": {}, "expectancy": {}}, entry=10.0, stop=10.0, lot_size=65)
    assert out["loss_per_lot_at_stop"] is None and out["fit"] == "UNAVAILABLE"   # never Rs 0 that "fits"''')
rep('''def test_b02_lots_that_fit_are_floored_not_rounded():
    # budget Rs 1,000 / loss per lot (100 - 90) x 60 = Rs 600 = 1.67 lots -> 1 lot (round() would say 2: oversized risk)
    budget = {"effective_per_trade": 1000.0, "max_capital_per_trade_rupees": None, "confirmed": False}
    cfg = {"allowance": {"include_costs": False, "include_slippage": False}, "expectancy": {}}
    out = rb.idea_sizing(budget, cfg, entry=100.0, stop=90.0, lot_size=60, kind="EQUITY")
    assert out["lots_that_fit_by_risk"] == 1 and out["lots_that_fit"] == 1''',
    '''def test_b02_lots_that_fit_are_floored_not_rounded():
    # 1R available Rs 1,000 / loss per lot (100 - 90) x 60 = Rs 600 = 1.67 lots -> 1 lot (round() would say 2)
    budget = {"one_r": 1000.0, "max_capital_per_trade_rupees": 1_000_000.0, "live_cash": 1_000_000.0, "confirmed": False}
    cfg = {"allowance": {"include_costs": False, "include_slippage": False}, "expectancy": {}}
    out = rb.idea_sizing(budget, cfg, entry=100.0, stop=90.0, lot_size=60, kind="OPTION",
                         daily={"one_r_available": 1000.0, "unavailable": {}}, costs=rb.load_costs())
    assert out["lots_that_fit_by_risk"] == 1 and out["lots_that_fit"] == 1''')
rep('''def test_og08_open_risk_reduces_the_remaining_daily_budget():
    cfg = og_cfg()      # per trade 1500, daily 2500 (advisory ceilings switched on in the fixture)
    b = og.budget(cfg, realised_loss=0.0, open_risk=1200.0)
    assert b["daily_remaining"] == 1300.0 and b["effective"] == 1300.0
    assert og.budget(cfg, realised_loss=500.0, open_risk=1200.0)["daily_remaining"] == 800.0''',
    '''def test_og08_open_risk_reduces_the_remaining_daily_budget():
    # T-400: the guide reads 1R available from the daily budget block (open risk included, review M1)
    from orchestrator import daily_budget
    open_leg = {"status": "OPEN", "name": "B", "side": "BUY", "kind": "OPTION", "realised_gross": 0.0,
                "entry_charges": 27.11, "partial_exit_charges": 0.0, "avg_entry": 120.0, "open_quantity": 65,
                "current_stop": 96.0}
    day = daily_budget.compute(3000.0, 1, [open_leg], og_cfg()["costs"])      # budget 3,000; open risk 1,653.89
    b = og.budget(day)
    assert b["remaining"] == 1346.11 and b["effective"] == 1346.11''')
p.write_text(t, encoding="utf-8")
print("ok")
