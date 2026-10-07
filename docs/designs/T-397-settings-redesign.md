# T-397: Settings redesign

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL, revised after the independent trader review** (`docs/reviews/2026-10/ux-T-397-trader-review.md`, SHIP WITH CHANGES; see the last section, which wins over older text). Docs only.
Canvas: `docs/designs/canvases/settings/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data; no secret is ever shown.

## 0. Summary

1. **Four sections in a side list instead of seven wrapping tabs:**
   - Connection: Zerodha Kite.
   - Rules: Rules and limits.
   - Data: market data sources, holdings import, mutual funds.
   - System: status and broker accounts (MCP).

   Settings opens on the Kite connection when it needs attention (expired or failing), otherwise on Rules and limits.
2. **The Kite connection is three steps.** It shows status first (connected at HH:MM, the start-of-day cash read for
   T-400) and the "live machine only" warning.
   1. Save the API key and secret. The secret is a password field, cleared after saving and never shown again.
   2. Open Kite login. The callback completes the connection; no token is typed.
   3. Run the permission checks: profile, margins, quote, LTP and historical.

   Only the first four characters of the key are ever shown.
3. **Rules and limits is a scannable registry.** Each row shows the value now, the recommendation (T-400 section 8)
   and an **ENFORCED / ADVISORY / NOT ENFORCED** chip with the source key. The retired Rs 1,500 / Rs 2,500 / 5-trade
   guardrails are removed (T-400 section 10), not shown as "advisory".
4. **The data-source selector moves here from the dashboard.** With one provider, it shows source and health only;
   the switch returns when a second source exists (R-067; T-192 was dropped).
5. **Every long value wraps** (the 7 Oct complaint). Nothing scrolls sideways except code snippets inside their own box.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | "Settings long text is not wrapped" (user, 7 Oct) | `CURRENT_STATE.md:41`; T-385 |
| P2 | One 3,342-line page with 7 tabs that wrapped to two rows | `app/settings/page.jsx`; `17-ui-audit-athena.md:13` |
| P3 | Retired guardrails still displayed as values (1,500 / 2,500 / 5) | `settings_registry.yaml:44-101`; T-400 section 10 |
| P4 | Contradictory claims: the MCP section says "No credentials are stored here" while the Kite section stores key and secret | inventory 8 Oct |
| P5 | Certain-sounding text: "Token is valid… expire daily at midnight IST" (unverified), "completed automatically" | inventory 8 Oct; D-004 |
| P6 | The registry has `session_close: '15:30'` | `settings_registry.yaml:1610`; T-360 |
| P7 | The data-source selector (T-192 dropped) still renders, here and on the dashboard | `BOARD.md:330` |
| P8 | The redirect URL `http://localhost:3000/kite-callback` is hard-coded in the help text | page.jsx step 1 |

## 2. Layout

```
┌ strip: Kite state · "live machine · one session per API key" · Learn ─────────────────────────────────┐
├ Sections ────────┬ Zerodha Kite connection [EXPIRED] [why?] ─────────────────────────────────────────┤
│ CONNECTION       │ Account ···abcd · Session expired · Expiry per Kite docs (UNVERIFIED) · 1R cash read │
│  Zerodha Kite ●  │ 1 API key and secret ✓   2 Open Kite login   3 Run checks (table PASS/FAIL, HTTP)     │
│ RULES            │ [Disconnect] (confirm)                                                                │
│  Rules and limits├───────────────────────────────────────────────────────────────────────────────────────┤
│ DATA             │ Rules and limits: search · group chips                                               │
│  Market data …   │ Setting | Value now (recommendation) | Meaning · ENFORCED/ADVISORY/NOT ENFORCED · src │
│ SYSTEM           │                                                                                       │
│  Status, brokers │                                                                                       │
└──────────────────┴───────────────────────────────────────────────────────────────────────────────────────┘
```

Phone: the connection state and the registry, read-only.

## 3. Data and writes

- **Reads:** `/api/broker/accounts`, `/api/settings`, `/api/broker/kite/status`, `/api/broker/kite/diagnostics`,
  `/api/orchestrator/settings-overview` (now also refreshed by the header refresh), `/api/data-sources`, and the
  new T-400 margins read.
- **Writes, all confirmed and all local only:** Kite credentials (POST, the secret is never echoed back), complete
  and connect, disconnect, MCP broker accounts, holdings import.
- **Credentials:** password field, cleared after saving; old localStorage keys purged (kept); the request token
  stays in memory only (kept).

## 4. States

Dev PC ("do not log in here"; step 2 hidden), a permission probe failing (named, with its HTTP code), the registry
unreadable (UNAVAILABLE, connection still usable), a setting changed since start ("restart needed outside market
hours"), phone read-only. See `States.dc.html`.

## 5. Teaching

"why?" on the connection explains one session per key and the read-only tool allowlist. Each registry row carries
its meaning, enforcement and source. ADVISORY rows show "your setting X (recommended Y-Z)" with T-400's reasons. The
glossary covers enforced, advisory, not enforced, 1R, daily budget and capital cap.

## 6. Honest wording

| Today | Instead |
|---|---|
| "Token is valid… expire daily at midnight IST" | "valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)" |
| "No credentials are stored here" (MCP) next to stored Kite keys | MCP: "nickname and server only"; Kite: "key and secret stored on this machine only, never displayed" |
| "Personal guardrail: loss per trade (advisory) 1,500" etc. | removed (T-400) |
| `session_close 15:30` | "F&O session 09:15-15:40 (session_schedule.yaml)" |
| "Click Quick Reconnect to refresh it" | "Reconnect tomorrow morning with step 2 only" |

## 7. Performance

Sections render on demand (one section mounted at a time). There is no polling: settings are read on open and on the
header refresh. The 3,342-line page is split into section components.

## 8. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Broker Connections (MCP accounts: add, edit, sync holdings, switch, remove, how to connect) | System → Broker accounts |
| Zerodha API Connection (chips, help, Quick Reconnect, Disconnect, steps, key/secret/request token, diagnostics, Complete) | Connection → Zerodha Kite (three steps; request token automatic, manual paste kept as a fallback behind "Trouble connecting?") |
| Manual Holdings Import | Data → Holdings import (collapsed) |
| Market data sources table | Data → Market data sources (source and health; switch hidden while there is one provider) |
| Mutual Funds note | Data → Mutual funds |
| System Status KeyValueRows | System → Status (wrapping rows) |
| Rules and limits (glance tiles, changed since release, restart note, search, groups, cards with chips, Value/Decided by/Read by code/Evidence/How to change/Where) | Rules → registry rows (the glance tiles become the Risk and sizing group; changed-since-release becomes a filter chip) |
| Retired guardrails 1,500 / 2,500 / 5 | removed (T-400 section 10) |

## 9. Trader's checklist

- At 08:55 the trader sees in one glance whether Kite is connected and what today's 1R is.
- Every value shows its unit, and every rule its enforcement.
- No certainty claims that have not been verified.
- 09:16 and 15:20 are not settings moments; the session row shows F&O to 15:40.

## 10. Open questions (5)

Answered by the trader review: no request-token paste (Q1); keep MCP accounts only if they add something the API does not (Q2); Rules and limits stay read-only here, with edits through the release window (Q4); Kite expiry verified as 06:00 the next day (Q5).

1. When a second data provider is added, should switching be per data type or one global switch?
2. Should the risk-change effect panel also show the effect on the lots that fit for today's open ideas?
3. Should a mid-day Kite session end raise a CRITICAL on the desk when trades are open?
4. Static-IP registration under SEBI's retail-API framework: confirm it does not apply to read-only use (UNVERIFIED).
5. Should the Kite Connect plan contents (market data, historical) be checked and stated (UNVERIFIED today)?

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-397.1 | Split the settings page into section components with a side list | `app/settings/page.jsx` → `components/settings/*` | one section mounted at a time; opens on Kite when it needs attention | vitest |
| T-397.2 | Kite three-step flow and wording fixes | `components/settings/KiteConnection.jsx` | the secret is never echoed; key hint only; dev-PC guard | vitest |
| T-397.3 | Registry rows with recommendation and enforcement; remove retired guardrails | `RulesAndLimits.jsx`, `settings_registry.yaml`, `lib/settings-overview.js` | grep finds no 1,500/2,500 guardrail rows; no 15:30 session_close | vitest + grep |
| T-397.4 | Data sources here, health only *Codex* | `DataSourceSelector.jsx` | no switch with one provider | vitest |
| T-397.5 | Wrapping everywhere | CSS | no horizontal scroll at 390/1366 | e2e |
| T-397.6 | Gateway refuses credential, connect, disconnect, account, import, margins and diagnostics calls from any LAN request | `athena/app/client/scripts/lan-gateway.mjs`, `lib/web-access.mjs` | 403 over HTTP and HTTPS for each route | node test + e2e via the gateway |
| T-397.7 | Request token stripped from the URL and logs; paste fallback removed | `app/kite-callback/page.jsx`, `app/settings/page.jsx`, Athena access-log filter | token never in history or logs | vitest + log grep |
| T-397.8 | Redirect URL from configuration with Copy | Athena config endpoint, `KiteConnection.jsx` | matches the configured value | vitest |
| T-397.9 | Risk-change effect panel (UNAVAILABLE without a margins read) | `RulesAndLimits.jsx`, T-400 sizing endpoint | no default figure used | vitest |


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
