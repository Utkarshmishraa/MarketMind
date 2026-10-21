# MarketMind: current state (one document, read top to bottom)

Updated 21 Oct 2026, night. **The single read-through document.** The owner, 21 Oct: "don't create many documentation
files, try to keep all details together so one can read through for entire details". Session notes and hand-offs go
into this file. Do not start a new file for them. Ticket detail lives only in the task database
(`python scripts/tasks.py list|show`, or the Development page). This file never copies ticket rows.

Contents:
1. Tonight's checklist (until the 08:15 freeze)
2. What runs today
3. What changed on 20–21 Oct (version 1)
4. Open problems
5. Design: services on demand
6. How progress is tracked
7. Rules
8. Where everything else is
9. Old docs that are wrong

---

## 1. Tonight's checklist: 21 Oct night → 22 Oct 08:15 IST freeze

22 Oct is a trading day. Nothing is built or deployed between 08:15 and 15:45.

| # | Item | State |
|---|---|---|
| 1 | Top bar and footer cut their contents (desktop bar 36 px, footer 28 px) | Built, test t1170 |
| 2 | Phone needed 50% zoom: the page now fills the screen under a pinned bar, the footer sits below it; System card no longer jumps | Built, test t1171 |
| 3 | Architecture: five-domain gap audit against the 21 Oct spec, plan and 23 tickets | Done: `docs/architecture/target-2026-10/README.md` "Gap audit and plan" |
| 4 | Architecture safe steps: candle-history cache, per-row chain freshness, dropped-tick gap refill, decision and Desk log lines, guard tests, one-owner-per-domain table in `docs/ARCHITECTURE.md` | Built, tests written |
| 5 | Services on demand: AI off by default (`mm ai on/off`), measured memory limits, Ollama unloads at the window end | Built, tests written |
| 6 | Decisions service memory growth during the session: bounded observed-signal memory, lighter price bars | Built; connection-pool part deferred |
| 7 | A click before the page finished loading was lost, so alert sound needed a second click | Built, new test |
| 8 | One commit, then the full gate (all tests run there), push develop and PR after 06:00 | Waiting for Docker Desktop to be running |
| 9 | Owner decisions: Desk = system alerts only (T-1184), remove Telegram forwarder, one candle owner, retire the server risk gate, v1 pages, service token | Owner |

Not tonight: building the on-demand services (they need the owner's OK and a full gate), the Ollama time limit
(T-1169, needs the owner's OK), and the NSE bhavcopy download (T-824 part 2, approved, not started).

---

## 2. What runs today

- **Machine:** the PC `utkarsh-1`, running Docker Desktop (WSL2 backend). Data lives in `D:\MarketMind\local-data\docker`.
- **Address:** only the web app is published: `http://localhost:3300` locally, and the Tailscale HTTPS address for
  private remote use (`docs/DOCKER-LOCAL.md`).
- **Services (9 containers):**

  | Container | Job |
  |---|---|
  | web | the app pages |
  | server | page API and settings |
  | decisions | Orchestrator: ideas, risk, Desk alerts |
  | tracker | personal trades |
  | insight-data | Kite market data, OI, indices |
  | signal-engine | live scans |
  | jobs | scheduler, nightly batch, backtests |
  | aiad | AI analysis |
  | aiad-web | AI app pages |

  Ollama (local Qwen) runs on Windows, outside Docker.
- **Code:**
  - `main` is `b7c9c4fe` (PR #82 merged, tag `version1` on `67224c2d`).
  - `develop` is ahead with `c1d6133a` (/health fix) and `ef20b0c1` (architecture reference). Both are in PR #83,
    which is open and waiting for the owner.
- **Release:**
  1. Run the full gate on the exact commit: `scripts/run-gate.sh`, about 5 min.
  2. Push develop and open a develop → main PR. The owner merges it.
  3. Deploy with `.\scripts\mm.ps1 deploy <sha>`. It runs a browser smoke check and rolls back by itself if that fails.
  4. Every command is listed in `docs/COMMANDS.md`.
- **Target architecture:** the owner's diagrams and spec of 21 Oct (`docs/architecture/target-2026-10/`, also linked at
  the top of the Development page). Every board meeting and review checks work against them.

---

## 3. What changed on 20–21 Oct (version 1)

**Release safety**
- 31 of Codex's tickets were gated and shipped in one release.
- Deploys run a smoke check and roll back by themselves. The rollback happened twice for real, and both times it worked.
- A one-service hotfix lane exists for market hours, and market-data capture keeps running through any deploy.
- The gate sizes itself from the exchange calendar and takes about 5 min.
- The separate dev stack (`mm dev up`) cannot touch production or its Kite session.
- Containers have plain names, and Docker logs are one sentence per line.
- Housekeeping:
  - A 16:30 cleanup removes unused images.
  - The watchdog checks every minute. It catches runaway processes and restores ports that stop answering.

**Owner-reported fixes**
- The jobs container no longer burns 200–400% CPU after a deploy. It runs one backtest rebuild at a time, at the
  lowest priority, and stops at the open.
- The F&O ban list sits under the Kite login on System.
- System settings no longer jump from Kite to Rules. This was a recurring bug, fixed at its root.
- The desktop app installs, so alert sound no longer needs a click on every load.

**Layout (owner approved)**
- One top bar:
  - left: MarketMind and the page tabs;
  - right: session, Kite, Kite WebSocket, sound, alerts and the clock.
- Mode, data source, readiness and controls sit in the footer. Pages no longer repeat these chips.
- Charts:
  - Range and timeframe are dropdowns; indicators, levels and Show are toolbar menus.
  - With two charts open, a clicked level no longer locks the price axis after a symbol change.
  - The second chart follows the toolbar timeframe, and both scroll together with the main chart leading.
  - A Sessions switch hides the day markers.

**Kite API usage:** every Kite call from every service is counted per family and per minute. System shows each family
against Kite's documented limits. The busiest live minute was candle history at 70% during start-up.

**Insight Index move (recurring):** clicking through the indices no longer collapses the OI ladder column or moves the
page (measured layout shift was 0.55). The last ladder stays, dimmed and labelled, until the next one arrives.

**Removed:**
- the remote Fyers-backed Insight provider and its setting `INSIGHT_API_BASE_URL`;
- the duplicate health probe of the same service, and the unused Fyers adapter.

The Orchestrator now reads Insight through one setting, `INSIGHT_DATA_BASE_URL`. Decisions are unchanged.
A leftover line made `/health` fail on every call; it was fixed in `c1d6133a` (PR #83).

**RAM (21 Oct):**
- With Docker, WSL and Chrome closed, RAM was still at 49%. The cause: Ollama kept qwen3:8b loaded with about 10 GB.
- After unloading it: RAM 42%, free memory 15.9 → 18.2 GB.
- Root cause: inside the market window the AI session keeps the model loaded with no end time. The old WSL timer that
  unloaded it has no Docker equivalent.
- Fix proposed in T-1169: keep the model only until the window closes. It waits for the owner's OK.

**Lessons**
- A drive-wide `find /` held 8.9 million handles and 6 GB of kernel memory. Search inside the repository only.
- Screenshots must come from the gate's own rendering, not a quick test copy.
- An interaction test must measure what actually broke (column widths, not only card heights) and must fail on the old code.
- `/dev/shm` in WSL is wiped between sessions, so test builds live on the WSL disk (`/root/mm-e2e`).
- Run the full gate before saying "done". A subset missed 9 failures.

---

## 4. Open problems

- **Top bar and footer cut their contents.**
  - Measured with Playwright on every page: at desktop widths (1280 px and wider) 19–23 items sat outside the 28 px bar.
    Their content needs 34–38 px.
  - Fixed: the bar is now 40 px and the footer 32 px. `tests/e2e/t1170-shell-fit.spec.ts` checks 10 pages at
    360, 390, 412, 768, 1024, 1280, 1366, 1536 and 1920 px wide.
  - Each check: nothing sticks out of the bar or footer, nothing scrolls inside them, and the page is never wider than
    the screen.
- **Phone needs 50% zoom (owner, 21 Oct, Chrome on a phone).**
  - Test data at 360–412 px fits on all ten pages.
  - Likely causes, all from real data:
    - wide tables (several have a minimum width of 560–1080 px);
    - the embedded Desk frame;
    - the phone's large-text setting.
  - Next step: a screenshot and the page name from the owner. Then build phone-width fixtures with realistic data and
    fix each page with proper media queries, so tables scroll inside their own card rather than widening the page.
  - The fit test above becomes the rule that keeps it fixed.
- **Ollama never unloads in the market window.** T-1169, waiting for the owner.
- **Still needs a live session:** the two-chart fix and the Sessions switch, in a session with an option idea.
- **Long-standing items** are on the board: the T-375 strict-xfail defects, option tracking versus the INTRADAY label,
  and the T-350 crashes. Run `python scripts/tasks.py list`.

---

## 5. Design: services on demand (owner, 21 Oct: "every service should be on need basis, without losing the system when it's needed")

**Today:** all 9 containers start with Docker and restart forever. Only the jobs container has a limit (6 GB, 4 CPUs).
Ollama keeps a model loaded with no end time. Nothing is ever idle, so the PC carries the full load all day.

**Rule:**
- A service runs only when something needs it.
- Anything a trade decision depends on is never "on demand" during market hours. Losing it fails closed with a
  visible alert, never silently.

### Tier 1: always on in market hours, 08:30–16:00 on trading days

These run the trading day: web, server, decisions, tracker, insight-data and signal-engine.

- Each gets a memory and CPU limit sized from a week of measured peaks, plus a health check. A failed check restarts
  the service and shows on System.
- **Outside market hours** they keep running, but idle:
  - the signal engine pauses its scans;
  - insight-data drops the live WebSocket after the evening capture;
  - the web app stays up, so the owner can always open it.

  The core is never stopped, because a cold start before the open is the riskiest moment of the day.

### Tier 2: scheduled — the jobs container (nightly batch, backtests, snapshots)

- It runs its work in the night window (about 01:30–04:30) and stays idle during market hours.
- It already stops heavy rebuilds at the open. The design adds a hard rule: a job that would overlap 08:15–15:45 waits
  for the next night.
- Keep the 6 GB / 4 CPU limit.

### Tier 3: on demand — aiad, aiad-web and Ollama

AIAD is optional by the architecture: MIA trades without it.

- **Off by default** (a compose profile). Starting it:
  - the owner presses "Start AI" on System, or runs `mm ai on`;
  - or the morning check starts it when the machine opts in (`AIAD_ANALYSIS_PROVIDERS`).
- **Stops by itself** after 30 idle minutes. Ollama unloads its model at the end of the window or after idle
  (T-1169), so the 10 GB returns to Windows.
- **When it is off:** every AI panel says "AI is off: start it on System" instead of an error. No decision waits on it.

### How nothing is lost

1. Tier-1 health is checked every minute by the watchdog. Any unhealthy service raises one System alert and one Desk
   system alert.
2. Restart is automatic. Market-data capture survives deploys and restarts, as it does today.
3. Starting on demand uses the same deploy script, so a started service is the same gated image as production.
4. The morning check (before 09:00) proves that every tier-1 service is up and healthy. It fails closed: a NO-GO
   alert, never a silent start.

### Expected gain

- Ollama: about 10 GB back outside AI use.
- AIAD: about 1–2 GB.
- Idle scanning outside market hours costs no CPU.

To be measured after the change.

### Order of work, after the owner's OK

1. T-1169: the Ollama time limit.
2. Limits on tier 1, from measured peaks.
3. The AIAD compose profile, plus `mm ai on/off` and the System button.
4. Idle mode for tier 1 outside market hours.

Each step has its own ticket, test and gate.

---

## 6. How progress is tracked (owner, 21 Oct: "how to keep asking you how much work is done, can we have a checklist")

There is no new tool. Use the three that already exist:

1. **During a session:** the task list the app pins under Claude's latest message shows each step as done, in
   progress or pending.
2. **Across sessions:** the Development page, and `python scripts/tasks.py list`, show every ticket with its status:
   - TODO
   - IN PROGRESS
   - IN REVIEW, with the commit
   - DONE, with live evidence
3. **Tonight / today:** §1 of this file is the checklist. Claude updates it at the end of every session.

---

## 7. Rules (full reasons in `docs/DECISIONS.md` and `CLAUDE.md`)

- **Trading safety:**
  - MarketMind never places, changes or cancels a broker order.
  - AI never approves, sizes or executes a trade.
- **Secrets:** they stay on the machine. Never read, print, log or commit them.
- **Safe defaults:** SHADOW mode, observe-only signals, Orchestrator approval first.
  Personal limits advise and never block.
- **Honest data:** demo and replay data are always labelled.
- **Change freeze:** 08:15–15:45 IST on trading days. No heavy runs in market hours.
- **Releases:** the full gate runs on the exact commit before any deploy. PRs go develop → main, and the owner merges.
  Never `--no-verify`.
- **UI changes:** each one ships with a Playwright test that fails on the old behaviour. A screenshot update needs a
  stated reason in `tests/e2e/README.md`.
- **Tooling:** analyse before adding any tool, connector or setting, even when asked.
- **Dev machine:** it never logs in to Kite.

---

## 8. Where everything else is

| Need | File |
|---|---|
| Every command | `docs/COMMANDS.md` |
| Tickets | `python scripts/tasks.py`; the Development page; `docs/BOARD.md` (generated) |
| Target architecture | `docs/architecture/target-2026-10/` |
| Decisions and their reasons | `docs/DECISIONS.md` |
| Docker runtime | `docs/DOCKER-LOCAL.md` |
| Day-to-day operations | `docs/OPERATIONS.md` |
| Moving machines | `docs/MIGRATION_CHECKLIST.md` |

The older hand-off blocks of 7–16 Oct were removed from this file, because they describe the retired WSL/systemd
runtime. They remain in git history (`git log -p docs/CURRENT_STATE.md`).

---

## 9. Old docs that are wrong (do not trust the older doc)

| Doc | Says | Reality |
|---|---|---|
| `mia/CLAUDE.md`, `mia/AGENTS.md`, `mia/SKILL.md` | work in `Market Inteli Assist` on `enable-notification`, tracker `docs/PROJECT_TRACKER.md` | this repository, `develop`, the task database |
| `mia/SERVICE_RESPONSIBILITIES.md` (2 Oct) | Insight is Fyers-backed; Tracker not built | Insight is Kite-built (`insight_data`), and the Fyers provider was removed 21 Oct; Tracker is live |
| Old notes, runbooks of 6–9 Oct | WSL/systemd stack, `marketmind update`, `Launch-MarketMind.cmd`, port 3000 | Docker Desktop, `scripts/mm.ps1`, port 3300 |
| Morning check "YOUR LIMITS AT A GLANCE" (old) | fixed rupee limits per trade/day | 1R from Kite start-of-day cash (T-400); personal limits advise, never block (D-006) |
