# Morning checklist: Thursday 15 Oct 2026 (first market test on the rebuilt PC)

Prepared overnight by Claude. Times are IST. The change freeze runs 08:15-15:45: no code changes or redeploys in that
window. MarketMind is decision support only: it never places, modifies or cancels an order, trading mode is SHADOW
and the signal engine is observe-only.

## What is ready (verified overnight)

| Item | State |
|---|---|
| Docker stack on this PC (`D:\MarketMind`, data in `D:\MarketMind\local-data`) | build `c3367482` (develop), all 7 services healthy at 04:50; main pages answer HTTP 200 |
| Private access | `https://utkarsh-1.tailfa041a.ts.net` (Tailscale only, no public port) |
| Kite redirect | `https://utkarsh-1.tailfa041a.ts.net/kite-callback`, saved for this PC and registered in the Kite app |
| Instrument catalogue | 755 index members, 37,959 NFO option contracts across 219 underlyings (fetched 15 Oct ~03:05) |
| 1-minute history | 235 symbols, 31 Aug-14 Oct 2026 (about 30 sessions), 0 failures |
| India VIX history | 278 daily and 20,787 five-minute bars, 1 Sep 2025-14 Oct 2026, no gaps |
| F&O ban list for 15 Oct | AMBUJACEM, KAYNES, SAIL, loaded as **MANUAL** from the list you pasted (NSE refused the automatic download overnight); check PASS |
| Market events | RBI MPC (12) and Kite expiries (30) loaded; NSE board meetings, event calendar and NIFTY 50 constituents were UNAVAILABLE (NSE refused the requests) |
| Signal engine | universe loaded from the history above; its Kite WebSocket reconnects by itself after your login |
| Scheduler (new, T-762) | runs the F&O ban-list retries (07:30-08:55), the live-session recorder (08:50-15:35) and, from 16:00, the after-close batches |
| Operations log (fixed overnight, T-770) | now receives events from every service, not only the Orchestrator |
| Kite login | the 03:00 login was **rejected by Kite at 04:51** (logins before 06:00 lapse early), so prices, quotes and pre-market tiles show UNAVAILABLE until you log in again |

## Your steps

1. **08:00-09:00: log in to Kite.** The 03:00 login has already lapsed. Open
   `https://utkarsh-1.tailfa041a.ts.net/settings`, click **Log in to Kite**, and check that Settings shows connected.
2. **Reload the Dashboard** and check that index prices, India VIX and the pre-market tiles fill in. If they
   still say UNAVAILABLE a minute after login, note which ones: that is a defect to report, not expected.
3. **Check the F&O ban list** on the Session page: it should show 3 names for 15 Oct (MANUAL). If NSE published a
   different list this morning, paste the new one there.
4. **Before 09:15: open the main pages** (Dashboard, Session, Desk, Personal trades, Market Insight, Chart) and
   note anything that shows an error, UNAVAILABLE or stale data that should be live.
5. **After 09:15: check live data.** Prices in the header should move, and the signal engine's feed should show
   fresh ticks. Ideas and signals are observations only (audit verdict: PREVIEW ONLY; no strategy has a proven
   after-cost edge yet).
6. **During the session:** note screenshots and times of anything wrong. Do not ask for code changes before 15:45;
   they are collected as tickets and fixed after the close.

## Known limitations today

- Backtest evidence is empty on this fresh PC, so evidence-based checks show UNAVAILABLE (they fail closed). The
  after-close batches start rebuilding it from 16:00.
- NSE event sources (results calendar, board meetings, NIFTY 50 constituents) are missing until NSE accepts the
  download; the scheduler retries after the close.
- The local AI assistant (AIAD) is not running in the Docker stack.
- History before 31 Aug 2026 is not on this PC. Tell Claude where the 10-year Kite history is stored.

## Decisions waiting for you

- **External disk:** the backup tool copies `local-data` to E: and keeps D: unchanged. Should it also *move* older
  history off D: once the copy is verified, to free space?
- **10-year history:** where is it (external disk or folder)?

## If something breaks

- Status: `powershell -NoProfile -ExecutionPolicy Bypass -File D:\MarketMind\deploy\docker\Run-Docker.ps1 -Action ps`
- Logs: same command with `-Action logs`.
- If the app does not answer, start it again with `-Action up` (it reuses the saved Kite redirect).
