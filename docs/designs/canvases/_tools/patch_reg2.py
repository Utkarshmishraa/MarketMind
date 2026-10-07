from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\config\settings_registry.yaml")
t = p.read_text(encoding="utf-8")
start = t.index("- id: alerts.personal_stop_near\n")
end = t.index("- id: alerts.personal_quote_age\n")
t = t[:start] + '''- id: alerts.personal_plan_exit
  group: alerts
  source:
    kind: env
    name: PERSONAL_PLAN_EXIT_ALERTS
    service: tracker
  default: 'true'
  label: Plan-exit alerts for your positions
  meaning: 'T-400 (D-001): PLAN_EXIT_NEAR (action) time_stop.minutes_before the plan exit and PLAN_EXIT_REACHED (critical) at the plan exit while a leg is open; the Zerodha MIS square-off time is named for MIS positions only. STOP_NEAR is now one ATR of the setup timeframe from the underlying invalidation (the old percent-of-risk setting PERSONAL_STOP_NEAR_PCT_OF_RISK is removed).'
  unit: yes/no
  range: true | false
  risk_class: SAFETY_LIMIT
  status: NOT_APPLICABLE
  enforcement: ADVISORY
  enforcement_evidence: Raises alerts only (trade_tracker/personal_trades.py _time_check); never blocks or places anything.
  decided_by: ARCHITECT
  how_to_change: 'Service environment on the machine (set by the installer); ask Claude: changes are logged and need a restart outside market hours.'
''' + t[end:]
old = '''  label: Daily-limit information alert
  meaning: Raise one information alert when your day's realised loss reaches the daily limit (blocks nothing).'''
new = '''  label: Daily-budget alerts
  meaning: 'T-400: DAILY_BUDGET_LOW (action) once a day when less than 1R of the computed daily budget is left (open risk included) and DAILY_BUDGET_USED (critical) once a day when the realised net loss reaches it. Information only; blocks nothing.'
'''.rstrip("\n")
assert old in t
t = t.replace(old, new)
t = t.replace("enforcement_evidence: Raises an alert only (PERSONAL_DAILY_LIMIT_ALERT); never blocks a trade.",
              "enforcement_evidence: Raises alerts only (PERSONAL_DAILY_LIMIT_ALERT, trade_tracker/personal_trades.py _daily_budget_check); never blocks a trade.")
p.write_text(t, encoding="utf-8", newline="\n")
print("ok")
