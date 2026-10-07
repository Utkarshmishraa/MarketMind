# T-397 Settings redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead and retail coach (read-only). Read: `docs/designs/T-397-settings-redesign.md`, `canvases/settings/project/*`, today's `app/settings/page.jsx`, `app/kite-callback/page.jsx`, `lib/web-access.mjs`, `risk.yaml`, `risk_budget.yaml`, `ideas.yaml`, T-400 and its review. Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The structure is right: a side list, Kite status first, three steps with no typed token, the secret cleared after saving and never shown, a dev-PC guard, the retired ₹1,500 / ₹2,500 removed rather than relabelled, and a registry with source keys. What is not yet right:
- Credential handling over the LAN rests on a UI promise, not a server rule.
- The callback path still exposes the request token.
- The Kite expiry is left "UNVERIFIED" when Kite documents it.
- Changing the risk % has no honest effect preview.

| Moment | Works? | Blocker |
|---|---|---|
| First-time connect | Mostly | the redirect URL changed to 127.0.0.1 (a mismatch breaks login); the token is shown on failure |
| Token expires mid-week | No | "Reconnect tomorrow morning" is wrong for a session that died at 11:00 |
| ENFORCED vs ADVISORY | Partly | "ENFORCED" mixes overridable and never-overridable checks; key gates missing |
| Change risk % | No | read-only row; no 1R, budget or streak effect; no "takes effect when" |

## 2. Must-fix

1. **The server refuses credentials and account data over the LAN.**
   - Why: `web-access.mjs:150` refuses LAN writes only while `phoneReadOnly` is on and the request is not HTTPS. Once HTTPS is set up, a phone could post a key or secret, connect or disconnect. GETs (diagnostics, accounts, margins) pass for any LAN session (T-400 review M6).
   - Change:
     - the gateway denies these for any request marked `x-mia-lan-gateway`, whatever the scheme: Kite credential save, complete, connect, disconnect, MCP account writes, holdings import, `/broker/kite/margins` and diagnostics;
     - no form field is rendered on the LAN;
     - the phone shows "Connected 08:52" with no user ID, cash or key hint;
     - add acceptance tests: a LAN request gets 403 over both HTTP and HTTPS.
2. **The request token is never displayed, kept in the URL or pasted.**
   - Why: today's `/kite-callback` shows the token for copying when auto-complete fails (`kite-callback/page.jsx:12`), and `/settings?request_token=` is read from the address bar (`settings/page.jsx:706-729`). The token sits in browser history and access logs. Kite says it lives "only a few minutes" (kite.trade/docs/connect/v3/user/, read 8 Oct 2026), so a paste fallback rarely works anyway.
   - Change:
     - strip the query with `history.replaceState` straight after reading it, and keep it out of server logs;
     - on failure, show "Open Kite login again" (step 2) with the error;
     - drop the paste fallback (Q1: no).
3. **State the expiry from Kite's docs and handle a session that dies mid-day.**
   - Why: Kite documents that the access token expires "at 6 AM on the next day" (same page). The canvas still says "UNVERIFIED", and T-396 says "00:00". A token can also be invalidated during the session. "Reconnect tomorrow morning with step 2 only" would then leave the trader blind until tomorrow.
   - Change:
     - "Session valid until 06:00 tomorrow (Kite Connect docs, 8 Oct 2026)";
     - EXPIRED in session reads "Kite session ended 11:02 · quotes, fills and positions stopped · today's 1R stays frozen from 09:02 · log in again now (step 2, live PC)";
     - from 06:00 to 09:00, "Log in before 09:00 so today's start-of-day cash can be read".
4. **The redirect URL comes from configuration, not the help text.**
   - Why: Kite redirects only to the URL registered on the developer app. The canvas prints `http://127.0.0.1:3000/kite-callback`, but today's flow and comment use `localhost:3000` (`kite-callback/page.jsx:9`, `settings/page.jsx:2354`). Copying the new text into the Kite console, or a mismatch, breaks login at 08:55.
   - Change: read the URL from the Athena configuration, show it with "must match your Kite app's redirect URL exactly", and give it a Copy button. This closes P8 properly.
5. **Changing risk % shows its honest effect.**
   - Why: the row says "2% ADVISORY" and nothing more. The trader needs to see what a change does to money, and when.
   - Change: an effect panel computed from today's base:
     - 1R, daily budget and capital cap at the current value and at the proposed value. Each reads UNAVAILABLE when the margins read is missing, never using the ₹3,00,000 default.
     - the streak arithmetic from T-400 §8 / `risk_budget.yaml` `recommended.risk_pct.note`: a 6-loss streak costs 6.2% at 1% and 12.1% at 2%;
     - "lots are recalculated; the stop never moves (R-083)";
     - "takes effect from the next session's first margins read; today's 1R is frozen";
     - the change itself goes through the validated route in the 15:45–20:00 window (`docs/PROCESS.md`), with no range clamp: "never clamped" (`risk_budget.yaml:8`), with the recommended range shown.
6. **Enforcement chips that tell you whether an override is possible.**
   - Why: when a gate blocks at 10:58, the trader needs to know whether a written reason can override it. "Max premium chase ENFORCED" (overridable) and the ban check (never overridable) look the same.
   - Change:
     - split the chip into **ENFORCED · override with written reason** (`min_override_chars` 10) and **ENFORCED · never** (`risk.yaml` `non_overridable_checks`: fo_ban, quote_vs_levels, expiry, market_session);
     - add the missing rows: fo_ban; `min_days_to_expiry` 1; option volume 100 and OI 500 (**contracts**); `idea_gate.mode` enforce; the equity entry cutoff 15:00; `guardrails.yaml` as "ADVISORY · OFF"; `early_exit` time stop 15:15 (policy); Zerodha MIS 15:26 (the broker's, not MarketMind's); `trading_capital_cap_rupees` (base = the lower of Kite and this figure).
7. **Risk rows and teaching on the corrected T-400 basis.**
   - Why: "Daily budget: counts realised net loss + open risk" is the formula M1 rejects. "Start-of-day cash ₹3,00,000.00" equals the cap and hides the collateral question (M8). The Teaching canvas glossary is the desk's (stop-limit, alert tiers, the review "+2.0 R net", which is +1.90 R per the T-389 review). It has no enforced / advisory / not-enforced entries, although §5 promises them.
   - Change:
     - the budget reads "realised net loss + loss if every stop fills, from entry, charges included";
     - the cash reads "base ₹x · Kite opening balance − collateral (relation UNVERIFIED) · your cap ₹3,00,000 · binding: …";
     - rebuild the glossary around enforced, advisory, not enforced, override, 1R, daily budget, capital cap and the base.

## 3. Should-fix

- Key hint: "···abcd (only the first 4 characters…)" contradicts itself. Pick one form and label it.
- Permission probes: name the likely cause, not only the HTTP code. For example, a 403 on quotes or historical data can mean the Kite Connect plan does not include market data. Plan contents are UNVERIFIED here; link kite.trade.
- Disconnect: say exactly what it does (ends the API session, keeps the key and secret) and that prices and fills stop until step 2.
- Saving a new key and secret: warn "ends the current session".
- "Quote stale after 120 s ENFORCED · stop alerts pause": correct value (`ideas.yaml:154`). Add that a pause is a risk in itself, and link it to the desk's stale banner.
- The registry count "12" goes stale. Count from the data.
- Q2: keep MCP accounts only if they add something the API does not. Today they duplicate holdings.
- Q4: stay read-only here. Editing goes through the release window.

## 4. Missing information

- Machine identity at the top ("Live machine" / "Development PC: never log in"), and the rule that decides it (an environment flag, not a browser setting).
- The Kite user ID, masked, to catch a wrong account.
- When the instrument catalogue was last read, and whether lot sizes changed since yesterday.
- Static-IP registration: SEBI's retail-API framework ties it to order APIs. Read-only use should say "not needed: no order tools", marked UNVERIFIED until checked against the circular.

## 5. Domain errors

- "Expiry … (UNVERIFIED here)" (§6, canvas): verified as 06:00 the next day (Kite docs above).
- "Reconnect tomorrow morning with step 2 only" applied to every EXPIRED state (must-fix 3).
- The redirect URL changed to 127.0.0.1 (must-fix 4).
- "Daily budget … open risk" on the LTP basis (T-400 review M1).
- "ENFORCED" for premium chase without the override note in the chip (`risk.yaml` `non_overridable_checks`).
- Correct, and to keep: F&O 09:15–15:40 with spot frozen 15:15–15:35 (`session_schedule.yaml`); R:R "1.5 to T2, not blocking" (`rr_basis: t2`, `non_blocking_checks`); backtest gate in shadow holds nothing; 1R 2% (recommended 0.5–1%); daily budget 3 R (recommended 2–3); capital cap with "no published standard"; SHADOW from the environment only.

## 6. Keep

- Four sections, one mounted at a time, no polling, read on open.
- Kite status first, and Settings opens on Kite when it needs attention.
- Three steps with the callback completing the connection.
- The secret as a password field, cleared and never echoed; old localStorage keys purged; the token in memory only.
- The dev-PC state hides step 2.
- The MCP / Kite storage claims are made consistent.
- Retired guardrails are removed; `session_close 15:30` is replaced by the schedule.
- The data-source switch is hidden while there is one provider; the contract-facts read time is shown.
- Everything wraps; RESTART NEEDED shows "outside market hours"; the phone is read-only.
