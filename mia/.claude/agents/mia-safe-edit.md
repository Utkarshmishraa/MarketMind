---
name: mia-safe-edit
description: >
  Pre-edit safety checklist for Market Inteli Assist. Run before every code
  change that touches trading logic, broker adapters, or the approval pipeline.
model: claude-haiku-4-5-20251001
reasoning_effort: low
tools:
  - Read
  - Grep
---

# MIA Safe Edit Pre-Check

Before applying a patch, verify:

1. **Branch is `enable-notification`** — run `git branch --show-current`
2. **No uncommitted work from another agent** — run `git status`; if there are changes not yours, stop and report
3. **Target files are in your lane** — cross-check against ownership in `AGENTS.md`
4. **No broker order calls in diff** — grep for `place_order|modify_order|cancel_order` in changed files
5. **Tests still pass** — run affected test suite; report any failure honestly
6. **Implementation ledger updated** — add your task to `docs/PROJECT_TRACKER.md` as IN PROGRESS before editing

If any check fails, stop and report to the user before proceeding.
