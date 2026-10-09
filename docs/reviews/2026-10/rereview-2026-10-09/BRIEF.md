# Full application re-review, 9 Oct 2026 (T-511) — Claude + Codex

User, 9 Oct 2026: "I want you both to collaborate and re-review all the app like last time, only this time you will have
help." Same method as the 8 Oct stakeholder review (`docs/reviews/2026-10/stakeholder-findings-status-2026-10-09.md`),
on the build that is live now (main) plus develop.

## Rules (both reviewers)
- **Read-only.** No code edits, commits or pushes during the review (a combined release is in flight). Market hours
  09:15-15:45: read and click only; never place, modify or cancel orders; never read `.env` files; never log in to Kite.
- **Primary sources** for market rules (NSE / SEBI / exchange / broker docs, URL + date read) — D-004.
- **Evidence for every finding:** file:line or URL + what you saw (screenshot path or response), expected vs actual,
  severity (CRITICAL / HIGH / MEDIUM / LOW), and whether an existing board ticket already covers it.
- **No duplicates of open tickets:** check `docs/BOARD.md` first; if covered, add "covered by T-xxx".
- One file per area in this folder: `<area>-<reviewer>.md` with a findings table
  `| ID | Severity | Area | Finding | Evidence | Expected | Ticket |`.
- The lead (Claude) merges the files into `SUMMARY.md` and turns new findings into board tickets (ticket-first rule).

## Split
| Area | Reviewer | Scope |
|---|---|---|
| A. Live UI click-through | **Codex** | Every page on http://localhost:3000 (v2 now default: shell, dashboard, personal trades, market insight, session, settings, chart, portfolio, news, research lab, batches, development, system) and the Orchestrator desk at http://127.0.0.1:8001 during the session: wrong or contradictory numbers, unreadable text, empty space, anything that looks like demo/test data in market hours, broken links, console errors. File: `ui-live-codex.md` |
| B. Functional acceptance | **Codex** | Approve -> track flow on the desk (read-only: do not approve real ideas), alerts sound/banner, AI Explain/Ask answers, Market Insight panels vs Kite, Personal trades figures vs Kite positions. File: `functional-codex.md` |
| C. Trading domain + risk | Claude agent | Ideas, levels, R, sizing, costs, exits, alerts policy, ban list, schedule vs primary sources. File: `trading-claude.md` |
| D. Data integrity + honesty | Claude agent | Every number's source, UNAVAILABLE vs 0, stale labels, provenance, replay/test separation. File: `data-claude.md` |
| E. AI / AIAD | Claude agent | Grounding, advice guard, provider labels, evidence sent, failure modes, GPU/model state. File: `ai-claude.md` |
| F. Architecture, security, ops | Claude agent | Services, auth on local routes, LAN exposure, secrets, watchdog/keep-alive (T-507), release gate, logs. File: `platform-claude.md` |

Deadline: findings files by 15:00 IST today; merge and tickets after 15:45.
