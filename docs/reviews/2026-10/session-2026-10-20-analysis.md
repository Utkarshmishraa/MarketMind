# Session analysis: 20–21 Oct 2026 (Claude) — version 1 cut

Plain-language review of the 20–21 Oct session, written when the owner asked to mark the code as **version 1** before
phase 2. Every claim below is backed by a commit, a gate log (`local-data/gate-logs/<sha>`) or a live check.

## 1. What was delivered

**Integration and release safety (morning, 20 Oct)**
- 31 of Codex's validated tickets were merged, gated and deployed in one release (`f4404c3e`).
- Deploys now run a Playwright smoke afterwards and roll back by themselves when it fails. That happened twice for
  real, both times because the smoke checked too early, and both rollbacks worked. There is also a one-service hotfix
  lane for market hours, and market-data capture keeps running through any deploy.
- The release gate sizes itself from the exchange calendar (holidays included) and runs its slow browser phase in
  parallel outside market hours, about 5 minutes per run.
- A separate **dev stack** (`mm dev up`) can never touch production or its Kite session.
- Containers have names that say what they do (`marketmind-prod-web`, `-server`, `-decisions` …), and Docker logs read
  as one plain sentence per line.
- A daily cleanup at 16:30 removes unused images and leftovers.
- The watchdog runs every minute. It now catches runaway processes (Windows kernel memory and handle count) and restores
  published ports that stop answering from Windows.

**Fixes the owner reported**
- The jobs container no longer runs at 200–400% CPU after a deploy: one backtest rebuild at a time, at the lowest
  priority, and it stops at the open.
- The F&O ban list moved to the top of System, under the Kite login.
- The System settings view no longer opens on Kite and jumps to Rules. This was a recurring bug; two quick patches
  were reverted and the root cause was fixed.
- The desktop app installs properly, so alert sound needs no click on every page load.
- The Kite rate limiter's timing test was fixed at its root (it measures the actual grant time).

**The layout the owner approved (T-1141 / T-1142)**
- One top bar: MarketMind and the page tabs on the left; session, Kite, the Kite WebSocket, sound, alerts (opens the
  Desk) and the clock on the right. Mode, data source, readiness and the controls are in the footer.
- No page repeats those chips any more.
- Charts: range and timeframe are dropdowns. Indicators, level groups and Show are menus on the toolbar. The side
  panel shows the shown session in numbers.

**Charts with two charts open (T-1146 / T-1147)**
- A clicked level no longer locks the price axis after switching symbol (the "levels of 180 on NIFTY" bug).
- The second chart follows the toolbar's timeframe, and both charts scroll together with the main chart leading.
- A Sessions switch turns off the day markers. The markers also widen to week, month and year as you scroll back.

**Kite API usage (T-1143)**
- Every Kite REST call from every service is counted, per family and per minute, in the shared limiter.
- System shows each family against Kite's documented limits (quote 1/s, history 3/s, other 10/s).
- Live after the deploy: the busiest minute was candle history at 70% during the start-up warm-up; everything else
  was well under 80%.

**Insight Index move (21 Oct, RECURRING T-1145)**
- Clicking the indices one by one used to collapse the OI ladder column and re-flow the whole page (measured live:
  layout shift 0.55).
- The columns are now fixed. The last ladder stays on screen, dimmed and labelled, until the next index's data
  arrives, and the answer card's height no longer changes.

**Decommissioning (21 Oct)**
- The remote Fyers-backed Insight provider is gone.
- The Orchestrator reads Insight through one setting, `INSIGHT_DATA_BASE_URL`, instead of three
  (`INSIGHT_API_BASE_URL`, `INSIGHT_OPTION_BASE_URL`, `INSIGHT_DATA_BASE_URL`).
- Also removed: the duplicate health probe of the same service and the unused Fyers adapter.
- Decisions are unchanged: both snapshots already read the same local service.

## 2. Verified, and what still needs a live session

| Area | State |
|---|---|
| Top bar, page clean-up, Charts toolbar, Kite usage card | Gate PASSED (`dcb18e0b`), deployed, live check 20 Oct 15:51 → DONE |
| Two-chart fixes, Sessions switch | Gate PASSED and deployed; live check needs a session with an option-idea pair |
| Index move fix (`6c97ad69`) | Browser test fails on the old code and passes on the new; **not deployed** (owner: no push until approved) |
| Remote provider + INSIGHT_API_BASE_URL removal | Suites below; **not deployed**, needs a full gate before any deploy |
| NSE bhavcopy download (T-824 part 2) | Approved by the owner on 21 Oct; **not started** |

## 3. Problems this session and their root causes

1. **My own runaway search took 6 GB of Windows kernel memory.** A drive-wide `find /` started from Git Bash ran for
   5.5 hours and held 8.9 million handles. RAM sat at 82% and it looked as if WSL was to blame. Fixes: a standing rule
   (search inside the repo only, stop stale background commands) and a watchdog check that flags any process like it
   within a minute.
2. **Tests that passed locally but not in the gate.**
   - The visual baselines were refreshed from a quick test copy that lacked some folders, which removed a line on
     System. I now take the gate's own rendering.
   - The paired-chart capture was a real race: whichever chart's candles arrived first set the shared window. Fixed
     in the code (the main chart leads), not in the test.
   - `/dev/shm` in WSL is wiped when a session ends, so test builds now live on the WSL disk.
3. **An interaction test that measured the wrong thing.** The first Index move sweep checked only card heights, but the
   real defect changed the page's column widths. The probe now records widths as well, the fixture behaves like live
   data (late answers, indices without OI), and the test is proven to fail on the old code.
4. **One fix caused a new problem.** Cutting long card titles with an ellipsis stopped one card's height changing, but
   cut a title. That was reverted; the header now reserves two lines instead.
5. **A gate rule caught a magic number.** 1500 is reserved for the retired rupee limits, so the chart input window is
   now 2 s.

## 4. Process notes

- **Ticket first and root cause first held up well.** Each recurring bug (settings jump, Index move) got a separate
  investigation and a test that fails on the old code.
- **The full gate should run before saying "done".** Running only a subset of browser tests missed 9 failures, all
  caught by the gate before any deploy.
- **Live checks need the owner's Chrome.** The Chrome extension dropped mid-session, so the built-in browser was used.

## 5. Open items carried into phase 2

- **Not started:** NSE F&O bhavcopy download and nightly job (approved).
- **New tickets:** move polled quotes onto the WebSocket (T-1148); rename the leftover "FYERS" labels to INSIGHT
  (T-1165); remove the now one-choice data-source selector (T-1166).
- **Live checks:** the two-chart fix and the Sessions switch, in a session with an option idea.
- **Release:** gate and deploy the 21 Oct work (Index move fix, decommissioning) once the owner approves the push.
