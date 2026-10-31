# T-340 Trade coach

User request (6 Oct 2026): each trade should say what to look at, which values matter, how to read them, before taking it and
while tracking it; a hover or similar feature; train the newbie, useful to the pro. **Education, not advice**: it never approves,
blocks, ranks or recommends a trade, and carries no accuracy or performance claim.

## Stages

| Stage | When | Source of the stage |
|---|---|---|
| WATCHING | pick is WATCHING / NEAR trigger | `pick.status` |
| READY_TO_DECIDE | approval card; pick TRIGGERED | approval kind; `pick.status` |
| ENTERED | open position; pick ACTIVE | `position` without warning; `pick.status` |
| EXITING | T1/T2/T3 hit, verdict BOOK/EXIT, early-exit warning active | `verdict.action`, `early_exit.active`, `pick.status` |
| CLOSED | position closing; pick STOP/INVALID/EXPIRED/CAP | `closing`, `pick.status` |

Each stage has 4 to 6 ordered "look at" fields (`coach-content.json` `stages.<STAGE>.look_at`, optional `by_kind` override).
Every field has: label, why it matters, what good looks like, when to be careful, what to do if it is bad. Plain language, no promises.

## UI

- **Info affordance** on every field label or line the card has: a small "i" mark, hover on desktop, tap on phone, focus / Enter on
  keyboard, Esc closes. One shared `role="tooltip"` panel, `aria-describedby` set on the open trigger, no focus trap. A click on a
  coach field never toggles the host row.
- **Per-card strip**: `Look at (N)` (opens the ordered list with the reason for each), `Before you take it` (approval cards),
  `Tracking guide` (positions), and the "Next step" line (Learn mode only).
- **Learn mode** (header button, default ON, remembered in `localStorage` key `mia.coach.learn`, a UI preference only): numbered
  badges (1..N, the priority order) on the card's own values, a pulse ring on item 1 (off under `prefers-reduced-motion`), and
  the Next step line. OFF keeps only the info marks. Badges are CSS pseudo-elements drawn outside the box: no layout shift.
- **Before you take it** (information only): live PASS / WARN / UNKNOWN from the card's own values: reward:risk vs the configured
  minimum (plus break-even win rate 1/(1+RR)), one-lot risk vs the per-trade limit, quote verdict, backtest evidence present,
  opening quiet window, last entry time, F&O ban (these three from the risk gate checks on the card), at least one lot fits.
  A missing value is UNKNOWN, never PASS. It has no action button and does not touch Approve.

## Implementation

- `coach.js` (window.MIA_COACH: `attach(element, {kind, item, stage?, levels?, limits?})`, `decorate()`, `setLearn()`), `coach.css`,
  `coach-content.json` (version, ids, editable). Served by the Orchestrator and proxied through :3000.
- Patch in place: attributes and one strip per card; never reorders or re-renders rows; `textContent` only; no polling (a
  MutationObserver on the pick row's class re-evaluates the stage). The only network call is one GET of its own content file; if it
  fails the coach stays out of the way.
- Host hooks (three guarded one-liners): approval card body and position detail in `ideas-view.js`, pick detail in `picks-panel.js`.
- Not done here: cards in other panels (scanner, observed) and a content editor; add a finder in `coach.js` FINDERS to cover one.

## Tests

`core/tests/test_coach.js` (checklist: all good, each single failure, unknown is not PASS; content ids all referenced and all references
exist; no promise words; coach.js safety), `core/orchestrator/tests/test_t340_coach.py` (wiring), `tests/e2e/coach-ui.cjs` (headless
Chromium 1366x768 and 390x844: hover, tap, keyboard, Esc, Learn persistence, no layout shift, checklist, tracking guide, picks).
Screenshots: `evidence/private/ui-review/coach/`.
