# T-396 Session and checks redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead and retail coach (read-only). Read: `docs/designs/T-396-session-control-redesign.md`, `canvases/session-control/project/*`, today's `SessionControl.jsx` and `lib/session-controls.js`, `market_events.yaml`, `risk.yaml`, `risk_budget.yaml`, `session_schedule.yaml`, `web-access.mjs`. Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The right page for the morning. Checks read from the system with the time read, "Mark done" says it changes nothing, read-only rows stop pretending to be switches, and blocks fail one at a time. But the routine opens too late, misses data health, re-invents a ban-list loader the system already runs, states a wrong Kite expiry, and silently drops three of today's fourteen control rows.

| Moment | Works? | Blocker |
|---|---|---|
| 08:45-09:00 routine | No | "checks reopen at 09:00"; the routine is 08:30-09:15 |
| Kite login | Partly | expiry "00:00" is wrong; PASS is from token state, not a probe |
| Ban list | No | paste box, while `mia-ban-list.timer` already fetches NSE at 08:05 / 08:40 |
| Holiday / expiry | Partly | no "expiry today" facts, no monthlies, holiday tile has the wrong next session |
| Data health | No | "5/5 services ready" is not data freshness |
| Risk settings | Partly | no source/collateral label; phone shows rupee cash |
| 09:05 FAIL | Mostly | FAIL named; consequence chain and fix path missing |
| Notes | Yes | small gaps |

## 2. Must-fix

1. **Open the routine at 06:00, not 09:00.** Why: the trader sits down 08:30-08:55; a page that says CLOSED then is useless, and the Kite token dies at 06:00, so from then "log in" is the first job. Change: checks are live from 06:00 (after token expiry) on a trading day; the cash check reads "waits for first margins read at/after 09:00 (T-400 §4.1)" as UNKNOWN, not FAIL; the ban list from its 08:05 fetch.
2. **Ban list: show the automatic fetch; paste is the fallback.** Why: `market_events.yaml` `nse_fo_ban` fetches `fo_secban.csv` (timer 08:05, 08:40, 17:30) and pushes to the Orchestrator ban-list store; the design ignores it, and Q1 is already answered. Change: the check shows "source NSE fo_secban.csv · trade date 08-OCT-2026 (file header) · fetched 08:05 · 0 names"; FAIL shows each attempt time and error with **Retry NSE fetch**; "Paste" sits behind "NSE unreachable?" and refuses text whose trade date is not today. Mirror the real header ("Securities in Ban For Trade Date 05-OCT-2026:", `market_events.yaml:60`).
3. **Add a data-health check.** Why: services can be up with yesterday's data; a lot-size or expiry change, or an unsynced previous session, silently corrupts levels and sizing. Change: one check with lines: instrument catalogue read today (time; lots, strikes, expiries), holiday list verified for this year (2027 fails closed, R-33), previous-session candles synced, Kite quote age; Insight chain "first snapshot after 09:15" shows UNKNOWN before the open, never FAIL.
4. **Kite check: correct expiry, real probe, consequence chain.** Why: Kite's access token expires at **06:00 the next day** (kite.trade/docs/connect/v3/user/, read 8 Oct 2026); States says "Kite expired 00:00". A stored token can be dead; only a call proves it. Change: "verified by profile call 08:52 · expires 06:00 tomorrow"; a FAIL lists what stops: prices and fills, start-of-day cash → 1R → lots UNAVAILABLE; action "Settings → Kite step 2 (live PC only)".
5. **Risk block: name the source; never on the LAN.** Why: `risk_budget.yaml` now sets base = min(Kite base, `trading_capital_cap_rupees` 3,00,000) and `collateral_in_opening_balance: UNVERIFIED` (review M8); "₹3,00,000.00 · read 09:02" hides which one applied. The margins route is loopback-only (M6), yet the phone canvas prints "₹3,00,000 · 1R ₹6,000" over plain HTTP. Change: "base ₹x = Kite opening balance − collateral (relation UNVERIFIED) · your cap ₹3,00,000 · binding: cap"; daily budget line "used ₹0 = realised net loss + loss if every stop fills, from entry, charges included (T-400 review M1)"; drop "(pending review)". Phone: "PASS · read 09:02", no rupee figures.
6. **Nothing dropped from Controls, and the LAN row told truthfully.** Why: today's 14 rows (`session-controls.js:77-212`) include "Alerts per session (cap)" (`alerts.budget`: ideas past it are "tracked, never shown" - a trader must know ideas are withheld), "Study schedule" and "Phone / remote changes"; the canvas has none of them. Its LAN row says "phones change nothing (HTTP 403)", but `web-access.mjs:150` refuses writes only while `phoneReadOnly` and not HTTPS. Change: restore the three rows; LAN row "read-only until HTTPS is set up (then writes are allowed)".
7. **Calendar check carries expiry-day and monthly facts; one owner for readiness.** Why: the check says "NIFTY weekly Tue 13 Oct" only. Change: add BANKNIFTY and stock-F&O monthly Tue 27 Oct; on expiry day "EXPIRES TODAY · no fresh entry on expiring contracts (`min_days_to_expiry` 1) · plan exit 15:15 · Zerodha MIS 15:26 (R-38) · F&O close 15:40"; events today (results of F&O names, RBI MPC). This page owns PASS/FAIL for Kite, ban list and expiries; the dashboard pre-open card links here instead of repeating them (T-395 must-fix 2).

## 3. Should-fix

- "Mark done" per check is seven ritual clicks: make it one "I read the checks · 09:07" (answers Q2).
- Each FAIL: one line of consequence for today ("option ideas UNAVAILABLE: no live quote") and the fix path (`docs/OPERATIONS.md` command), not only "Re-check".
- The FAIL link on every page: quiet, no sound, one line; it stays while the state lasts but never pops up (discipline without nagging).
- Ban-list "why": since 3 Nov 2025 MWPL is also monitored intraday (R-61, search-level, UNVERIFIED) - say the morning list is "as of the file".
- Define "4 trading days" (counts today and expiry day; `min_days_to_expiry` counts calendar days).
- Notes: add a "rule / mistake" category for the evening review, IST time on each note, optional symbol link.
- Alerts/day cap is writable here and on the Orchestrator dashboard (`session-controls.js:117`): one place (Settings, Q4).
- Teaching canvas reuses desk content ("3 Evidence", review "+2.0 R net", which the T-389 review computed as +1.90 R). Replace with checklist terms: ban period / MWPL, start-of-day cash, data freshness, read-only on purpose.
- Q5: agree - never block the desk.

## 4. Missing information

- Which machine this is (live vs dev) at the top: the dev PC must show "Kite check N/A: never log in here".
- The Kite user ID masked, so a wrong account is caught.
- Last night's batch result per job that feeds today (backtest cache age `max_stats_age_sessions` 1; candles).
- The time the ban list was published versus the morning fetch.

## 5. Domain errors

- States "Kite expired 00:00": expiry is 06:00 next day (Kite docs above).
- States "Holiday · next session Mon 19 Oct": the 2026 Tuesday holiday is 20 Oct (`market_calendar.json`); next session Wed 21 Oct. No holiday precedes Mon 19 Oct.
- Ban list "loaded by paste" (§0 item 2, P3) while automatic fetch exists (`market_events.yaml:58-73`; R-60).
- "Phones change nothing (HTTP 403)" (`web-access.mjs:150`).
- "Checks reopen at 09:00": pre-open starts 09:00 (`session_schedule.yaml`), the routine before it.
- Correct, keep: 1R ₹6,000 = 2% × ₹3,00,000; budget 3 R = ₹18,000; cap 4% = ₹12,000; "your 2% (recommended 0.5-1%)" (T-400 §8); indices exempt from the ban (`risk.yaml ban_exempt_underlyings`); ban UNAVAILABLE fails closed and `fo_ban` is non-overridable; next weekly Mon 19 Oct for the 20 Oct holiday (RV-006).

## 6. Keep

- Checks read from the system, each with its read time; FAIL names what failed.
- "Mark done records the time you looked; it changes nothing."
- Read-only rows as plain values with the reason; only one writable control.
- Per-block UNAVAILABLE (an Athena 500 blanks only notes); hidden-tab pause; shared shell status.
- Recorder age as a clock time; "Do not paste passwords or tokens" on notes.
- Phone read-only with no write controls; no retired ₹ limits anywhere.
