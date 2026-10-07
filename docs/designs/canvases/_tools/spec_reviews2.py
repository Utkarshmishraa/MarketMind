D = r'C:\DONOTDELETE\MarketMind\docs\designs\\'


def patch(name, pairs, append):
    p = D + name
    s = open(p, encoding='utf-8').read()
    for a, b in pairs:
        assert a in s, (name, a[:90])
        s = s.replace(a, b)
    open(p, 'w', encoding='utf-8').write(s + append)
    print('ok', name)


STATUS = "Status: **PROPOSAL, revised after the independent trader review** (`docs/reviews/2026-10/{r}`, SHIP WITH CHANGES; see the last section, which wins over older text)."

patch('T-395-dashboard-redesign.md', [
    ("Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.", "Date: 8 Oct 2026. Author: Claude design agent. " + STATUS.format(r='ux-T-395-trader-review.md') + " Docs only."),
    ("1. Is the heatmap band acceptable as a tile table shown by default, or should it also open on request, like a chart?\n2. Should company research open in a drawer here, or route to Live chart with the research beside it?\n3. Keep the \"Run research scan\" button on the dashboard, or only on the desk?\n4. Which index should the heatmap open with: NIFTY 50 always, or the last one chosen?\n5. Should \"Your day\" here show only the realised and open figures, or also the T-400 daily budget used?",
     "Answered by the trader review: \"Run research scan\" lives on the desk only (Q3); the heatmap opens on the last index chosen, NIFTY 50 the first time (Q4); the daily budget used is shown (Q5).\n\n1. Is the heatmap band acceptable as a tile table shown by default, or should it also open on request, like a chart?\n2. Should company research open in a drawer here, or route to Live chart with the research beside it?\n3. Should setups from `/ideas/top` that are outside the approval queue (budget-folded, end-of-day equity research) appear as a \"tracked, not shown\" line?\n4. Should NIFTY futures (pre-open price, basis) be a permanent KPI?\n5. Domain assumption to confirm: India VIX has no pre-open value (NSE VIX methodology)."),
], '''

---

## 13. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 A state before 09:00, honest pre-open values | New EARLY phase (06:00-09:00): "Gap: UNAVAILABLE · pre-open prices from about 09:08"; India VIX "previous close 13.12 · updates from 09:15" (options have no pre-open); NIFTY FUT pre-open from 09:08; previous-day H/L/C; "GIFT Nifty: not available from Kite". From 09:08 the gap carries its time (`session_schedule.yaml` FO pre-open 09:00-09:08, CM_CAS 09:00-09:15) |
| 2 One place for readiness | the pre-open card keeps market facts only; readiness is one link, "Checks 6/7 · F&O ban list FAIL → Session and checks" (owned by T-396) |
| 3 09:16 on a gap day | the day-range bar marks the open; indices get a "vs open" column; Movers has a "vs prev close / vs open" toggle; the opening pill reads "no new entries until 09:30 (risk.yaml opening_session_no_trade_minutes 15)" |
| 4 The closing auction covers every F&O stock | from 15:15 the heatmap, movers, breadth and sectors grey "auction 15:15-15:35 · official close after 15:35" with a banner; the pill reads "options trade to 15:40 · spot frozen · Zerodha MIS 15:26"; after the close "index close 15:35 · F&O 15:40" |
| 5 Daily budget on the corrected T-400 basis | "Daily budget used (3 R = ₹18,000) = realised net loss + loss if every stop fills, measured from entry, charges included". With any position lacking a stop it reads "UNAVAILABLE · at least ₹2,026.96 · NIFTY 25100 PE has no stop" (331.96 realised + 710 + 985), never "+ UNKNOWN". "account R" spelled out. The same correction is applied to the desk (T-389) and Personal trades (T-391) strips |
| 6 Honest data age | the age is computed from the quote timestamp and counts up between polls ("as of 11:42:07 · 38 s · stale after 120 s"); values grey at `monitoring.quote_stale_seconds` |
| 7 Teaching for this page | rebuilt with India VIX, breadth, previous close, gap, day range, closing auction, "a colour is a move" and data age; Learn mode is offered and never switched automatically (the §6 contradiction removed) |

Should-fix applied:
- idea rows read "30.10 vs 31.20 (-3.5%) · 3 s";
- "top 2 of 3";
- consistent demo prices (RELIANCE ₹1,416.50 everywhere);
- NSE index names (NIFTY FINANCIAL SERVICES, NIFTY MIDCAP SELECT);
- events show the event_calendar update date and coverage;
- the phone puts "Needs you" first, with an age on each price;
- the holiday state reads "Tue 20 Oct · next session Wed 21 Oct".
''')

patch('T-396-session-control-redesign.md', [
    ("Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.", "Date: 8 Oct 2026. Author: Claude design agent. " + STATUS.format(r='ux-T-396-trader-review.md') + " Docs only."),
    ("1. Should the ban list be loaded automatically from the NSE file (T-?) instead of pasted?\n2. Should \"Mark done\" exist at all, given every check reads the system?\n3. Move the Liquide screenshot upload to Research lab or keep it here?\n4. Should the alerts-per-day cap move to Settings with the other preferences?\n5. Should the checklist block the desk view until it is read (proposed: no; only the strip link)?",
     "Answered by the trader review: the ban list is fetched automatically, paste is a fallback (Q1); one \"I read the checks\" instead of per-check marks (Q2); the alerts/day cap moves to Settings (Q4); never block the desk (Q5).\n\n1. Move the Liquide screenshot upload to Research lab or keep it here?\n2. Should the instrument-catalogue check compare lot sizes and expiries with yesterday and flag any change?\n3. Should the Kite user ID be shown masked here as well as in Settings?\n4. Should a ban-list fetch failure also raise an INFO line on the desk?\n5. Domain assumption to confirm: intraday MWPL monitoring since 3 Nov 2025 (search-level, R-61)."),
], '''

---

## 12. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 Routine from 06:00 | checks are live from 06:00 on a trading day, when the Kite token expires. The cash check reads UNKNOWN ("waits for the first margins read at or after 09:00", T-400 §4.1), not FAIL. The ban list is ready from its 08:05 fetch. After the close: "checks for tomorrow go live at 06:00" |
| 2 Ban list fetched automatically | "source NSE fo_secban.csv · Securities in Ban For Trade Date 08-OCT-2026 · fetched 08:05 · 0 names" (`market_events.yaml` nse_fo_ban; timer 08:05, 08:40, 17:30). FAIL shows each attempt and error with Retry NSE fetch. "NSE unreachable? Paste" is a fallback that refuses text whose trade date is not today |
| 3 Data-health check | instrument catalogue read today (lots, strikes, expiries); 2026 holiday list verified (a year without one fails closed); previous-session candles synced; Kite quote age; Insight first snapshot after 09:15 (UNKNOWN before the open, never FAIL) |
| 4 Kite check | "verified by a profile call 08:52 · user ID AB••12 · expires 06:00 tomorrow" (kite.trade/docs/connect/v3/user/, read 8 Oct 2026). FAIL lists what stops: prices, fills, start-of-day cash → 1R → lots. Fix path: Settings → Kite step 2, live PC only |
| 5 Risk block names its source; never on the LAN | "base ₹3,00,000 = lower of Kite opening balance ₹3,42,500 (collateral relation UNVERIFIED) and your cap ₹3,00,000 · binding: your cap". Daily budget "used ₹0 = realised net loss + loss if every stop fills, from entry, charges included". "(pending review)" removed. The phone shows "PASS · read 09:02" with no rupee figures |
| 6 Nothing dropped; LAN told truthfully | restored "Alerts per session (cap)" (options 3 · staged ideas 4 · equity 5 per side; ideas past it are tracked, never shown), "Study schedule" and "Phone / remote changes". The LAN row reads "read-only until HTTPS is set up; after that writes are allowed, except credentials and account data, which the gateway always refuses (T-397)" |
| 7 Calendar facts; one readiness owner | the calendar check lists the NIFTY weekly (Tue 13 Oct), the BANKNIFTY and stock F&O monthly (Tue 27 Oct), the next weekly Mon 19 Oct (Tue 20 Oct holiday; next session after it Wed 21 Oct), events, and on an expiry day "EXPIRES TODAY · no fresh entry · plan exit 15:15 · MIS 15:26 · F&O close 15:40". This page owns PASS/FAIL; the dashboard links here |

Should-fix applied:
- one "I read the checks · 09:07";
- each FAIL with its consequence today and the fix path (`docs/OPERATIONS.md`);
- the strip line is quiet (no sound, no pop-up);
- the ban "why" says "as of the file" (intraday MWPL monitoring UNVERIFIED);
- "4 trading days" defined;
- notes get a "rule / mistake" category, IST time and an optional symbol;
- the alerts/day cap moves to Settings;
- machine identity at the top (Live machine, from the environment);
- the user ID masked;
- the backtest cache age in Batch jobs;
- Teaching rebuilt with checklist terms.
''')

patch('T-397-settings-redesign.md', [
    ("Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.", "Date: 8 Oct 2026. Author: Claude design agent. " + STATUS.format(r='ux-T-397-trader-review.md') + " Docs only."),
    ("1. Should the manual request-token paste remain as a fallback?\n2. Should MCP broker accounts stay at all, given the Kite API connection is the primary path?\n3. When a second data provider is added, should switching be per data type (as today) or one global switch?\n4. Should Rules and limits allow editing on this PC (with validation and the release window), or stay read-only?\n5. Confirm the Kite token expiry time from Kite Connect's own documentation (D-004) before the page states it.",
     "Answered by the trader review: no request-token paste (Q1); keep MCP accounts only if they add something the API does not (Q2); Rules and limits stay read-only here, with edits through the release window (Q4); Kite expiry verified as 06:00 the next day (Q5).\n\n1. When a second data provider is added, should switching be per data type or one global switch?\n2. Should the risk-change effect panel also show the effect on the lots that fit for today's open ideas?\n3. Should a mid-day Kite session end raise a CRITICAL on the desk when trades are open?\n4. Static-IP registration under SEBI's retail-API framework: confirm it does not apply to read-only use (UNVERIFIED).\n5. Should the Kite Connect plan contents (market data, historical) be checked and stated (UNVERIFIED today)?"),
], '''

---

## 12. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 The server refuses credentials over the LAN | the gateway denies every request marked `x-mia-lan-gateway`, over HTTP and HTTPS alike, for: Kite credential save, complete, connect and disconnect; MCP account writes; holdings import; `/broker/kite/margins`; diagnostics. No form field is rendered on the LAN. The phone shows "Connected 08:52" with no user ID, cash or key hint. Acceptance tests: a LAN request gets 403 over HTTP and over HTTPS (T-397.6) |
| 2 The request token is never shown, kept or pasted | the query is stripped with `history.replaceState` straight after it is read and is kept out of server logs. On failure: "Open Kite login again" with the error. The paste fallback is removed |
| 3 Expiry from Kite's docs; mid-day end | "valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)". In session, an ended session reads "Kite session ended 11:02 · quotes, fills and positions stopped · today's 1R stays frozen from 09:02 · log in again now (step 2, live PC)". 06:00-09:00: "Log in before 09:00 so today's start-of-day cash can be read" |
| 4 Redirect URL from configuration | read from the Athena configuration and shown with "must match your Kite app's redirect URL exactly" and a Copy button (today: `http://localhost:3000/kite-callback`) |
| 5 Risk % change shows its effect in money | the effect panel shows 1R, the daily budget and the capital cap now and at the proposed value. Each reads UNAVAILABLE when no margins read exists; it never falls back to a default. It also shows the 6-loss streak cost from the `risk_budget.yaml` note (6.2% at 1%, 12.1% at 2%), "lots are recalculated; the stop never moves", "takes effect from the next session's first margins read", the release window, and "never clamped" |
| 6 Overridable vs never | chips "ENFORCED · override with written reason" (min_override_chars 10) and "ENFORCED · never overridable" (fo_ban, quote_vs_levels, expiry, market_session). Added rows: fo_ban, min_days_to_expiry 1, option volume 100 / OI 500 (contracts), idea_gate.mode enforce, equity entry cut-off 15:00, guardrails ADVISORY · OFF, plan exit 15:15 (policy), Zerodha MIS 15:26 (broker fact), trading capital cap. The count is computed from the data |
| 7 Risk rows on the corrected basis; own teaching | daily budget "realised net loss + loss if every stop fills, from entry, charges included"; the base "lower of the Kite opening balance (collateral relation UNVERIFIED) and your cap · binding: …"; Teaching rebuilt around enforced, override, advisory, not enforced, 1R, base, daily budget and capital cap |

Should-fix applied:
- key hint "abcd···· (first 4 characters shown)";
- probe failures name the likely cause (plan contents UNVERIFIED);
- Disconnect says exactly what it does;
- saving a new key warns that the session ends;
- the stale row notes that a pause is itself a risk;
- machine identity at the top;
- the user ID masked;
- the instrument catalogue read time;
- static IP "not needed: no order tools" (UNVERIFIED).
''')
