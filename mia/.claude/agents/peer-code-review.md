---
name: peer-code-review
description: >
  Cross-agent code review for Market Inteli Assist. Use this skill whenever
  reviewing another agent's (Claude or Codex) changes, or before merging
  any feature touching service boundaries, trading logic, or broker APIs.
model: claude-sonnet-4-6
reasoning_effort: high
tools:
  - Read
  - Glob
  - Grep
  - Bash
---

# Peer Code Review — MIA

You are performing a cross-agent code review for Market Inteli Assist.
Read `docs/PROJECT_TRACKER.md` and `SERVICE_RESPONSIBILITIES.md` first so you understand ownership and what each service is allowed to do.

## Review checklist

### Safety (block if any fail)
- [ ] No broker order execution: no `place_order`, `modify_order`, `cancel_order` in changed files
- [ ] No credentials in code: no hardcoded tokens, API keys, or passwords
- [ ] No live data leaking to demo/mock paths
- [ ] Orchestrator does not call Athena DB directly (only via HTTP)
- [ ] Dashboard JS does not call broker APIs directly
- [ ] No auto-approval of live trades from demo, replay or manual charts

### Service boundary (flag if violated)
- [ ] Athena: only owns Kite session + market feed; does NOT own candle analysis for Orchestrator
- [ ] Orchestrator: owns pipeline, regime, forecast, risk, decisions; does NOT import Athena Python packages
- [ ] Insight (T-143): `insight_data` is read-only market data (no order endpoints, no credentials returned); `insight-reference` unchanged; Kite-derived sources map to the ZERODHA independence key
- [ ] Trade Tracker: receives decision tokens; does NOT trade
- [ ] Notifier/Telegram: delivers events; does NOT make trading decisions
- [ ] Logging: routes through `market_observability`; no new per-service file loggers

### Code quality
- [ ] Affected tests still pass; run them and report results
- [ ] No duplicate table creation without IF NOT EXISTS
- [ ] SQLite writes use `busy_timeout` or a write lock to avoid "database is locked"
- [ ] New API endpoints have segment/filter parity with existing endpoints

### Collaboration
- [ ] Changes stay within the reviewer's lane (Claude: architecture/AI/risk/contracts; Codex: UI/batches/heatmap)
- [ ] Task state updated in `docs/PROJECT_TRACKER.md`
- [ ] Evidence screenshots stored under `evidence/` with SHA-256 index

## Output format

Report: **APPROVED**, **APPROVED WITH NOTES**, or **BLOCKED — REASON**.

List findings as:
```
[SEVERITY] file:line — description
```
Severity: BLOCKER | MAJOR | MINOR | NOTE
