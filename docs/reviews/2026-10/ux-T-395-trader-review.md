# T-395 Dashboard redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead and retail coach (read-only). Read: `docs/designs/T-395-dashboard-redesign.md`, `canvases/dashboard/project/*`, today's `SignalHeatmapDashboard.jsx` and `components/dashboard/*`. Prototype figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The direction is right. The dashboard routes and decides nothing. "Buy/Sell research" and age-based "DO NOT CHASE" are gone, and breadth is one figure with its n. The 15:30 literals go, and the heatmap is a 28 vh tile table with the sign printed. The gaps are in the clock: before 09:00, at the open, and in the closing auction. Pre-open facts are duplicated, open risk is on the wrong basis, and the teaching canvas belongs to another page.

| Moment | Works? | Blocker |
|---|---|---|
| 08:55 | No | there is no state before 09:00; the gap and VIX show values that cannot exist yet |
| 09:16 gap day | Partly | no open marker and no "from open" column; no "entries from 09:30" |
| 13:00 quiet | Yes | the age claim "3 s" is false between 60 s polls |
| 15:20 | No | only the indices grey; the heatmap, movers and breadth (all CAS stocks) look live |
| After close | Mostly | every value is stamped "15:40"; the index close is known at 15:35 |

## 2. Must-fix

1. **A state before 09:00, and honest pre-open values.**
   - Why: at 08:55 nothing has been discovered yet. A gap figure shown then is invented.
   - India VIX is computed from NIFTY option quotes, and options have no pre-open. The card's "13.12 (prev 13.40)" shows yesterday's close as if it were a fresh value. The in-session row proves it: its previous close is 13.12.
   - Change:
     - add an `EARLY` phase (06:00–09:00): "Gap: UNAVAILABLE · pre-open prices from about 09:08";
     - label VIX "previous close 13.12 · updates from 09:15";
     - from 09:08, show the gap with its time stamp. The source is `session_schedule.yaml` FO pre-open 09:00–09:08 and CM_CAS 09:00–09:15.
2. **One place for readiness.**
   - Why: the ban list, expiries and Kite login appear on this card, on T-396's checklist and in the shell strip. Three copies drift: the card says "list of 07 Oct · 0 names" while the checklist says "not loaded".
   - Change: the card keeps market facts only (gap, VIX, events). Readiness becomes one line, "Checks 6/7 · F&O ban list FAIL → Session and checks", owned by T-396.
3. **09:16 on a gap day.**
   - Why: on a gap, the change against the previous close hides the direction since the open. A stock up 2% that has fallen since 09:15 is a different trade from one still rising.
   - Change:
     - the day-range bar gets an open marker, and the index rows a "from open" figure;
     - Movers gets a "vs prev close | vs open" toggle;
     - the opening pill reads "OPENING · no new entries until 09:30 (risk.yaml `opening_session_no_trade_minutes` 15)".
4. **The closing auction covers every F&O stock, not only the index.**
   - Why: since 3 Aug 2026 all F&O stocks are in CM_CAS. From 15:15 their continuous LTPs stop, so at 15:20 the heatmap, movers, breadth and sector averages are frozen too, while the options still trade.
   - Change:
     - from 15:15, grey all of these "auction 15:15–15:35 · official close after 15:35";
     - the pill at 15:20 reads "options trade to 15:40 · spot frozen · Zerodha MIS square-off 15:26 (R-38)";
     - after the close, label indices "index close 15:35" and F&O "15:40" (`official_close_known_at`).
5. **Open risk and the daily budget, on the corrected T-400 basis.**
   - Why: "Open risk to stops ₹1,794" uses the LTP-to-stop formula (the same as `desk-v2.js:302`), which T-400 review M1 rejects: it hides the loss already taken. "₹1,794 + UNKNOWN" also prints a total that is not known.
   - Change:
     - show "Daily budget used ₹x of ₹18,000 (n R) = realised net loss + loss if every stop fills, measured from entry, charges included". This answers Q5: yes, show it.
     - when any leg has no stop, the total reads UNAVAILABLE ("at least ₹1,794 · RELIANCE has no stop"), never a number with "+ UNKNOWN" (M3 fail-closed);
     - spell out "account R" (not "acct").
6. **The data age is honest.**
   - Why: the strip says "Kite quotes 3 s", but the page polls every 60 s, so the value on screen can be up to 60 s old. At the open, a stale tick looks like a fresh price.
   - Change: compute the age from the quote timestamp and let it count up between polls ("as of 11:42:07 · 38 s"). Grey the value at `monitoring.quote_stale_seconds` (120, `ideas.yaml:154`).
7. **Teaching built for this page.**
   - Why: `Teaching.dc.html` is the T-392 Market insight canvas. Its glossary is PCR, OI build-up and max pain, its comparison is OI flow, and it has none of the terms §6 lists.
   - Change:
     - rebuild it with India VIX (context only, D-005), breadth (n quoted), previous close, open vs previous close (the gap), day range, frozen/auction, and "a colour is a move, not a signal";
     - settle the contradiction: §6 "Learn OFF by default in session" vs the teaching rule "never automatic".

## 3. Should-fix

- Idea rows show only "-3.5% · 3 s". Show "now 30.10 vs entry 31.20 (-3.5%) · 3 s", as the T-389 review asked (item 4).
- "Needs you · 3 to decide" lists two rows. Label it "top 2 of 3".
- The drawer's demo price (`1000 + len×137`) gives RELIANCE ₹2,096.40 beside a RELIANCE 1420 CE idea. Use consistent DEMO numbers.
- The research rail reads `/api/orchestrator/ideas/top?n=10` (`useDashboardData.js:33`), not the inbox. Setups outside the queue (budget-folded, end-of-day equity research) disappear unless the desk lists them. Confirm this, or map them to a "tracked, not shown" line.
- Q3: keep "Run research scan" on the desk only. Q4: open on the last index chosen, as a per-browser convenience, and NIFTY 50 the first time.
- "Events today: none in event_calendar.yaml" reads as "safe". Add the file's last-updated date and what it covers.
- Phone: put "Needs you" in the top 2×2 (a CRITICAL on a held trade outranks breadth) and show the age next to each price.
- Index names: NSE calls them NIFTY FINANCIAL SERVICES and NIFTY MIDCAP SELECT, not "FIN NIFTY" or "MIDCAP SELECT".

## 4. Missing information

- **Pre-open:** NIFTY futures pre-open price (the FO pre-open exists in `session_schedule.yaml`); the previous day's high and low, to judge the gap; and "GIFT Nifty: not available from Kite", stated rather than omitted.
- **Expiries:** the BANKNIFTY and stock-F&O monthly expiry, Tue 27 Oct. Define "4 trading days": on Thu 8 Oct it counts today and the expiry day, while `min_days_to_expiry` counts calendar days.
- **Events:** results today for F&O stocks you hold or have ideas on.
- **Heatmap:** a "by index points contributed" sort. It needs free-float weights, which no source provides today, so say so.

## 5. Domain errors

- The pre-open India VIX value and change (must-fix 1). VIX has no pre-open value.
- "Spot frozen: index levels greyed" leaves out the CAS stocks (`session_schedule.yaml` CM_CAS auction 15:15–15:35; RV-003).
- "last session close · 07 Oct 15:40" applied to the indices: INDEX `official_close_known_at` is 15:35.
- States, "Holiday · next session Mon 19 Oct": no holiday precedes Mon 19 Oct (17–18 Oct is a weekend). The Tuesday holiday is 20 Oct (`market_calendar.json`), after which the next session is Wed 21 Oct.
- Ban list "list of 07 Oct": NSE's file names the trade date, and the evening list is for the next day (`market_events.yaml:60,68`; R-60). It should read "for trade date 08 Oct".
- Correct, and to keep: NIFTY weekly Tue 13 Oct; the next weekly moved to Mon 19 Oct for the 20 Oct holiday (RV-006); the CHASE limit of 10% (`risk.yaml` `max_premium_chase_percent`); entries to 14:45; F&O to 15:40. The KPI arithmetic checks out: +104.70 = +0.42%, A/D 31/18 = 1.72, sector averages.

## 6. Keep

- One question per region, and no Approve/Reject here.
- Breadth as one figure with "49 quoted".
- VIX as a number with "context only".
- CHASE decided by premium, not by age.
- The phase from the schedule; grep acceptance for the 15:30 literals.
- The tile table with the sign printed, CLS 0 and fixed tile height.
- Polls paused while hidden, and one shell status instead of a separate `/health` poll.
- Research in a drawer on demand, with "Open in Live chart" (charts on demand).
- With Kite down, membership only, never a substitute list.
- The phone is read-only and the heatmap stays on the PC.
