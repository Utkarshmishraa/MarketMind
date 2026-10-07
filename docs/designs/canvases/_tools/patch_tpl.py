from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_personal_levels.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''RISK = ({"trading": {"max_risk_per_trade_rupees": 1500, "max_daily_loss_rupees": 2500},
         "entry": {"min_risk_reward": 1.5}}, "test1234")''',
    '''# A legacy risk.yaml `trading` block (removed by T-362) must never revive a limit: kept here as a stale-config fixture.
RISK = ({"trading": {"max_risk_per_trade_rupees": 999, "max_daily_loss_rupees": 999},
         "entry": {"min_risk_reward": 1.5}}, "test1234")''')
rep('''    # T-362 / D-006: the per-trade budget is an advisory guardrail, off by default -> no limit shown
    assert risk["per_trade_limit"] is None and risk["within_limit"] is None
    assert risk["reward_risk_t1"] == round((targets[0] - 51.0) / (51.0 - stop), 2)
    daily = next(c for c in risk["checks"] if c["name"] == "daily_loss_remaining")
    assert daily["status"] == "N/A" and "guardrails" in daily["reason"]   # T-362 / D-006: advisory, off by default''',
    '''    # T-400: no guardrail rupee limit any more; without 1R (not passed here) the budget is unknown, with its reason
    assert "per_trade_limit" not in risk and "daily_limit" not in risk and risk["budget"] is None
    assert risk["budget_reason"] == "1R unavailable"
    assert risk["reward_risk_t1"] == round((targets[0] - 51.0) / (51.0 - stop), 2)
    assert [c["name"] for c in risk["checks"]] == ["risk_reward"]      # the removed helpers are gone (review M5)''')
start = t.index("def test_risk_block_reports_sizing_only_never_a_stop(monkeypatch):")
t = t[:start] + '''def test_risk_block_reports_sizing_only_never_a_stop():
    """R-083: 1R is SIZE information: lots that fit, OVER_BUDGET or SKIP_SIZE; the stop is unchanged.
    T-400: the budget is the computed 1R (design example 1: 3,000), not a guardrail rupee test value."""
    risk = RISK[0]
    skip = lv.risk_block(50.0, 40.0, [60.0], 350, 350, risk, "v", one_r=3000.0)    # one lot risks 3,500 > 3,000
    assert skip["lots_that_fit"] == 0 and skip["size_flag"] == "SKIP_SIZE"
    assert skip["size_text"] == "skip: one lot is above 1R" and skip["budget"] == 3000
    over = lv.risk_block(50.0, 46.0, [60.0], 1050, 350, risk, "v", one_r=3000.0)   # one lot 1,400 -> 2 fit, 3 held
    assert over["lots_that_fit"] == 2 and over["size_flag"] == "OVER_BUDGET" and over["size_text"] == "over 1R: 2 lots fit"
    assert over["risk_at_stop"] == 4200.0 and over["one_lot_risk"] == 1400.0 and over["risk_at_stop_r"] == 1.4
    fine = lv.risk_block(50.0, 46.0, [60.0], 350, 350, risk, "v", one_r=3000.0)
    assert fine["size_flag"] is None and fine["lots_that_fit"] == 2


def test_risk_block_ignores_a_legacy_trading_block_and_shows_no_budget_without_one_r(monkeypatch):
    """D-006 / T-400: a stale risk.yaml `trading` block never revives a limit; no 1R -> no budget, with a reason."""
    from orchestrator import guardrails
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": False, "trades_per_day": 5})
    out = lv.risk_block(50.0, 42.0, [60.0], 350, 350, RISK[0], "v", one_r_reason="Kite margins not read yet today")
    assert out["budget"] is None and out["max_trades_per_day"] is None and out["size_flag"] is None
    assert out["budget_reason"] == "Kite margins not read yet today" and "daily_limit" not in out
'''
p.write_text(t, encoding="utf-8")
print("ok")
