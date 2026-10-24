# MarketMind — instructions for every coding agent

The rules live in one place: read `CLAUDE.md` (who does what, branches, non-negotiable rules, workflow), then
`docs/COMMANDS.md` (the one verified command list, with its Known problems). Codex: your brief is
`docs/CODEX_PROMPT.md` (minor fixes only).

## Non-negotiable rules (short form; full list in `CLAUDE.md`)

- Never read secrets, call broker mutation APIs, place/modify/cancel orders, log in to Kite on a dev machine, or discard
  another agent's work.
- Ownership is `docs/architecture/owners.yaml`: one owner per domain (one engine, one rule).
- Market rules need a primary-source citation (SEBI, NSE, BSE, Kite / Zerodha docs, RBI) with URL, title and retrieved
  date before they are VALIDATED; no assumptions.
- The guards in `tests/ops/architecture` must never be weakened to pass: move the code to its owner, or add a reasoned,
  ticketed exception that the owner reviews.
