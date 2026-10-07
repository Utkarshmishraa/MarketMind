# T-394: App shell (navigation, status strip, banner, phone)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/app-shell/` (`Main`, `Phone`, `States`, `Teaching`). Uses T-393 tokens and components.

## 0. Summary

1. **Navigation by job, not by history.** The primary bar has two groups:
   - **Trade:** Desk, Personal trades.
   - **Market:** Market insight, Dashboard, Live chart, News.

   Everything else sits under **More**, in three groups:
   - **Review:** Portfolio, Research lab.
   - **Set-up:** Session and checks, Settings.
   - **System:** System links, Batch jobs, Audit and ledger, UX designs, AIAD ↗.

   Today there are 10 primary links plus 6 under More, and the bar collapses into a hamburger below 1340 px.
2. **One status strip for every page.** It holds:
   - the page name, once
   - the session phase, from the exchange calendar
   - the IST clock
   - the Kite login state and the quote age
   - the mode (SHADOW, forwarding OFF, no orders)
   - Read-only (LAN) when that applies
   - Learn, Tour, the single Refresh, and density
3. **A global critical banner.** A CRITICAL alert on a trade you hold shows on every page with "Show on the desk". Sound plays from one tab only.
4. **Go to or find (Ctrl K).** A read-only command palette for pages, symbols (opens the right desk row, chart or Insight strike) and glossary terms. It is justified by about 25 routes and a keyboard-first trader. It never approves, acknowledges or changes anything.
5. **Phone.** A bottom bar with Desk, Trades, Insight and More (as a sheet). The strip folds into two lines. Write controls are not rendered at all. Copy still works.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | The bar mixes jobs and history: Session control first, Orchestrator fifth, Settings alone | `components/AppShell.jsx` PRIMARY_GROUPS |
| P2 | Four applications, 13 nav entries; one position drawn on five pages | `04-ui-ux.md` section 1, 3.1 |
| P3 | Dead or redirect routes are still named: `/audit` and `/ledger-maintenance` redirect to `/settings`; `/fno`, `/signals` and `/analysis` have no page (likely 404) | inventory 8 Oct; `AppShell.jsx OTHER_PAGES` |
| P4 | The brand says "Athena"; the product is MarketMind (D-25), and the login screen says "Market Inteli Assist" | `AppShell.jsx`, `app/login/page.jsx` |
| P5 | `localOnly` only hides links; System links lists `127.0.0.1` URLs that are broken on a phone; `/chat` dead-ends on a phone | `system_controller.py:52-75`; `lib/aiad.js`; `17-ui-audit-athena.md:18` |
| P6 | Five health displays and three SHADOW/forwarding displays | `04-ui-ux.md:112-113` |
| P7 | On the phone the nav scrolls sideways with 10 of 13 items off-screen (A-10); the hamburger kicks in below 1340 px on the desktop | `04-ui-ux.md:91`; AppShell CSS |
| P8 | A critical stop alert is visible only on the Orchestrator page | `alerts-fx.js` lives in the dashboard |

## 2. Navigation (information architecture)

```
Primary bar:  [MarketMind]  Trade: Desk · Personal trades │ Market: Market insight · Dashboard · Live chart · News │ More ▾   [Go to or find… Ctrl K]
More:         Review: Portfolio · Research lab │ Set-up: Session and checks · Settings │ System: System (links, batch jobs, audit, ledger) · UX designs* · AIAD ↗*
              (* this PC only)
```

- The Desk link carries a critical marker (a filled square) while a critical alert is unacknowledged.
- Session and checks becomes a pre-open view. The strip links to it while any pre-open check FAILs, so it no longer
  occupies the first nav slot all day.
- `/audit` and `/ledger-maintenance` become sections of System. `/fno`, `/signals` and `/analysis` are removed from
  the name table and redirect to the Dashboard. `/insight` (the original embed) moves under System → "Insight original (comparison)".
- Keyboard: `g d` desk, `g t` trades, `g i` insight, `g h` dashboard, `g c` chart, `g n` news, `Ctrl K` palette, `?` help.

## 3. Page name rule

The page name appears **once**, in the strip. Pages carry no visible title of their own; the Orchestrator brand and
the client PageHeader title are removed (this fixes the 7 Oct duplicate-title complaint). The browser tab title is
"Page · MarketMind", prefixed with `(n)` while critical alerts are unacknowledged.

## 4. Status strip

| Item | Content | Source |
|---|---|---|
| Page name | one word or two | route table |
| Phase | PRE-OPEN / OPENING (quiet) / IN SESSION / LAST HOUR / CLOSED / HOLIDAY / UNVERIFIED, with the next boundary ("entries to 14:45 · F&O to 15:40") | `/api/orchestrator/session/mode`; `session_schedule.yaml`; never the browser clock alone |
| Clock | `11:42:07 IST · Wed 7 Oct` | browser, IST |
| Kite | logged in at HH:MM · quotes N s / expired / not on this PC | Athena `/broker/kite/status` + quote age |
| Mode | SHADOW · forwarding OFF · no orders (glossary button) | Orchestrator settings overview |
| Device | Read-only (LAN) · this device does not sound | web-access session |
| Controls | Learn ON/OFF · Tour · Refresh (age) · Comfort/Compact | shell |

The strip polls **once** for every page (session mode, Kite status, health). One shared hook pauses while the tab is
hidden. This replaces the Dashboard KPI "System" dots, the Orchestrator provider pills and the Session control pills,
which are three of the five health displays.

## 5. Banner slot (global)

- **CRITICAL** on a held trade, on every page: one line with "Show on the desk" and "Acknowledge" (not offered over the LAN).
- **Stale Kite** (amber), **TEST/DEMO** (hatched), **Read-only** (blue), and **Release in progress** (only in the release window).
- **Sound ownership:** one tab plays sound, the desk tab if it is open, otherwise the most recently focused tab.
  This uses a `BroadcastChannel` lock, so two tabs never double-beep.

## 6. Go to or find (Ctrl K)

- Searches three indexes held in memory: routes, symbols (the open trades, today's ideas, NIFTY 50 constituents and
  the indices), and glossary terms. Nothing is fetched while the user types.
- Results open the desk row for a held contract, the Live chart for a stock, the Insight question and strike for an
  option, or the glossary card for a term.
- Read-only: there are no action results (no "approve", no "ack"). Esc closes it. It is a modal dialog with
  `aria-modal`, and focus returns to its trigger.

## 7. LAN read-only mode and phone

- Over the LAN, write controls are **not rendered** (rather than shown disabled); the server already refuses them
  with HTTP 403 (T-381). Copy to the clipboard is allowed.
- Log out is shown. UX designs, Development and AIAD are hidden, and their routes return a friendly "this PC only" page.
- System links shows LAN-reachable URLs (`http://<lan-host>:3010/...`) or "this PC only" instead of `127.0.0.1` links.
- Phone: a bottom bar with Desk · Trades · Insight · More (sheet). The strip folds into two lines (page name and
  clock; Kite age, SHADOW, read-only, DEMO). The critical banner sits above the content.

## 8. Teaching

The shell owns Learn mode (one switch for the whole app), the Tour button (page-specific tour), glossary search
in the palette, and "why?" on every strip pill (phase, Kite age, SHADOW, read-only). For example: "SHADOW: signals
are recorded and analysed; nothing is sent to Telegram and nothing is traded. It cannot be changed from a page."

## 9. Performance budget

- One shared status poll every 15 s (session mode, Kite status, health), paused while hidden. The separate per-page
  health calls are removed.
- The palette index is built from data already loaded (routes, the desk payload, the constituents list).
- The shell renders in under 50 ms on route change: no shell refetch, only the page body.

## 10. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Brand "Athena" | "MarketMind" |
| Primary: Session control | More → Set-up → Session and checks (+ a strip link when a pre-open check fails) |
| Primary: Personal trades, Dashboard, Market insights, Orchestrator, News | Trade / Market groups (Orchestrator renamed Desk) |
| Primary: Portfolio, Research lab | More → Review |
| Primary: Live chart | Market group |
| Primary: Settings | More → Set-up (also the gear in the palette) |
| More: Insight original | More → System → Insight original (comparison) |
| More: System links, Batch jobs | More → System |
| More: Development, UX designs, AIAD | More → System (this PC only) |
| Density toggle | strip |
| Log out | bar (LAN only), phone More sheet |
| Hamburger menu < 1340 px | the bar wraps its two groups; hamburger below 780 px only; phone bottom bar |
| HeaderStatus: page name, session chip, Kite chip, data-source chip, read-only chip, clock, refresh | the strip (data-source chip moves to Settings → Market data sources, and to "why?" on the Kite pill) |
| CardGuide "?" popover | the Tour button + glossary |
| `OTHER_PAGES` (`/audit`, `/ledger-maintenance`, `/fno`, `/signals`, `/analysis`, `/chat`) | System sections; redirects to the Dashboard; `/chat` → AIAD this PC only |
| Login page ("Market Inteli Assist") | "MarketMind · home Wi-Fi access", the same tokens |

## 11. Trader's checklist

- From any page, can the trader see in one glance that a held trade needs action? Yes: the global banner and the
  Desk marker.
- Data age and source? Yes: Kite quote age in the strip; each page shows its own ages.
- Certainty or advice? None in the shell.
- **09:16:** the phase reads OPENING (quiet).
- **15:20 on expiry Tuesday:** LAST HOUR · plan exit 15:15 passed · F&O to 15:40; the desk link shows the marker for time exits.
- **Kite stale:** the Kite pill turns amber with the age, and the banner explains it.

## 12. Open questions (5)

1. Rename the Orchestrator tab to "Desk" in the navigation (the page can keep "Orchestrator desk" in its tour)?
2. Is "Session and checks" under More acceptable, given the strip links to it whenever a pre-open check fails?
3. Should the global critical banner also make the sound on non-desk pages, or only on the desk tab?
4. Is the command palette wanted now, or after the main pages are rebuilt?
5. May `/fno`, `/signals` and `/analysis` be removed (they have no page today)?

## 13. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-394.1 | Nav groups and More sections | `components/AppShell.jsx` | the groups of section 2; no hamburger above 780 px at 1366 | vitest + e2e at 1366/1920 |
| T-394.2 | Strip with the shared status hook | `components/HeaderStatus.jsx`, new `lib/use-shell-status.js` | one poll per 15 s, paused while hidden | vitest |
| T-394.3 | Global critical banner + sound lock | new `components/ShellBanner.jsx`; reads `/monitor` alerts summary | banner on every page; one tab sounds | vitest + e2e two tabs |
| T-394.4 | Page name rule: remove in-page titles | `components/ui/PageHeader.jsx`, pages, `mia/orchestrator/dashboard/index.html` brand | one name per page | e2e text check |
| T-394.5 | Command palette (read-only) | new `components/CommandPalette.jsx` | no action results; Esc returns focus | vitest |
| T-394.6 | LAN mode: no write controls rendered; LAN-reachable system links *Codex* | `lib/web-access.mjs`, `SystemLinks.jsx`, `system_controller.py` | no 127.0.0.1 link on a LAN session | e2e via the gateway |
| T-394.7 | Phone bottom bar and More sheet | AppShell CSS | 390x844: no horizontal scroll | e2e |
| T-394.8 | Route clean-up *Codex* | `app/fno`, `app/signals`, `app/analysis`, `OTHER_PAGES` | redirects; names table trimmed | vitest |
