# Product review brief — MarketMind / MIA (requested by the user, 5 Oct 2026 ~17:35 IST)

Ticket: T-232 on `docs/BOARD.md`. Requirements: R-076 … R-081. This brief is for the independent review the user
asked for after the first live SHADOW session. It is a review, not a build task: findings go on the board; code
changes follow only after the gates below.

## Governance (user decision, binding)
- **PMO go-ahead is mandatory** before any finding is turned into work. **The architect's decision is final.**
- Every feature must have a recorded reason (requirement id + why) before it is built; no role deviates from its
  responsibility. Roles for this review: Lead Architect, Senior PM / PMO, Lead Tester, Performance Tester,
  UI/UX Reviewer, Trading-domain researcher.
- Each trading-related decision must cite what practising traders / financial advisers do (deep online research,
  primary or reputable sources, links recorded). AI may explain evidence; it never approves trades.
- Safety rules in `CLAUDE.md` / `AGENTS.md` / `SKILL.md` stay in force (no orders, no credential exposure, Telegram
  off, decision support only).

## Priority order (user)
1. **Core robustness first:** stable, self-healing, self-reliant services; all logs kept for post-market analysis.
2. Then UI/UX: one system the user can keep open without jumping between pages; nothing jumps or reshuffles.
3. Then accuracy / strategy work.

## Review tracks and what to produce
| Track | Scope | Output |
|---|---|---|
| Architecture (Lead Architect) | service boundaries, data flow, single live machine (R-075), failure modes, self-healing, log retention, config/versioning, the T-225 backtest gate and T-229 monitor design | decisions (final), risks, target architecture, what to remove |
| Product (Senior PM / PMO) | every feature vs a reason; roles and responsibilities; scope cuts; acceptance criteria; go / no-go per item | go-ahead list, rejected list, roadmap |
| Functional + black-box (Lead Tester) | every page and API as a user: Orchestrator, Athena dashboard, Personal trades, Session control, Batch, Settings, Tailscale access | test cases, pass/fail, defects with steps |
| Acceptance | the user's stated needs R-061 … R-081 against what is deployed | accepted / not accepted per requirement |
| Performance | page load, poll cost, chart cost, API latency under a live session, restart and recovery times, batch duration, DB growth | measurements, budgets, bottlenecks |
| UI/UX | information hierarchy, stability (no jumping), chart size and interaction, phone layout, trading-terminal conventions (latest/active on top, expired leave the list) | redesign proposal with wireframes |
| Trading domain | today's trades (below), stop/target/trail rules, risk limits, idea families, approval flow | findings with sources |

## Evidence to start from
- `evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md` — aggregate study of the live session (8 findings).
- `evidence/feedback/2026-10-05/session-notes.md` — the user's handwritten feedback, transcribed.
- `evidence/testing/2026-10-05/00-SUMMARY.md` — the pre-open test committee (10 areas).
- `docs/designs/T-225-backtest-gate.md`, `docs/designs/T-229-monitoring-focus.md`, `docs/BOARD.md`.
- Personal-trade detail (quantities, prices, P&L) is NOT in the repo by design. The trade analysis (R-080) must be
  run on the live machine from its study folder, and only conclusions without account figures are committed —
  unless the user decides otherwise.

## Specific issues the user raised (5 Oct evening) — must be covered
1. Charts on items pending approval are too small, and they zoom in/out when the page is scrolled over them (T-233).
2. One application: the user should not have to switch between Athena, Orchestrator and other pages to check
   anything (UI architecture discussion).
3. Latest / active trades on top; expired trades leave the list — follow trading-terminal conventions.
4. The index plan card shows "CE not named (rerun replay)" / "PE not named" and is marked TEST with Approve/Reject
   although it is "a watch, not an entry" (T-234).
5. Things kept jumping between boards during the session (T-229 addresses the Orchestrator page; verify, and review
   the Athena dashboard the same way).
6. Analyse today's trades: what went wrong, what to avoid, how to improve (T-235).

## Reporting
All findings on `docs/BOARD.md` as review flags / tickets with severity, evidence path and the owning role; a
summary in `docs/reviews/PRODUCT-REVIEW-2026-10.md`. Nothing is built from the review until PMO go-ahead is recorded
on the board.
