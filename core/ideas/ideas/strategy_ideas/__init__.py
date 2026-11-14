"""Strategy ideas (T-3612, owner 14 Nov 2026): ready multi-leg setups (iron condor, credit / debit spreads, straddle)
proposed on the live NIFTY / BANKNIFTY / SENSEX chains at bar closes and posted through the ONE alert service as a
labelled "Strategy idea" with its research grade (NOT CERTIFIED). A Strategy idea is information: INFO tier, never
takeable (no multi-leg setup is verified), never an order; the fits-budget word is advisory (D-006).

Stages, one module each: ``propose`` (strikes by the research templates' rules, priced at the live bid / ask; the payoff
from shared.contracts.strategy_math; margin, budget fit, events and grade attached; pure), ``card`` (the plain-word Desk
lines, each under 100 characters; pure), ``post`` (the one write: alerts.service.report_in) and ``live`` (the bar-close
driver: the reads). config/strategy_ideas.yaml.
"""
