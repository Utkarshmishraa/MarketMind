from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\ideas\risk_gate.py")
t = p.read_text(encoding="utf-8")


def rep(old, new):
    global t
    assert old in t, old[:100]
    t = t.replace(old, new)


rep('''LABELS = {"risk_reward": "Reward : risk", "per_trade_risk": "Risk per trade (advisory)",
          "daily_loss_remaining": "Daily loss left (advisory)", "last_entry_time": "Last entry time",''',
    '''LABELS = {"risk_reward": "Reward : risk", "last_entry_time": "Last entry time",''')
rep('''They live on only as OPTIONAL ADVISORY personal guardrails (config/guardrails.yaml, orchestrator/guardrails.py),
which warn and never block.''', '''They live on only as OPTIONAL ADVISORY personal guardrails (config/guardrails.yaml, orchestrator/guardrails.py),
which warn and never block. T-400 (8 Oct 2026): the per-trade and daily rupee helpers are deleted with the old test
values; the per-trade figure is the computed 1R and the daily one the computed daily budget (orchestrator/risk_budget.py,
orchestrator/daily_budget.py). Their names stay in REMOVED_CHECKS so an old config cannot revive them.''')
start = t.index("def _lot_risk(subject: dict, name: str, gate: dict) -> float | dict:")
end = t.index("def _risk_reward(subject, context, config, gate):")
t = t[:start] + t[end:]
start = t.index("# ── D-006: personal limits. NOT gate checks (REMOVED_CHECKS); kept as helpers")
end = t.index("def _eval_time(subject: dict, context: dict, name: str)")
t = t[:start] + t[end:]
rep('''          "historical_expectancy": _historical_expectancy,
          # D-006 advisory helpers for the personal-trades levels display; never run by evaluate() (REMOVED_CHECKS)
          "per_trade_risk": _per_trade_risk, "daily_loss_remaining": _daily_loss_remaining}''',
    '''          "historical_expectancy": _historical_expectancy}''')
p.write_text(t, encoding="utf-8")
print("ok")
