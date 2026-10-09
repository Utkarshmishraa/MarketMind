# Post-session committee review, 9 Oct 2026 (T-551)

Why: the client's feedback after the live demo was: "none of the targets were better suggestion or idea", "too laggy", "UI is not dynamic, lots of refinement needed", "no single NIFTY CE buy while the market went up, then sideways", and "single page, everything visible, no wasted space" (T-552).

Committee: four specialist reviews, all read-only, with evidence in the area files.
- A: signals and ideas (quant)
- B: performance
- C: UI dynamism
- D: status audit

## What the committee found

### Ideas and targets (A-signals-and-ideas.md)
1. **The signal engine used the wrong previous close all day.** It took 7 Oct's close instead of 8 Oct's for 203 of 215 symbols (NIFTY 22,603 vs 22,232), because the first tick arrived pre-open at 08:46.
   - Effects: 19 put signals vs 3 call signals on a rally day, the scanner showing 133 falling vs 53 rising, and NIFTY tagged as a gap-down.
   - Ticket: **T-556, P0.**
2. **No NIFTY CE was possible today under any existing rule.**
   - It was an inside day: the high of 22,580.75 missed the 22,599 previous-day-high trigger by 18 points.
   - The signal engine's trend filter blocked longs all session (15-minute EMA200 above price, 1-hour RSI below 50 until 14:15).
   - Inside days that still move a full ATR happen in about 1 % of sessions. The previous-day high/low rule cannot fire on them by design.
   - Tickets: **T-561** (opening-range-breakout research, shadow only) and **T-559** (approaching alerts for indices).
3. **The targets are structurally weak.**
   - T1 sits a median 0.73 R from entry. Exiting there needs 58 % hits to break even; today's rate was 33 %.
   - Premium targets are priced once and never re-priced at activation.
   - T3 needed a median 0.70 daily ATR of further move when only 0.16 ATR was left in the session.
   - A T1 hit then exited at cost is recorded as a T1 winner at ₹0.
   - Today's 52 activated ideas: −0.10 R gross per idea when exiting at T1.
   - Tickets: **T-557** (replay study, then the user decides) and **T-558** (honest outcomes).
4. Observe-mode signals record no outcomes, so no hit rate builds up. Ticket: **T-560**.

### Lag (B-performance.md)
1. **The Orchestrator froze again from 15:00 to 15:31:** 59 freezes of 30 s each, after the T-530 fix. The cause is the remaining synchronous SQLite calls on the event loop. Tickets: **T-563 / T-564, P0.**
2. **`/monitor` and `/inbox` were slow all session:** p50 5.8 s and 4.3 s, p95 about 40 s, 1.6 MB each. 74 % of the bytes are backtest blocks for lapsed rows. Ticket: **T-566, P0.**
3. **One desk tab makes 51–107 requests a minute.** The case file rebuilds every second while a position is open. Tickets: **T-570** and **T-585** (the hidden old dashboard: 11,000 page elements and its own polls).
4. **The trading database takes about 105,000 telemetry commits a day.** It is 714 MB and grows 74 MB a day. Ticket: **T-567**.
5. **Equity idea detection is slow:** p50 459 s against a 90 s target. Ticket: **T-568**. Context cards time out at 3 s. Ticket: **T-569**.

### UI (C-ui-dynamism.md)
1. **Nothing is pushed.** New ideas appear 6–21 s late, and no number flashes when it changes. Tickets: **T-586** (push over the existing event stream) and **T-584** (tick flash, age counters, skeletons).
2. **No page fits one screen.**
   - Market insight: the first answer starts 64 % of the way down.
   - Personal trades: 43 % is header and tabs.
   - Portfolio: about 80 % empty.
   - Dashboard: empty space under Indices and beside the heatmap.
   - Tickets: **T-552** (Dashboard, in progress) and **T-587** (every other page).
3. **Cards are honest but written as prose.** Ticket: **T-588** (a price ladder plus an evidence strip).

### Status (D-status.md)
- 82 tickets touched today are live.
- Every one of them still needs the user's acceptance on the live machine before DONE.
- The full audit tables, the before-the-open checklist and 46 untracked findings (now tickets T-571 to T-583) are in the file.

## Plan: who does what

| When | Claude (heavy) | Codex (small, [CODEX-OK]) |
|---|---|---|
| Before Mon 12 Oct 09:15 (P0) | T-564/T-563 stalls off the loop; T-566 inbox/monitor diet; T-552 dashboard one screen | T-556 stale previous close; T-559 index approaching |
| Weekend | T-557 exit study (replay, 20+ sessions, held-out period, net of costs); T-558/T-560 honest outcomes; T-567 telemetry DB split; T-586 push stream | T-569 context cache; T-571 to T-583 audit fixes |
| Next week | T-587 one screen per page; T-588 price ladder and evidence; T-585 old dashboard removal; T-561 ORB research (shadow); T-568 equity latency | T-584 live feel on the Next.js pages |

Rules: every change goes through a board ticket and a test that fails on the old code. Outside market hours, each build goes to main after the full gate. No trading-logic change goes live without replay evidence and the user's decision (D-004, D-006).

## Decisions the user owns

1. **Trade management** after the T-557 replay results: book at T1, or move the stop to cost at T1, or hold to T2/T3.
2. **T-565:** SQLite `synchronous=NORMAL`. Commits get faster, but the last writes can be lost on a power cut.
3. **BANKNIFTY coverage.** It broke its previous-day high at 09:32 and held all day. The user chose NIFTY only earlier today (T-538 D-A); revisit after T-561.
4. **Going live with any new setup** (for example an opening-range breakout) needs backtest evidence first.
