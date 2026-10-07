from pathlib import Path
ROOT = Path(r"C:\DONOTDELETE\MarketMind\tests\e2e")
OLD_DECIDES = "decides: 'the Rs 1,500 / 2,500 risk-gate ceilings still decide; this block is information only'"
NEW_DECIDES = "decides: 'nothing: personal limits are advisory (D-006); this block is information only'"
OLD_LIMITS = "max_risk_per_trade_rupees: 1500, max_daily_loss_rupees: 2500,"
NEW_LIMITS = "one_r_rupees: 3000, daily_budget_rupees: 9000, limits_enforcement: 'ADVISORY',"
for name in ("coach-ui.cjs", "ideas-view-ui.cjs", "orch-polish-shots.cjs"):
    p = ROOT / name
    t = p.read_text(encoding="utf-8")
    assert OLD_DECIDES in t, name
    t = t.replace(OLD_DECIDES, NEW_DECIDES)
    t = t.replace(OLD_LIMITS, NEW_LIMITS)
    if name == "orch-polish-shots.cjs":
        old = "daily_loss_rupees: 1650, daily_loss_limit_rupees: 2500, daily_loss_pct: 66,"
        assert old in t
        t = t.replace(old, "daily_loss_rupees: 1650, daily_budget_rupees: 9000, daily_loss_pct: 18.3,")
    p.write_text(t, encoding="utf-8", newline="\n")
p = ROOT / "plan-ui.cjs"
t = p.read_text(encoding="utf-8")
reps = [
    ("words: 'No single trade may risk more than Rs 1,500. Stop for the day once losses reach Rs 2,500. At most 5 trades today, 1 open at a time. 1R = Rs 5,000 (1 percent of equity).'",
     "words: '1R Rs 5,000 (1 % of Kite start-of-day cash Rs 500,000). Daily budget Rs 15,000 (3 R); advisory, nothing is blocked.'"),
    ("words: 'No single trade may risk more than Rs 1,500. Stop for the day once losses reach Rs 2,500. 1R: equity unknown.'",
     "words: '1R: UNAVAILABLE (Kite margins not read yet). Daily budget: UNAVAILABLE (Kite margins not read yet).'"),
    ("'Rs 1,500', 'RBI_POLICY'", "'Daily budget Rs 15,000', 'RBI_POLICY'"),
]
for a, b in reps:
    assert a in t, a[:60]
    t = t.replace(a, b)
p.write_text(t, encoding="utf-8", newline="\n")
print("ok")
