from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_t362_fail_closed.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


rep('''    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": True, "per_trade_loss_rupees": 1500,
                                                               "daily_loss_rupees": 2500, "trades_per_day": 5,
                                                               "cooldown_after_loss_minutes": 30})''',
    '''    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": True, "trades_per_day": 5,
                                                               "cooldown_after_loss_minutes": 30})''')
rep('''    cfg = {"enabled": True, "per_trade_loss_rupees": 1500, "daily_loss_rupees": 2500, "trades_per_day": 5,
           "cooldown_after_loss_minutes": 30}''', '''    cfg = {"enabled": True, "trades_per_day": 5, "cooldown_after_loss_minutes": 30,
           "per_trade_loss_rupees": 999, "daily_loss_rupees": 999}    # T-400: stale rupee keys revive nothing''')
rep('''    out = guardrails.evaluate(cfg, positions, now, card_one_lot_risk=975.0)
    status = {c["name"]: c["status"] for c in out["checks"]}
    assert status == {"card_risk": "OK", "daily_loss": "WARN", "trades_today": "WARN", "trade_loss": "WARN",
                      "cooldown": "WARN"}
    assert out["blocking"] is False and len(out["warnings"]) == 4 and out["enforcement"] == "ADVISORY"
    unknown = guardrails.evaluate(cfg, None, now, None, "Trade Tracker unreachable")''',
    '''    out = guardrails.evaluate(cfg, positions, now)
    status = {c["name"]: c["status"] for c in out["checks"]}
    assert status == {"trades_today": "WARN", "cooldown": "WARN"}      # T-400: no rupee rows
    assert out["blocking"] is False and len(out["warnings"]) == 2 and out["enforcement"] == "ADVISORY"
    unknown = guardrails.evaluate(cfg, None, now, "Trade Tracker unreachable")''')
rep('''    off = premarket_plan.risk_block({"trading": {"max_risk_per_trade_rupees": 1500}}, None, {"enabled": False})
    assert off["max_loss_per_trade_rupees"] is None and "Advisory" not in off["words"]
    on = premarket_plan.risk_block({}, None, {"enabled": True, "per_trade_loss_rupees": 1500, "daily_loss_rupees": 2500,
                                              "trades_per_day": 5, "cooldown_after_loss_minutes": 30})
    assert on["max_loss_per_day_rupees"] == 2500 and on["trades_allowed_per_day"] == 5''',
    '''    off = premarket_plan.risk_block({"trading": {"max_risk_per_trade_rupees": 999}}, None, {"enabled": False})
    assert "max_loss_per_trade_rupees" not in off and "Advisory" not in off["words"]
    on = premarket_plan.risk_block({}, None, {"enabled": True, "per_trade_loss_rupees": 999, "daily_loss_rupees": 999,
                                              "trades_per_day": 5, "cooldown_after_loss_minutes": 30})
    assert "max_loss_per_day_rupees" not in on and on["trades_allowed_per_day"] == 5 and "Rs 999" not in on["words"]''')
p.write_text(t, encoding="utf-8", newline="\n")
print("ok")
