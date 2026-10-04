# Release: single repository, AI moved to AIAD, analysis machine (develop → main)

## Summary
- **One repository.** MIA and AIAD are normal folders of MarketMind (no submodules). Fresh installs clone the
  suite to `/opt/marketmind`; `/opt/mia` and `/opt/aiad` point into it. Existing installs switch with
  `scripts/migrate-to-monorepo.sh` (data moved, automatic rollback).
- **AI out of MIA.** MIA runs no models: news summaries, holding commentary, finance and decision explanations
  and evidence search come from AIAD. AIAD gained `text/generate`, a knowledge store + API (moved from MIA's
  RAG, with point-in-time search), a Knowledge tab, evidence intake from the Orchestrator (timer) and the daily
  Liquide comparison (timer). MIA keeps working when AIAD is down.
- **Signal traceability.** Every WATCH/ARMED/ALERT decision gets an advisory AIAD analysis stored in
  `ai_validations` (SUPPORTED / CONTRADICTED / INCONCLUSIVE / UNAVAILABLE / ERROR with failure codes).
- **Session control page** in MIA (`/session`): every operator action (Zerodha login, health, SHADOW and
  forwarding check, recorder, notes, Liquide screenshots with receive time), each with a warning tooltip.
- **Analysis machine (RTX 5070 Ti).** Qwen3 14B preferred locally; opt-in Claude/Codex CLIs in a configurable
  order — a provider at its usage limit is skipped; local Qwen can shadow cloud answers so the switch to
  local-only is measured (`marketmind ai compare`). See `docs/RTX5070TI_SETUP.md`.
- **One board** for MIA + AIAD (`docs/BOARD.md`), old boards archived; small exact tickets for Codex in
  `docs/handoffs/CODEX.md`.
- Fixes: `/api/orchestrator/paper-trades` HTTP 500; AIAD router now honours the machine's preferred model.

## Safety
No order placement anywhere (searched); AI is advisory, validated against trade instructions/advice/
predictions, and never changes decisions. Telegram forwarding stays OFF; trading mode SHADOW. Cloud
providers are off unless a machine opts in, and only receive credential-free evidence.

## Tests
AIAD 617 passed · Orchestrator 221 passed · Athena 275 passed (4 long-standing failures, ticket T-110) ·
MIA web client production build passes · AIAD web type-check clean.

## Not yet verified
- A fresh install on a new machine (T-109 / T-120) and the migration script on an installed machine (T-108).
- Session control page and AIAD Knowledge tab on a running deployment (built and unit-tested only).
- The Claude/Codex CLI flags against the installed CLI versions — run `marketmind ai check` after logging in.

## Deploy
- RTX 5070 Ti machine: `docs/RTX5070TI_SETUP.md`.
- This machine (after Monday's close): `sudo bash scripts/migrate-to-monorepo.sh`, then `marketmind update`,
  then `ai-router knowledge import-sqlite` for MIA's existing knowledge (board T-108).

🤖 Generated with [Claude Code](https://claude.com/claude-code)
