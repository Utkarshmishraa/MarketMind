from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_settings_overview.py")
t = p.read_text(encoding="utf-8")
BS = "\\"
reps = [
    ('"trading:' + BS + 'n  max_daily_loss_rupees: 2500' + BS + 'n', '"trading:' + BS + 'n  daily_limit_r: 3' + BS + 'n'),
    ('"trading:' + BS + 'n  max_daily_loss_rupees: 3000' + BS + 'n', '"trading:' + BS + 'n  daily_limit_r: 2' + BS + 'n'),
    ('{"id": "limits.daily_loss", "group": "limits", "default": 2500, "glance": "daily_loss",',
     '{"id": "limits.daily_limit_r", "group": "limits", "default": 3, "glance": "daily_budget",'),
    ('"path": "trading.max_daily_loss_rupees"}', '"path": "trading.daily_limit_r"}'),
    ('rows["limits.daily_loss"]["value"] == 2500', 'rows["limits.daily_limit_r"]["value"] == 3'),
    ('limits.daily_loss"', 'limits.daily_limit_r"'),
    ('assert [g["tag"] for g in glance] == ["daily_loss"]', 'assert [g["tag"] for g in glance] == ["daily_budget"]'),
    ('assert glance[0]["value"] == "2500"', 'assert glance[0]["value"] == "3"'),
    ('["limits.daily_limit_r"] == "2500" and current["values"]["limits.daily_limit_r"] == "3000"',
     '["limits.daily_limit_r"] == "3" and current["values"]["limits.daily_limit_r"] == "2"'),
    ('changed[0]["previous_value"] == "2500"', 'changed[0]["previous_value"] == "3"'),
    ('len(data["glance"]) == 10', 'len(data["glance"]) == 11'),
    ('''    # T-362 / D-006: the daily loss is an ADVISORY personal guardrail in guardrails.yaml (risk.yaml has no trading block)
    guard = yaml.safe_load((so.MIA_DIR / "config" / "guardrails.yaml").read_text(encoding="utf-8"))
    assert "trading" not in risk
    assert tags["daily_loss"]["value"] == str(guard["daily_loss_rupees"])''', '''    # T-400: the glance shows the computed-budget settings (1R percent, daily R, capital base); no rupee test value
    budget = yaml.safe_load((so.MIA_DIR / "config" / "risk_budget.yaml").read_text(encoding="utf-8"))["risk_budget"]
    assert "trading" not in risk and "daily_loss" not in tags and "per_trade_loss" not in tags
    assert tags["one_r"]["value"] == str(budget["risk_pct"]) and tags["daily_budget"]["value"] == str(budget["daily_limit_r"])
    assert [g["tag"] for g in data["glance"]][:3] == ["one_r", "daily_budget", "capital_base"]'''),
]
for a, b in reps:
    assert t.count(a) >= 1, a[:80]
    t = t.replace(a, b)
p.write_text(t, encoding="utf-8")
print("ok")
