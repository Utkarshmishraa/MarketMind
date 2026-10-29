# UI rethink — owner findings 28 Oct 2026 (generic, apply across the whole app)

Owner, 28 Oct evening: users take a trade the moment it lands on the Desk; they cannot tell "take" from "watch". Lanes stay
open and push content down; Charts is cramped on small screens; the side menus take space; cards stretch; "My day net" is
wrong. Every item below is a rule for the whole app, not one page.

## A. Take vs watch (Desk) — design decision
1. **One action lane only: "Ready to take".** A card is there only if every check passes: risk gate, backtest not
   negative, liquidity, entry triggered, inside the entry window. (Superseded for the backtest by D-011, owner 29 Oct 2026: the backtest is
   advisory, shown on every card, never a block of Ready to take.) It shows a plain "Why take" line (the passing checks)
   and the size and rupees at risk for 1 lot.
2. **Everything else is "Watch only".** The card says "Watch only — do not trade" with its one blocking reason
   ("entry not triggered: wait for 121.68", "backtest loses", "spread too wide"). It has no buy wording and no Approve.
3. **A new card is never an instruction.** New cards arrive in Watch only with a "new" mark. A card moves to Ready to take
   only when it qualifies, with its own sound and a short "Ready since HH:MM" line.
4. **Monitored or watched ideas show a paper result:** "if bought at the trigger: +₹X / lot (paper)", plus the distance
   to entry, stop and T1. They are labelled paper, never mixed with real P&L.

## B. Layout rules (every page)
5. **Lanes and sections fold.** Every lane header folds and opens. My trades and the Option/Stock sections remember their
   state per viewer. A folded lane shows its count and its newest time.
6. **Cards are as tall as their content.** No `height: 100%` or stretch in grids; the grid uses `align-items: start`, or
   masonry columns. Cards sit next to each other with no gaps, and on wide screens the user can reorder them by drag
   (order saved per viewer).
7. **Right rail (alerts) can close.** It collapses to a small alerts button with a count. The page gets the width back,
   and the choice is remembered.
8. **Index strip moves out of the rail.** NIFTY, BANK NIFTY, FIN NIFTY, MIDCAP and VIX go in one thin scrolling strip
   just below the header, on every page. The rail is then alerts only.
9. **Left menu is compact.** Icons plus short labels; long descriptions only on hover or "?". Important info is never
   pushed below the fold on phones.
10. **Charts gets the space.** On phones, one chart fills the width. Reasons and notes fold under the chart. Changing
    the timeframe and scrolling the chart never breaks the page (the chart owns its scroll and touch area; the page
    scrolls outside it).

## C. Numbers are current and match the account
11. **"My day net" must equal** the broker's day result: realised plus unrealised minus charges, for today's IST session,
    the same figure on Dashboard, Trades and Desk. Every figure on screen carries its source and as-of time; a stale
    figure says so.

## Tickets
- A1–A4 Desk take vs watch: Claude designs the lane rules (server verdict), Codex builds the UI.
- B5–B10 layout rules across all pages: Codex.
- C11 My day net: Claude (data).
