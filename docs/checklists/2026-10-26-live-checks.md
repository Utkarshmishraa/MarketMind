# Live checks, Monday 26 Oct 2026 (P0/P1 tickets)

Live app http://127.0.0.1:4000. Read-only checks; record "Live 26 Oct HH:MM: <check> -> <result>" in each board row
(`python -X utf8 scripts/tasks.py update T-xxxx --note ...`) and move to DONE only on a pass.
Before 08:15: deploy 5167331a or later (T-1879, T-1881 and the T-1658 fix are not in the live SHA 74986321).
Open a Charts tab (index + option pair) at 09:15 and leave it open all session (T-1121).

Closed off-market on 25 Oct: T-1773. Not on this list: T-1500 (owner decision), T-1880 (next run Tue 27 Oct 01:30).

## 08:30-09:15 (pre-open, around the owner's Kite login)

P0
- T-1875 | Kite login (owner) via the Tailscale callback | redirect to /broker/kite/complete | login completes, no 403

P1
- T-1658 | /system, before the login | 5xx card and incidents | no SERVER 5xx from Kite-login answers; the deploy recreate writes no incident
- T-825 | Trades, before 09:00, after the login | Kite reconcile line | "not comparable" with a reason, never MISMATCH, while Kite lists only previous-day rows
- T-758 | Desk, after the login | alerts, watch list, held trade | no previous-day loose ACTION alerts; watch items today only; Broker GTT line beside Current stop
- T-753 | Desk + Trades, after the login | ideas status, personal levels | ideas status not "missing credentials" while the feed ticks; no ConnectError on personal levels

## 09:15-15:30 (in session)

P0
- T-1514 | Desk + Trades | a position whose feed dies / held old tick | dead feed marks the position STALE; a held old tick never hides a different REST price
- T-1600 | Desk / Trades | a contract whose tick stream stalls | shows REST / no-trade-since within 5 s
- T-1775 | Desk | approval of a card with an essential input unavailable (session, ban, quote, contract facts, card age) | approval refused, no reason box

P1
- T-976 | Desk | a THIN option card | shows bid, ask, spread %, volume, OI in lots, last-trade age; lane matches the hard-to-exit tag (watch-only)
- T-1248 | Desk alert history (DESK_CHECK) | position STOP/TARGET_APPROACHING | none after that position's STOP_HIT; none fires and clears within 60 s
- T-1270 | Desk alert history | SIGNAL_INVALIDATED / MONITORING_FAILED when one fires | own label, colour and plain line
- T-1289 | Desk | an option idea on a half-rupee strike (e.g. WIPRO NOV 192.5 CE) | gets a live quote, not NO_QUOTE "not an option contract"
- T-1290 | Desk + decisions logs | option cards while market-data answers KITE_LIVE | no flip to LIQUIDITY_NO_QUOTE; one WARN + one recovered INFO per ws-quote incident
- T-1311 | Desk and /chart | one held position (ideally with a GTT) | same stop/targets on both (MIA levels; broker GTT only under "yours")
- T-1327 | Desk and Trades | one open position | same price on both (stream last tick)
- T-1431 | /market-insight and /chart header | market pill | reads Kite OK like the Desk; no "limit unavailable" tooltip
- T-1452 | /chart 1m | last candle and paired pane, one index + one option | equal to the live Kite price
- T-1523 | Desk, Trades, quick view | one position | all three show the Tracker price_state word
- T-1578 | Desk | a held card | approvable with a written reason; no false "not approvable"
- T-1592 | Desk | staged option cards | pick the November series (Oct expiry 27 Oct is inside 3 sessions)
- T-1605 | Desk | approve a held option card | a fresh quote is fetched; stale quote -> 409
- T-757 | Trades | a converted MIS->NRML position | one reconciled leg with the broker GTT stop/target as current-plan evidence

## 15:30-17:00 (after close)

P0
- T-1121 | Chrome Task Manager, 15:30 | the Charts tab open since 09:15 | tab memory stays small (no multi-GB growth)
- T-1879 | Volume-Copy after-close (16:10) | copy log + restore drill | fresh copy written, no empty-stderr failure; drill restores it

P1
- T-1124 | Charts and Insight console, at the close | console errors | no "Value is null"
- T-1420 | /system > Services, 15:30 with the Desk open | decisions RSS | under 1.5 GB (25 Oct off-market 300 MiB)
- T-1424 | Desk Day review | APPROACHING-only staged ideas | show EXPIRED (entry never reached); none in Waiting for entry for next day
- T-1725 | Desk Day review / ideas list | approaching-only notices | lapse at their window end; no hours-late expiries
- T-1265 | local-data/latency/2026-10-26.jsonl summary | desk monitor + insight indices p50/p95 | within docs/reviews/2026-10/03-performance.md 8.1 budgets
- T-1429 | decisions nightly report | 5-minute INTRADAY_BREAKDOWN detection delay per hour | p50 < 2 min, p95 < 5 min every hour; option lane reaches all candidates
- T-1568 | decisions event_loop metrics | lag_over_2000ms count for the session | near 0
- T-1581 | /backtesting (after the rebuild finishes) | stock cells | scored over 10 (Flash) / 63 (Short Term) sessions
- T-1881 | /system jobs | aiad-knowledge-intake | OK with a run after the deploy

## Real phone (Samsung M11 over adb, added 25 Oct)
- 08:30-09:15: `adb devices` lists the phone; open https://utkarsh-1.tailfa041a.ts.net in its Chrome (tester login misharamanju635@ -> only Dashboard, Desk, Trades, Options, Charts, Backtest, AI; writes refused). Inspect from chrome://inspect on the PC: no console errors, pages usable by touch.
- During the session: Desk and Trades on the phone with the owner login (full access): alert ack and approve work by touch; note any slowness.
