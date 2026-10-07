# T-394 App shell: trader and UX review

Date: 8 Oct 2026. Read: `docs/designs/T-394-app-shell.md`, `canvases/app-shell/project/*` (Main, Phone, States, Teaching, canvas.json), `app/layout.jsx`, `components/AppShell.jsx`, `components/HeaderStatus.jsx`, `lib/web-access.mjs`, `app/orchestrator/page.jsx`, `app/kite-callback/page.jsx`, `orchestrator/session_mode.py`, `alerts-fx.js`, `session_schedule.yaml`, `tokens.json`. Figures are DEMO.

## 1. Verdict: SHIP WITH CHANGES

The structure is right: one strip, one page name, a global critical banner, a read-only palette and a phone bottom bar. But the phase model loses the closing auction, which today's backend already reports. The Kite expiry and holiday tiles are wrong. The "pause while hidden" rule would silence a critical alert while the trader is in Kite. And two pages fall out of the navigation.

## 2. Must-fix

1. **Complete phase model.**
   - Why: §4 and States list PRE-OPEN, OPENING, IN SESSION, LAST HOUR, CLOSED. There is no auction phase, but `session_mode.py:35-36` already returns "Closing auction: index frozen, derivatives still trading". Nothing covers 06:00-09:00 either. The States lane says "PRE-OPEN 09:00-09:15", but FO pre-open is 09:00-09:08 (`session_schedule.yaml:92`). In §11, "15:20 expiry Tuesday: LAST HOUR · F&O to 15:40" hides the frozen spot and the 15:30 expiry instant (`:72`).
   - Change:
     - Add EARLY (06:00-09:00): "Kite token expired 06:00 · log in on the live PC".
     - Add AUCTION 15:15-15:35: "cash and index frozen · options trade to 15:40 · Zerodha MIS ~15:26 (R-38)".
     - After 15:35: "index close known · F&O to 15:40".
     - On expiry day: "expiring options settle on the 15:30 index close".
     - Define where LAST HOUR starts, from config.
2. **Honest Kite and data age.**
   - Why: the States tile "Kite expired 00:00" is wrong. The token expires at 06:00 the next day. On the dev PC the same tile is amber "EXPIRED", which is noise.
   - Why: "quotes 3 s" is the "newest quote age" while the strip polls every 15 s. The newest quote hides a stale one. At 15:20, CAS quotes cross `quote_stale_seconds` 120 and would read STALE when they are frozen by design.
   - Why: today's strip shows the data-source chip, with a warn tone for REMOTE data (`HeaderStatus.jsx:291`). §10 moves it off the strip.
   - Change:
     - Count the age up from the quote timestamp and show the oldest quote the page uses.
     - During the auction, read "frozen (auction)", not STALE.
     - On the dev PC: "dev PC · never logs in to Kite" (neutral).
     - Keep a pill whenever the data source is not Kite.
3. **Critical alerts while the tab is hidden, and one sound.**
   - Why: the trader works in the Kite tab, so MarketMind is hidden. If the shell poll pauses when hidden, a new STOP_HIT is never fetched. That also kills the hidden-tab title (`alerts-fx.js:363-368`).
   - Why: T-394.3 adds a separate `/monitor` read. That is a second poll, beside the desk's T-389.1 bus.
   - Why: `BroadcastChannel` is same-origin only. On this PC the desk is an iframe from :8001 (`orchestrator/page.jsx:9-12`), so the shell on :3000 and the desk cannot share a lock. The result is a double beep, or none.
   - Change:
     - Use one alerts source.
     - The tab that owns sound keeps polling alerts while hidden; all other tabs pause.
     - Either serve the desk same-origin (`/orchestrator-ui`) or have the desk hand sound to the shell.
     - Add a two-tab plus iframe e2e test.
4. **No page lost.**
   - Why: Development is in today's More menu (`AppShell.jsx:39`). It is missing from §2 and from the Main canvas `more` list. "Insight original" is in a §2 bullet but not in the canvas. The Phone More sheet omits Research lab.
   - Change: restore all three. List every route in §10, including `/kite-callback` and `/login`.
5. **The LAN rule follows the server, and credentials stay on the PC.**
   - Why: the server lifts read-only over HTTPS or with `MIA_WEB_PHONE_WRITES=allow` (`web-access.mjs:44,170`). A shell keyed on "LAN" alone would hide controls the server allows, or show "Read-only" when the session is not.
   - Why: `/kite-callback` falls back to showing the request token to paste (`kite-callback/page.jsx:11`). It is a GET, so it passes the LAN gate.
   - Change:
     - Render the pill and the controls from the server's read-only flag.
     - Make the Kite login link, the Settings credential forms and `/kite-callback` PC-only always, whatever the HTTPS state. Add them to `LAN_DENIED_PATHS` (`:126`) like the margins route.
6. **One owner for readiness.**
   - Why: T-397 draws its own Kite strip, and the dashboard pre-open card repeats the checks (T-395 must-fix 2).
   - Change: the strip shows one line, "Checks 6/7 · FAIL → Session and checks". It reads T-396's result and never recomputes it. Settings shows Kite detail, not a second state pill.
7. **Keyboard and targets.**
   - Why: there is no skip link past a sticky bar, strip and banner of two to three rows. The `g` shortcuts must be ignored while typing, and they do not reach inside the desk iframe. `role="menu"` needs arrow keys.
   - Why: the strip pill buttons measure about 23 px (`.pill` padding 2 px, 12 px text), and the phone banner "Show" is 32 px against a 44 px phone target.
   - Change:
     - Add "Skip to content" as the first focusable element.
     - Turn the More menu into a disclosure.
     - Make strip buttons at least 24 px and phone buttons at least 44 px.
8. **Teaching built for the shell.**
   - Why: `Teaching.dc.html` reuses desk content: "3 Evidence", a "+2.0 R net" review (the T-389 review computed +1.90 R), and stop-limit entry.
   - Change: teach the session phase, the auction freeze, quote age, Kite expiry at 06:00, SHADOW, read-only LAN, acknowledge vs approve, and Ctrl K.

## 3. Should-fix

- The status poll moves from 60 s to 15 s per tab. Elect one polling tab and broadcast its result. Recompute the phase at the boundaries the server returns (`opens_in_seconds`, `closes_in_seconds`).
- The banner "LTP 182.40 (184.00)" needs its age and the word "stop".
- "NIFTY 13th w OCT 25200 CE" is neither a Kite nor an NSE name. Use "NIFTY 13 OCT 25200 CE (weekly)".
- Clickable pills (Learn, Tour, Refresh) look the same as status pills. Give them a button style.
- `layout.jsx:6` title "Athena Market Intelligence" goes, per §3.
- `role="alert"` on the sticky banner should announce once per alert, not on every route change.

## 4. Domain and accessibility errors

- "Kite expired 00:00" (States). The correct time is 06:00 next day (kite.trade/docs/connect/v3/user/).
- "Holiday · next session Mon 19 Oct" (States). 20 Oct is the Tuesday holiday (`market_calendar.json:14`), so the next session is Wed 21 Oct.
- "PRE-OPEN 09:00-09:15". FO pre-open is 09:00-09:08 (`session_schedule.yaml:92`).
- No auction phase (`session_schedule.yaml:77,102`; `session_mode.py:36`).
- Contrast passes: textMuted on surface2 is 7.56:1, textDim on surface1 6.07:1, light textDim on surface2 4.96:1, critical on criticalBg 6.71:1, light decide on surface2 5.93:1.
- Pill border `line` on surface1 is 1.37:1. Below the 3:1 for UI components, this matters only once must-fix 7 makes the pills distinguishable buttons.
- The Kite dots ok and action are 1.08:1 against each other. That is acceptable only because the words change.
- Correct: "Wed 7 Oct"; "F&O to 15:40"; entries to 14:45; release window 15:45-20:00; NIFTY weekly moved to Mon 19 Oct.

## 5. Keep

- One page name and one strip, which replace five health displays.
- The phase comes from the calendar, "never open" on failure, and UNVERIFIED means no new alerts.
- The palette is read-only: no action results, Esc returns focus.
- Write controls are not rendered on a read-only session. Copy still works.
- The phone bottom bar has 56 px targets.
- Sound comes from one tab, and the phone never sounds.
- `/fno`, `/signals` and `/analysis` redirect.
