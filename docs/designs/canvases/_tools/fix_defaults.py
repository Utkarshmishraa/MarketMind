from pathlib import Path
import yaml
root = Path(r"C:\DONOTDELETE\MarketMind")
reg_path = root / "mia" / "config" / "settings_registry.yaml"
t = reg_path.read_text(encoding="utf-8")


def file_value(rel, path):
    data = yaml.safe_load((root / rel).read_text(encoding="utf-8"))
    for k in path.split("."):
        data = data[k]
    return data


def set_default(entry_id, rel, path):
    global t
    start = t.index(f"- id: {entry_id}\n")
    d0 = t.index("  default:", start)
    lab = t.index("  label:", d0)
    value = file_value(rel, path)
    if isinstance(value, (dict, list)):
        dumped = yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=1000, default_flow_style=False)
        block = "  default:\n" + "".join("    " + line + "\n" for line in dumped.rstrip("\n").split("\n"))
    else:
        block = "  default: " + yaml.safe_dump(value, default_flow_style=True).strip().removesuffix("...").strip() + "\n"
    t = t[:d0] + block + t[lab:]


set_default("limits.risk_budget", "mia/config/risk_budget.yaml", "risk_budget")
set_default("limits.capital_base", "mia/config/risk_budget.yaml", "risk_budget.equity")
set_default("limits.broker_rules", "mia/config/broker_rules.yaml", "zerodha")
set_default("rules.backtest_gate_thresholds", "mia/config/risk.yaml", "backtest_gate")
set_default("alerts.tiers", "mia/config/alerts.yaml", "tiers")
reg_path.write_text(t, encoding="utf-8", newline=chr(10))
yaml.safe_load(t)
print("ok")
