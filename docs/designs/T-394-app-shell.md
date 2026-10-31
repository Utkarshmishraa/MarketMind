# T-394: App shell (navigation, status strip, banner, phone)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only. Revised 8 Oct 2026 after the trader
and UX review (`docs/reviews/2026-10/ux-T-394-review.md`): complete phase model, honest Kite and quote age, alerts
while hidden, no page lost, server-driven read-only, one owner for readiness, keyboard and targets, shell teaching.
Canvas: `docs/designs/canvases/app-shell/` (`Main`, `Phone`, `States`, `Teaching`). Uses T-393 tokens and components.

## 0. Summary

1. **Navigation by job, not by history.** The primary bar has two groups:
   - **Trade:** Desk, Personal trades.
   - **Market:** Market insight, Dashboard, Live chart, News.

   Everything else sits under **More**, in three groups:
   - **Review:** Portfolio, Research lab.
   - **Set-up:** Session and checks, Settings.
   - **System:** System links (with the audit and ledger sections), Batch jobs, Insight original (comparison),
     Development*, UX designs*, AIAD ↗* (* this PC only).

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
More:         Review: Portfolio · Research lab │ Set-up: Session and checks · Settings │ System: System links (audit, ledger) · Batch jobs · Insight original · Development* · UX designs* · AIAD ↗*
              (* this PC only)
```

- The Desk link carries a critical marker (a filled square) while a critical alert is unacknowledged.
- Session and checks becomes a pre-open view. The strip links to it while any pre-open check FAILs, so it no longer
  occupies the first nav slot all day.
- `/audit` and `/ledger-maintenance` become sections of System. `/fno`, `/signals` and `/analysis` are removed from
  the name table and redirect to the Dashboard. `/insight` (the original embed) moves under System → "Insight original (comparison)".
- More is a **disclosure** (a button with `aria-expanded` and a list of links), not `role="menu"`; Esc closes it and
  returns focus to More.
- Keyboard: "Skip to content" is the first focusable element. `g d` desk, `g t` trades, `g i` insight, `g h`
  dashboard, `g c` chart, `g n` news, `Ctrl K` palette, `?` help. Shortcuts are ignored while typing (input,
  textarea, select, contenteditable) and do not reach inside the desk iframe (the help says so).

## 3. Page name rule

The page name appears **once**, in the strip. Pages carry no visible title of their own; the Orchestrator brand and
the client PageHeader title are removed (this fixes the 7 Oct duplicate-title complaint). The browser tab title is
"Page · MarketMind", prefixed with `(n)` while critical alerts are unacknowledged.

## 4. Status strip

| Item | Content | Source |
|---|---|---|
| Page name | one word or two | route table |
| Phase | EARLY (06:00-09:00: "yesterday's Kite token ended 06:00 · log in on the live PC") / PRE-OPEN (09:00-09:15 cash; F&O pre-open 09:00-09:08) / OPENING (quiet, 09:15-09:30) / CONTINUOUS ("entries to 14:45", after 14:45 "entries closed 14:45 · plan exit 15:15") / AUCTION 15:15-15:35 ("cash and index frozen · options trade to 15:40 · Zerodha MIS ~15:26") / AFTER AUCTION 15:35-15:40 ("index close known · F&O to 15:40") / CLOSED / HOLIDAY / UNVERIFIED. On expiry day: "expiring options: expiry instant 15:30, settle on the official index close (known 15:35)". LAST HOUR is not shown: no config key says where it starts | `/api/orchestrator/session/mode` (`session_mode.py` already reports the closing auction); `session_schedule.yaml` era NSE-CAS-2026-08; `risk.yaml`; `early_exit.yaml`; `broker_rules.yaml`; never the browser clock alone |
| Readiness | one line "Checks 6/7 · FAIL → Session and checks" while any pre-open check FAILs; read from T-396's result, never recomputed | T-396 |
| Clock | `11:42:07 IST · Wed 7 Oct` | browser, IST |
| Kite | logged in at HH:MM · oldest quote N s (counted up from the quote timestamp, the OLDEST quote the page uses) / "quotes frozen (auction)" 15:15-15:35, never STALE / expired (token ends 06:00) / dev PC: "dev PC · never logs in to Kite" (neutral) | Athena `/broker/kite/status` + quote timestamps |
| Data source | a pill whenever any data family is not Kite ("Data: REMOTE …", warn tone) | `HeaderStatus.jsx` data-source chip, kept |
| Mode | SHADOW · forwarding OFF · no orders (glossary button) | Orchestrator settings overview |
| Device | Read-only (LAN) · this device does not sound; shown, and write controls hidden, only from the server's read-only flag (HTTPS or `MIA_WEB_PHONE_WRITES=allow` lifts it) | `lib/web-access.mjs` |
| Controls | Learn ON/OFF · Tour · Refresh (age) · Comfort/Compact | shell |

The strip polls **once** for every page (session mode, Kite status, health). One shared hook pauses while the tab is
hidden, **except alerts in the tab that owns sound** (section 5). This replaces the Dashboard KPI "System" dots, the Orchestrator provider pills and the Session control pills,
which are three of the five health displays.

## 5. Banner slot (global)

- **CRITICAL** on a held trade, on every page: one line with "Show on the desk" and "Acknowledge" (not offered over the LAN).
- **Stale Kite** (amber), **TEST/DEMO** (hatched), **Read-only** (blue), and **Release in progress** (only in the release window).
- **One alerts source:** the desk's T-389.1 alerts bus; the shell adds no second `/monitor` poll.
- **Sound ownership:** one tab plays sound, the desk tab if it is open, otherwise the most recently focused tab. The
  owner **keeps polling alerts while hidden** (the trader works in the Kite tab), so a new STOP_HIT still sounds and
  the hidden-tab title (`alerts-fx.js`) still changes; every other tab pauses. `BroadcastChannel` is same-origin
  only and the desk is an iframe from :8001, so either the desk is served same-origin (`/orchestrator-ui`) or the
  desk hands sound to the shell. An e2e test covers two tabs plus the iframe: exactly one beep.
- The banner reads "contract · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision" and is announced once
  per new alert, not on every route change.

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
- The pill and the controls follow the server's read-only flag, never "is this the LAN".
- The Kite login link, the Settings credential forms and `/kite-callback` (it can show a request token) are
  **PC-only on every remote session, HTTPS or not** (`LAN_DENIED_ROUTES` / `LAN_DENIED_PAGES`, like the margins route).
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
| More: Development, UX designs, AIAD | More → System (this PC only); phone More sheet lists every More item it may show (Research lab included) |
| Density toggle | strip |
| Log out | bar (LAN only), phone More sheet |
| Hamburger menu < 1340 px | the bar wraps its two groups; hamburger below 780 px only; phone bottom bar |
| HeaderStatus: page name, session chip, Kite chip, data-source chip, read-only chip, clock, refresh | the strip; the data-source chip stays on the strip whenever a source is not Kite (detail in Settings → Market data sources) |
| CardGuide "?" popover | the Tour button + glossary |
| `OTHER_PAGES` (`/audit`, `/ledger-maintenance`, `/fno`, `/signals`, `/analysis`, `/chat`) | System sections; redirects to the Dashboard; `/chat` → AIAD this PC only |
| Login page ("Market Inteli Assist") | "MarketMind · home Wi-Fi access", the same tokens |
| `layout.jsx` title "Athena Market Intelligence" | "Page · MarketMind" (section 3) |

Every route (21 pages in `app/`, none dropped): `/` (Dashboard), `/dashboard`, `/orchestrator` (Desk),
`/personal-trades`, `/market-insight`, `/chart`, `/news`, `/portfolio`, `/backtesting` (Research lab), `/session`,
`/settings`, `/system`, `/batches`, `/insight` (original, comparison), `/development`*, `/ux-designs`*, `/audit` and
`/ledger-maintenance` (sections of System), `/chat` (→ AIAD, this PC only), `/kite-callback` (PC-only, keeps its own
heading), `/login` (LAN sign-in). Names only, no page: `/fno`, `/signals`, `/analysis` (open question 5).

## 11. Trader's checklist

- From any page, can the trader see in one glance that a held trade needs action? Yes: the global banner and the
  Desk marker.
- Data age and source? Yes: Kite quote age in the strip; each page shows its own ages.
- Certainty or advice? None in the shell.
- **09:16:** the phase reads OPENING (quiet).
- **15:20 on expiry Tuesday:** AUCTION 15:15-15:35 · cash and index frozen · options trade to 15:40 · expiring options:
  expiry instant 15:30, settle on the official index close (known 15:35); the Kite pill reads "quotes frozen
  (auction)"; the desk link shows the marker for time exits (plan exit 15:15 passed).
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
| T-394.3 | Global critical banner + sound lock | new `components/ShellBanner.jsx`; reads the desk's T-389.1 alerts bus (no second poll) | banner on every page; the sound owner polls alerts while hidden; one tab sounds; desk same-origin or hands sound over | vitest + e2e two tabs + the desk iframe |
| T-394.4 | Page name rule: remove in-page titles | `components/ui/PageHeader.jsx`, pages, `core/orchestrator/dashboard/index.html` brand | one name per page | e2e text check |
| T-394.5 | Command palette (read-only) | new `components/CommandPalette.jsx` | no action results; Esc returns focus | vitest |
| T-394.6 | LAN mode: no write controls rendered; LAN-reachable system links *Codex* | `lib/web-access.mjs`, `SystemLinks.jsx`, `system_controller.py` | no 127.0.0.1 link on a LAN session | e2e via the gateway |
| T-394.7 | Phone bottom bar and More sheet | AppShell CSS | 390x844: no horizontal scroll | e2e |
| T-394.8 | Route clean-up *Codex* | `app/fno`, `app/signals`, `app/analysis`, `OTHER_PAGES` | redirects; names table trimmed | vitest |
