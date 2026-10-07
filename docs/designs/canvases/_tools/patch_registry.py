from pathlib import Path
import re
p = Path(r"C:\DONOTDELETE\MarketMind\mia\config\settings_registry.yaml")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


start = t.index("- id: limits.per_trade_loss\n")
end = t.index("- id: limits.max_trades_per_day\n")
NEW_ROWS = '''- id: limits.risk_pct
  group: limits
  source:
    kind: yaml
    file: mia/config/risk_budget.yaml
    path: risk_budget.risk_pct
  default: 2.0
  label: 'Risk per trade (1R as a percent of the capital base)'
  meaning: '1R = this percent x the capital base (Kite start-of-day cash, frozen for the day). It sizes nothing by itself: it is shown on every card as "lots that fit", always as "your setting: X (recommended 0.5-1 %, sources L2 L3 L5 L7)". Never clamped; there is no rupee ceiling (T-400, 8 Oct 2026: the old per-trade test value is removed).'
  unit: percent
  range: '> 0 (recommended 0.5-1, docs/designs/T-400-risk-and-sizing.md section 8)'
  risk_class: DISPLAY
  status: DECISION_PENDING
  enforcement: ADVISORY
  enforcement_evidence: 'ADVISORY by design (D-006): read by orchestrator/risk_budget.py for the displayed 1R and sizing only; no gate, approval or order path reads it.'
  decided_by: USER
  how_to_change: 'Changes are checked and logged: ask your developer or assistant to make the change.'
  note: 'Your setting 2 percent (R-100, 6 Oct 2026); the panel recommends 0.5-1 percent (design open question 1).'
  glance: one_r
- id: limits.daily_limit_r
  group: limits
  source:
    kind: yaml
    file: mia/config/risk_budget.yaml
    path: risk_budget.daily_limit_r
  default: 3
  label: 'Daily loss budget (in R)'
  meaning: 'Daily budget = this many 1R. Used = realised net loss today (after actual charges, partial exits included) + the open risk of each open leg from its average entry to its current stop with all charges (review M1). Information only: DAILY_BUDGET_LOW when less than 1R is left, DAILY_BUDGET_USED when the realised net loss reaches it; nothing is blocked (D-006, R-100). Also shown as a percent of the base beside the practitioner 1 % (L13).'
  unit: R
  range: '> 0 (recommended 2-3, practitioner convention only)'
  risk_class: DISPLAY
  status: DECISION_PENDING
  enforcement: ADVISORY
  enforcement_evidence: 'ADVISORY by design (D-006): orchestrator/daily_budget.py (display) and the Tracker alerts DAILY_BUDGET_LOW / DAILY_BUDGET_USED (information only); never blocks.'
  decided_by: USER
  how_to_change: 'Changes are checked and logged: ask your developer or assistant to make the change.'
  note: 'T-400 (8 Oct 2026): replaces the old daily rupee test value, which is removed.'
  glance: daily_budget
- id: limits.capital_base
  group: limits
  source:
    kind: yaml
    file: mia/config/risk_budget.yaml
    path: risk_budget.equity
  default:
    source_url: http://127.0.0.1:8000/broker/kite/margins
    timeout_seconds: 3
    trading_capital_cap_rupees: 300000
    collateral_in_opening_balance: UNVERIFIED
  label: 'Capital base (Kite start-of-day cash)'
  meaning: 'The 1R base: Kite opening_balance at the first successful read of the day at or after the pre-open, frozen for the day, read through Athena''s read-only margins route (loopback; refused from the LAN and phones). Until the live machine shows whether opening_balance includes pledged collateral, base = opening_balance - collateral (review M8). Your optional trading_capital_cap_rupees caps it (the lower wins, never the higher).'
  unit: block
  range: 'source_url loopback only; cap > 0 or absent; collateral_in_opening_balance UNVERIFIED | INCLUDED | EXCLUDED'
  risk_class: DISPLAY
  status: DECISION_PENDING
  enforcement: ADVISORY
  enforcement_evidence: 'orchestrator/capital_snapshot.py and risk_budget.py: display only; no gate reads it.'
  decided_by: USER
  how_to_change: 'Changes are checked and logged: ask your developer or assistant to make the change.'
  note: 'Open question 2 (cap) and the M8 live-machine check (collateral relation) are pending.'
  glance: capital_base
'''
t = t[:start] + NEW_ROWS + t[end:]

# limits.risk_budget block row
start = t.index("- id: limits.risk_budget\n")
end = t.index("- id: rules.option_guide_model\n")
t = t[:start] + '''- id: limits.risk_budget
  group: limits
  source:
    kind: yaml
    file: mia/config/risk_budget.yaml
    path: risk_budget
  default:
    confirmed_by_user: true
    risk_pct: 2.0
    daily_limit_r: 3
    max_capital_per_trade_pct: 4
    allowance:
      include_costs: true
      include_slippage: true
    expectancy:
      wilson_z: 1.96
      kelly_fraction: 0.25
  label: Capital-based risk budget and sizing (T-400)
  meaning: 'Computed, displayed sizing only (T-323, T-400). 1R = risk_pct x the capital base (Kite start-of-day cash); the daily budget = daily_limit_r x 1R; lots that fit = the minimum of risk (1R available), cash (Kite live cash, option buying) and your capital cap, and UNAVAILABLE when any of them is unknown (review M3). There is no rupee ceiling. Recommended ranges with their sources are in the recommended block; your values are shown as "your setting: X (recommended Y-Z)" and never clamped. stop_check: the 1 x ATR convention and the setup timeframe per card family (review M2). exposure: the correlation window.'
  unit: block
  range: risk_pct > 0; daily_limit_r > 0; max_capital_per_trade_pct > 0
  risk_class: SAFETY_LIMIT
  status: DECISION_PENDING
  enforcement: ADVISORY
  enforcement_evidence: 'Computed sizing display only (orchestrator/api.py: "computed sizing display, no enforcement").'
  decided_by: USER
  how_to_change: 'Changes are checked and logged: ask your developer or assistant to make the change.'
  note: Design T-400 (8 Oct 2026) with the independent review; information only, no enforcement change.
- id: limits.broker_rules
  group: limits
  source:
    kind: yaml
    file: mia/config/broker_rules.yaml
    path: zerodha
  default:
    verified_on: '2026-10-08'
    mis_square_off_ist:
      fo: '15:26'
      cas_stocks: '15:12'
      non_cas_stocks: '15:25'
    auto_square_off_charge:
      rupees_per_order: 50
      gst_pct: 18
  label: Zerodha intraday square-off times and charge (broker facts)
  meaning: 'Dated broker facts from Zerodha support pages (sources in the file): the MIS auto square-off times and the charge per squared-off order. Shown on option cards and in the plan-exit alerts for MIS positions only; nothing is placed or squared off by MarketMind.'
  unit: block
  range: HH:MM IST; rupees and percent
  risk_class: DISPLAY
  status: VALIDATED
  enforcement: ADVISORY
  enforcement_evidence: 'orchestrator/option_guide.time_facts and the Tracker PLAN_EXIT_* alerts (information only).'
  decided_by: ARCHITECT
  how_to_change: 'Re-check the Zerodha pages and bump verified_on when Zerodha changes them.'
  note: T-400.7 (8 Oct 2026).
''' + t[end:]

rep('''    max_drawdown_rupees: 7500
''', '''    max_drawdown_daily_budgets: 3
''')
p.write_text(t, encoding="utf-8")
print("ok")
