# T-397: Settings redesign

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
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
| "Token is valid… expire daily at midnight IST" | "valid for today's session · exact expiry per Kite Connect docs (UNVERIFIED here)" |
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

1. Should the manual request-token paste remain as a fallback?
2. Should MCP broker accounts stay at all, given the Kite API connection is the primary path?
3. When a second data provider is added, should switching be per data type (as today) or one global switch?
4. Should Rules and limits allow editing on this PC (with validation and the release window), or stay read-only?
5. Confirm the Kite token expiry time from Kite Connect's own documentation (D-004) before the page states it.

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-397.1 | Split the settings page into section components with a side list | `app/settings/page.jsx` → `components/settings/*` | one section mounted at a time; opens on Kite when it needs attention | vitest |
| T-397.2 | Kite three-step flow and wording fixes | `components/settings/KiteConnection.jsx` | the secret is never echoed; key hint only; dev-PC guard | vitest |
| T-397.3 | Registry rows with recommendation and enforcement; remove retired guardrails | `RulesAndLimits.jsx`, `settings_registry.yaml`, `lib/settings-overview.js` | grep finds no 1,500/2,500 guardrail rows; no 15:30 session_close | vitest + grep |
| T-397.4 | Data sources here, health only *Codex* | `DataSourceSelector.jsx` | no switch with one provider | vitest |
| T-397.5 | Wrapping everywhere | CSS | no horizontal scroll at 390/1366 | e2e |
