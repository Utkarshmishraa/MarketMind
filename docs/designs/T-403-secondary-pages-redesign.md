# T-403: Secondary pages (System links, Batch jobs, Development, Audit, Ledger maintenance, F&O, Signals, Analysis, Chat, UX designs)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/secondary-pages/` (one artboard per page). DEMO data. These pages live under
**More → System** in the shell (T-394), except the four retired routes.

## 0. Summary

1. **System links** becomes the one health view (with the shell strip), replacing five health displays. Over the LAN
   it shows gateway-reachable links or "this PC only", never `127.0.0.1`.
2. **Batch jobs** lists incidents first, then a job list and job detail. The ban-list loader moves to Session and
   checks. The page states "counts are not win rates or verified accuracy".
3. **Development** stays a read-only view of `docs/BOARD.md`. Its counts come from `board_summary.py` (fixes F7-04),
   and the handoff path is corrected.
4. **Audit** gets a real page: the decision audit trail with gate verdicts and code/config stamps (from the
   Orchestrator Operations tab), plus release readiness. **Ledger maintenance** gets a real page: the personal ledger
   health (reconcile, legs without a stop, capture gaps, charges model). Neither page corrects anything automatically.
5. **F&O, Signals and Analysis** have no page today; each redirects with a "This page moved" note (to Market insight,
   the desk's Observed lane, and Live chart). **Chat** redirects to AIAD on this PC and explains why on a phone.
   **UX designs** keeps the review flow with status as a shape plus a word.

## 1. Problem, with evidence

| Page | Problem | Evidence |
|---|---|---|
| System links | hard-coded `127.0.0.1` links broken on a phone; stale descriptions; no hidden-tab pause | `system_controller.py:52-75`; inventory |
| Batch jobs | says "read-only" but hosts the ban-list POST; 404 when the development flag is off | inventory |
| Development | counts differ from BOARD.md; handoff path `D:\Projects\MarketMind` | `11a-committee-status-ui.md:37`; inventory |
| Audit, Ledger | redirect to Settings; unused client functions | inventory |
| F&O, Signals, Analysis | no page.jsx (likely 404) but still named | inventory |
| Chat | dead-ends on a phone (AIAD binds to loopback) | `17-ui-audit-athena.md:18` |
| UX designs | works; keep, align to tokens | T-390 |

## 2. Layouts (one line each)

- **System links:** filter chips (All / Needs attention / MIA) → cards (status word, name, latency, purpose, checked time, reachability).
- **Batch jobs:** warning banner → job list (left) → job detail (right) with JSON collapsed.
- **Development:** stage chips → ticket cards ("reported", not verified).
- **Audit:** decision table (time, decision, gate verdicts, reasons, code · config) + release readiness.
- **Ledger maintenance:** check table (check, result, action link). Actions run on this PC only, outside market hours.
- **Moved routes:** one card with the reason and the destination.
- **UX designs:** design cards with Open canvas, Approve, Request changes; read-only on the phone.

## 3. Data, performance, phone

The polls are unchanged (30 s) but **paused while hidden** (System links had no pause). The phone shows every page
read-only with no write control rendered, and the moved-route notes work on every device.

## 4. Teaching

"why?" on each status word (UP / DEGRADED / DOWN definitions, the GREEN / AMBER job rule). The audit glossary covers
code_commit, config_id and REPLAYED_INTO_LIVE.

## 5. Mapping (nothing dropped)

| Today | New place |
|---|---|
| `/system` cards and "Check again" | System links (kept; LAN-aware links) |
| `/batches` incidents, ban-list panel, job tickets, detail, runs | Batch jobs (ban list → Session and checks) |
| `/development` toolbar, stages, kanban, dialog | Development (kept, corrected counts and path) |
| `/audit` redirect | Audit page (decision audit trail + release readiness, moved from Orchestrator Operations) |
| `/ledger-maintenance` redirect | Ledger maintenance page (ledger health) |
| `/fno`, `/signals`, `/analysis` boundary files | moved-route notes + redirects |
| `/chat` redirect | AIAD on this PC; explanatory note on a phone |
| `/ux-designs` | UX designs (kept) |
| `/insight` embedded original | System links → "Insight original (comparison)" |

## 6. Trader's checklist

These are back-office pages and carry no trading decision. Every status shows its word and the time it was checked,
with no certainty claims. The audit trail and ledger pages show differences rather than correcting them.

## 7. Open questions (5)

1. Should the Audit page also list the overrides (written-reason approvals) with their reasons?
2. Should Ledger maintenance offer any repair actions, or stay read-only?
3. Remove the F&O, Signals and Analysis routes entirely after one release of redirects?
4. Keep Development visible in the app at all, or only in the repo?
5. Should System links show AIAD and Ollama on the live PC only?

## 8. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-403.1 | System links LAN-aware and hidden-pause | `SystemLinks.jsx`, `system_controller.py` | no 127.0.0.1 link over the LAN | e2e |
| T-403.2 | Batch jobs: move the ban list out; "read-only" made true | `BatchWorkspace.jsx` | no write on this page | vitest |
| T-403.3 | Development counts from board_summary; path fix *Codex* | `DevelopmentBoard.jsx`, `development_controller.py` | counts match `board_summary.py --check` | pytest |
| T-403.4 | Audit page | new `app/audit/page.jsx`; Orchestrator audit read | trail with stamps | vitest |
| T-403.5 | Ledger maintenance page | new `app/ledger-maintenance/page.jsx`; Tracker reads | no automatic correction | vitest |
| T-403.6 | Moved-route notes + redirects *Codex* | `app/fno`, `app/signals`, `app/analysis`, `app/chat` | each lands on its destination | vitest |
