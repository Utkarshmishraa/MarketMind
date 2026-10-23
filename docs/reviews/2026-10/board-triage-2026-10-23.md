# Board triage, 23 Oct 2026 14:19 IST (read-only snapshot before the cleanup)

Applied the same day: bucket A and the live-checked B rows closed DONE, bucket C SUPERSEDED (commit 0a8bf709). Bucket B rows keep their one-line live check here; record evidence with `python scripts/tasks.py update <id> --note 'LIVE ...'`.

## A. VERIFIED-LIVE (close now) (26)

| id | title | status | reason / evidence / check |
|---|---|---|---|
| T-1304 | Alert latency and trigger health, live 22 Oct | TODO | Read-only live measurement recorded in row, 22 Oct 09:15-12:00 IST; acceptance is the measurement; fixes ticketed (T-1306/T-1307/T-1429 etc.) |
| T-1305 | Market-hours performance profile 22 Oct | TODO | Read-only live profile recorded in row, 22 Oct 09:15-12:00 IST vs 21 Oct; 'each fix becomes its own ticket' (T-1313/T-1314/T-1316) |
| T-1333 | System page shows Decisions 'Restarts 0, 5XX 0%' after a res | IN REVIEW | 'Live read-only check 22 Oct 18:3x: sparklines build; restarts 24h ORCHESTRATOR 30, INSIGHT 16...' (5xx half not quoted in the evidence) |
| T-1422 | mm deploy said DEPLOYED while the old build kept running: un | IN REVIEW | 'Live: refusal shown for -DryRun; all 8 containers match 7784fa5d' (23 Oct ~00:15) |
| T-814 | Nightly consistent snapshot of the Docker data root (RPO 24  | IN REVIEW | T-1073 row (22 Oct): nightly.jsonl 20 and 21 Oct ok:true (COMPLETE + DRILL_OK) = acceptance 'first nightly line ok=true'. Note 22 Oct run failed (tracked on T-1073) |
| R-088 | (user, 5 Oct ~23:05, important) Indicator and scanner: an in | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-089 | (user, 5 Oct night) Market insights pages (Option confluence | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-100 | (user, 6 Oct) Answers to the market advisor's questions: (1) | IN PROGRESS | (1),(5) SUPERSEDED (owner 16 Oct); children T-323 superseded, T-296/T-320 DONE, T-143 DROPPED (archive) |
| R-099 | (user, 6 Oct) The UI must be dense (maximum data visible, li | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-098 | (user, 6 Oct) The system generates alerts but the user only  | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-097 | (user, 6 Oct) Every build is tested locally (full gate, depl | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-095 | (user, 6 Oct) Every health check and scan starts when the ap | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-094 | (user, 5 Oct night) Make the system more predictive: more in | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-093 | (user, 5 Oct night) At most 5 trades a day until the system  | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-091 | (user, 5 Oct night) Every configuration setting is visible,  | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-090 | (user, 5 Oct night) No alert flood in the morning: tiered al | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-084 | (user, 5 Oct ~21:30, HIGH PRIORITY for the 6 Oct release) Ma | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-082 | (user, 5 Oct ~17:50) The trades MIA triggered during market  | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-080 | Analyse the 5 Oct trades: what went wrong, what to avoid, ho | TODO | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-074 | Monitoring focus (user, 5 Oct after the first live session;  | TODO | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-071 | Every recommended trade must be backtested before it reaches | TODO | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-068 | Kite is the single source of truth for configuring the appli | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-064 | Analysis machine (RTX 5070 Ti): local Qwen 14B plus Claude a | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-063 | Code in MarketMind only; MIA and AIAD as folders; AI and RAG | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-062 | Monday readiness: MIA authoritative, AIAD advisory and never | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |
| R-061 | MarketMind bundle, launcher, self-healing, test committee, L | IN PROGRESS | Children all DONE/SUPERSEDED/DROPPED in docs/board-archive/2026-10.md (DONE via user bulk acceptance on the live machine 9 Oct); close or mark ACTIVE as a standing requirement |

## B. NEEDS-LIVE-CHECK (112)

| id | title | status | reason / evidence / check |
|---|---|---|---|
| T-803 | RECURRING Desk sound asks 'Enable sound' on every visit | IN REVIEW | Owner: fresh /dashboard, one click on clock chip, open Desk -> confirm an alert is audible (rest PASSED 22 Oct 11:46) |
| T-862 | Signal engine: the scanner is empty for 17+ minutes after a  | IN REVIEW | After the next in-session live-signals restart: /scanner index context rows within 2 min |
| T-935 | Desk: a backtest with 1 or a few trades says 'too few trades | IN REVIEW | Desk option card whose family backtest n < 20 shows 'too few trades to judge' |
| T-936 | Old stored replay ideas show proper names on the Desk | IN REVIEW | After 15:45, Desk Review replay: old stored replay ideas show contract display names |
| T-955 | Option charges in one place (SENSEX trades get the BSE fee e | IN REVIEW | First BSE/SENSEX idea or trade shows BSE charges on Desk, Tracker and paper ledger |
| T-989 | A missed 04:30 backup snapshot must not run during market ho | IN REVIEW | nightly.jsonl 'skipped' line when a missed 04:30 snapshot starts 08:45-15:45 on a trading day |
| T-1003 | Snapshot retention must also wait outside market hours (it r | IN REVIEW | retention.jsonl 'skipped' when retention starts 08:45-15:45 on a trading day |
| T-1005 | One alert per trade: merge idea and own-position alerts for  | IN REVIEW | Linked idea + own position nearing stop gives one STOP_NEAR alert, not two |
| T-1012 | Trades page: smaller summary cards and one short reason per  | IN REVIEW | Next day pre-open with no closed trades: Trades strip shows 'No trades closed today' once |
| T-1036 | AT-1: A linked trade is tracked on the approved plan's level | IN REVIEW | After an Approve with ENTERED link: position levels basis APPROVED_PLAN = idea stop/targets |
| T-1045 | AT-11: Approve label, waiting row for any exchange with coun | IN REVIEW | After an Approve: Desk 'waiting · N min left' row and 'MIA trade · tracked' |
| T-1062 | Option alerts open Insight Price vs OI at the alert's day, s | IN REVIEW | First index-option alert row opens /market-insight?view=pvo at its date/strike/minute |
| T-1066 | One durable market-data store, never touched by deploys, mir | IN REVIEW | Owner connects E:; nightly.jsonl shows mirror copied+verified; index-chain minute bars stored for a session |
| T-1077 | Dashboard pre-open band shows developer text to the trader ( | IN REVIEW | Pre-open 07:00-09:14 /dashboard calendar: 'No market events listed for today', no config/event_calendar.yaml text |
| T-1085 | System readiness 'Services healthy' prints raw service ids ( | IN REVIEW | Pre-open 07:00-09:00 /system Checks: degraded explanation plain (labels already PASS 22 Oct 11:43) |
| T-1086 | Before the open the Dashboard index cards and Insight show 0 | IN REVIEW | Pre-open 07:00-09:14: Dashboard index cards and Insight SPOT show last-session move + colour (backend PASS 22 Oct 11:41) |
| T-1090 | System > Job details: the INCIDENT banner prints raw runner  | IN REVIEW | Next job incident: /system?view=jobs INCIDENT banner is one plain sentence |
| T-1098 | Empty and waiting states differ page to page ('No priced com | IN REVIEW | Pre-open 08:45-09:15: Trades and Insight show the shared EmptyState with 'from 09:15' |
| T-1103 | Readiness shows a false 'Session recorder FAIL' every quiet  | IN REVIEW | 08:50-09:15 after the jobs deploy: System readiness 'Session recorder' PASS 'Last poll N s ago' |
| T-1111 | After a Kite WebSocket drop the signal engine refills the ga | IN REVIEW | After the next in-session Kite WS drop: gap refilled within 1 min (live-signals logs gap_refilled) |
| T-1121 | URGENT: a MarketMind page leaks memory in Chrome: one tab gr | IN REVIEW | Charts tab open all session: Chrome Task Manager memory small at 15:30 |
| T-1123 | Charts: draw the session's main trend lines from bigger swin | IN PROGRESS | Status stale (IN PROGRESS but built 827f6b35, deployed): /chart draws solid main trend lines next to dashed short-term lines |
| T-1124 | Charts crash 'Value is null' (lightweight-charts Candlestick | IN REVIEW | Charts + Insight charts open all session: console has no 'Value is null' at the close |
| T-1132 | Faster, steadier release gate: under 5 min and no load-sensi | IN REVIEW | Run the release gate 5x on one SHA after hours: same PASS, each < 5 min (latest gates 5m40s / 7m20s) |
| T-1144 | Decommission what is not used: remove 'Project Insight' (not | TODO | /system services list has no 'Project Insight' (15062d06 deployed); further decommission needs owner approval (audit note) |
| T-1152 | [Strategy Registry] Bind promotion approval to one complete  | IN REVIEW | After backtest rebuild: gate.sqlite3 certifications has approval_ref/approved_at; strategy register shows CERTIFIED_NOT_APPROVED vs APPROVED |
| T-1155 | [Quantitative Research] Evaluate experiment selection withou | IN REVIEW | After backtest rebuild: certifications.holdout_sessions column exists; certification report shows cumulative trials + DSR |
| T-1167 | Decommission the remote Insight provider and retire INSIGHT_ | TODO | Status stale (TODO but built, c1d6133a deployed): decisions /health has no reference probe; no INSIGHT_API_BASE_URL in compose/env |
| T-1168 | Target architecture saved as the reference for board and rev | TODO | Status stale (TODO but built, ef20b0c1 deployed): Development page 'Target architecture' strip; /architecture/<file> 200 image/png |
| T-1171 | Phone: the app only looks right at 50% zoom in Chrome on a p | IN REVIEW | Owner phone, Chrome 100% zoom, 360-412 px: Dashboard/Desk/Trades fill screen, no page wider than screen |
| T-1173 | Architecture: candle history cache with single-flight in ins | IN REVIEW | Same check as T-1313: market-data /health historical_cache hits > 0 / coalesced > 0 in session (FAILED 22 Oct 11:44 before T-1313) |
| T-1174 | Architecture: a dropped tick (queue overflow) raises a gap e | IN REVIEW | Day with queue drops: live-signals stats overflow_gaps > 0 followed by gap_refilled |
| T-1187 | Architecture: every in-app notification kind in spec 7.6 has | IN REVIEW | Next failed monitoring pass: alerts table MONITORING_FAILED (subject monitor:desk) then resolved (SIGNAL_INVALIDATED PASSED 22 Oct) |
| T-1188 | Architecture: one INFO log line per decision outcome and Des | IN REVIEW | After owner's next approve/reject: decisions INFO 'Desk APPROVE/REJECT' line (decision + ack lines PASSED 22 Oct 11:50) |
| T-1194 | Runtime: decisions service memory grew from a 432 MiB median | IN REVIEW | 23 Oct session: decisions RSS < 1.3 GB at 15:30 with Desk open (fix 9ce15700 deployed 22 Oct 16:06) |
| T-1215 | AIAD GET /v1/operations/summary (client-guarded): admission, | IN REVIEW | Authenticated GET ai:8766/v1/operations/summary with client token: latency < 1.5 s and shape |
| T-1218 | Morning brief and evening recap: one readable pre-market sum | IN REVIEW | Pre-open Dashboard morning brief: bias + levels with source/as-of; 15:30 recap. Note: dad6cbac only on codex/T-1218 (not in develop); bias read UNAVAILABLE 22 Oct |
| T-1220 | Options-to-watch list: show contracts the engine is tracking | IN REVIEW | After 15:00: staged contracts move to ENDED 'entry not triggered' on Desk list (WAITING/TRIGGERED PASSED 22 Oct 11:55) |
| T-1222 | Follow-up messages after an alert: target hit, stop moved, f | IN REVIEW | After 15:00: 'Entry not triggered' follow-up on Desk (other templates PASSED 22 Oct); wording leftover 'Remaining quantity exits' |
| T-1242 | User strategies sandbox 1/4: typed closed schema + versioned | IN PROGRESS | Status IN PROGRESS but files in develop: /backtesting My strategies save creates an immutable version; 6th activation refused |
| T-1243 | User strategies sandbox 2/4: night research replay on the de | IN PROGRESS | After 02:00 night job: trials.jsonl rows scope USER for each active user strategy (dev split only) |
| T-1244 | User strategies sandbox 3/4: conformance test, no path from  | IN PROGRESS | Static guard only (tests/ops/test_user_strategies_no_live_path.py in develop); confirm in gate run, no live behaviour |
| T-1245 | User strategies sandbox 4/4: My strategies tab on /backtesti | IN PROGRESS | /backtesting My strategies tab renders RESEARCH/USER cards; Playwright t1245 not yet run (row) |
| T-1253 | Faster full gate + always-available light hotfix lane (mm ho | IN REVIEW | Record one real 'mm hotfix <sha> <service>' run with reduced gate <= 90 s (hotfixes ran 22-23 Oct; timing not recorded in row) |
| T-1256 | Option contract payload says exchange NFO for SENSEX/BANKEX  | IN REVIEW | First BFO (SENSEX/BANKEX) contract catalogued: idea payload exchange = BFO |
| T-1260 | OWNER APPROVAL (machine setting): WSL VM holds ~5 GB the Doc | TODO | Owner applied dropCache 22 Oct: 30 min after a gate run, vmmemWSL private minus VM used < 1.5 GB, 9 containers healthy |
| T-1270 | Desk shows the two new alert kinds: signal invalidated and m | IN REVIEW | Desk renders SIGNAL_INVALIDATED (15 produced 22 Oct) with its own label/line; run desk-service-alert-kinds-ui.cjs |
| T-1271 | Start AI follow-ups: respect a manual 'mm ai off' in market  | IN REVIEW | After 15:45: mm ai off -> watchdog report 'turned off by hand'; Start AI clears the marker |
| T-1275 | Post-deploy smoke makes one harmless browser write through t | IN REVIEW | Next deploy: post-deploy-smoke result.json has 'write probe' PASS |
| T-1279 | WSL memory high right after startup: drop the VM page cache  | IN REVIEW | Next boot: vmmemWSL and host % 15 min after logon (30-min task PASSED 22 Oct 11:47) |
| T-1284 | AI page: a green LIVE chip next to 'data 16 h old' - fresh a | IN REVIEW | /ai or System: chip turns STALE/OLD when data age > budget, age visible (2f49c87f deployed) |
| T-1288 | Desk: APPROACHING / watch option cards show the live premium | IN REVIEW | Desk APPROACHING option card shows live premium (display-only) with age, entry/stop 'not set yet' |
| T-1289 | Stock option chooser picked a strike Kite does not list (WIP | IN REVIEW | WIPRO-style half-rupee strike card gets a quote (no 'not an option contract' NO_QUOTE) |
| T-1290 | Desk option cards flip to LIQUIDITY_NO_QUOTE when the engine | IN REVIEW | decisions log: an 'Idea ws quote failed' incident followed by Insight fallback; cards not stuck NO_QUOTE |
| T-1292 | AI assistant on a Desk card contradicts the card: called a B | TODO | Status stale (TODO but fix 26f41636 deployed): Desk Explain on a BUY PE card says bearish and names NO_QUOTE/UNAVAILABLE fields |
| T-1293 | Gate quote: a pending or older Insight answer uses the last  | IN REVIEW | Desk /monitor builds: pending option cards no longer flap OK/NO_QUOTE; block carries quote_read LAST_LIVE |
| T-1301 | Thin option contracts approvable with a written reason (owne | IN REVIEW | THIN option card: Approve with a written reason accepted, entry alert fired; NO_QUOTE/ban still refused |
| T-1309 | Charts live check 22 Oct: pair panes not in sync - follower  | IN REVIEW | Chrome /chart pair, 1D 5m->15m->5m: both panes same window (data-first/last-candle equal) (2f49c87f deployed) |
| T-1310 | Charts live check 22 Oct: idea option pane draws no entry/st | IN REVIEW | Chrome /chart idea pair: option pane draws entry/stop/targets; LIVE badge only on live data |
| T-1313 | Candle cache works for live reads: completed-bar windows, co | IN REVIEW | Market hours after deploy (52922eb3 'candle cache sharing'): market-data /health historical_cache hits > 0, by_caller populated |
| T-1314 | Live feed: core index/stock subscriptions pinned, watch cap  | IN REVIEW | In session: NIFTY 50 never STALE after a lease drop; option-quotes answered from engine ticks (live-signals /health) |
| T-1322 | Advisory loss warnings 3/4: weak-entry warning shown next to | IN REVIEW | Desk entry card / own position row shows red 'Weak entry · reward:risk x < 1.5' chip |
| T-1324 | Top-bar 'Open Orchestrator standalone' link covers the Desk' | IN REVIEW | Desk header Refresh/Live/TEST/? clickable at 1366 and 1920 (standalone link no longer covers them) |
| T-1329 | AI page shows 'AI off', 'UNAVAILABLE', 'Local model LOADED'  | IN REVIEW | /ai (or System > AI) shows one AI status from one source (no 'AI off' + 'LOADED' + ReadTimeout at once) |
| T-1330 | Footer says 'System 5/5 all pass' while the System page show | IN REVIEW | Footer/rail status matches System page status (DEGRADED/WARN shown in both) |
| T-1331 | Freshness labels: chart 'LIVE 4 s ago' with 'WAITING FOR TIC | IN REVIEW | Chart: no 'LIVE 4 s ago' with 'WAITING FOR TICK'; every live figure shows its age |
| T-1335 | Live liquidity watch on hard-to-exit ideas: alert when the e | IN REVIEW | In session: alerts table LIQUIDITY_WORSENED/IMPROVED for a THIN idea or position; Desk 'Harder/Easier to exit' |
| T-1343 | Nightly alert review loop: flaw tags per alert, weekly flaw  | IN REVIEW | After the first 16:45 run: alert_review_runs/tags rows; GET /api/orchestrator/alert-review/board?weeks=1 answers |
| T-1351 | Re-entry on the same contract after a stop the same day (HDF | IN REVIEW | 23 Oct session: a same-contract re-entry after a stop titled '· RE-ENTRY after stop HH:MM' (a7e29874 live) |
| T-1355 | AI explain sends 'time since entry' for an idea that was nev | IN REVIEW | Desk Explain on a never-entered idea says 'not entered' (no time since entry) |
| T-1358 | Backtest gate: a deploy that changes an implementation file  | IN REVIEW | After a deploy: gate verdicts carry expectancy figures the same session (no CONFIG_VERSION_MISMATCH); owner still decides fingerprint scope |
| T-1362 | Web alert shell: delete the dead watch_only handling (T-1334 | IN REVIEW | Web shell: no watch_only reads (code); THIN alert sound behaviour unchanged in session |
| T-1376 | Replace white scrollbars with theme-matched tracks while pre | IN PROGRESS | Status stale (IN PROGRESS but merged 2f49c87f, deployed): scrollbars theme-matched, overflowing cards still scroll |
| T-1386 | Test a day 1/8: day snapshot export (live_day.sqlite3 + mani | IN REVIEW | After the close: live_sessions/<d>/live_day.sqlite3 + manifest.json written once scheduled (scheduling not yet in batches.yaml) |
| T-1387 | Test a day 2/8: sandbox guard (audit hook: no sockets, subpr | IN REVIEW | Static/sandbox guard; confirm in a real Test-a-day run that the guard blocks sockets (no live-app behaviour) |
| T-1390 | Test a day 5/8: driver run_day (SimClock, all live lanes, re | IN REVIEW | After 15:45: one full-day run_day within 1200 MB, two runs identical fingerprint |
| T-1391 | Test a day 6/8: report - rule check, outcomes/ledger, flaw t | IN REVIEW | After 15:45: report on a real-day run (diff classes vs live) |
| T-1395 | UI F1: freeze guard - FROZEN.sha256 of tokens/layout/perf co | IN REVIEW | On the live checkout: a commit touching mia/config/ui without 'UI-CHANGE approved by owner' is refused |
| T-1396 | UI B0: one token + layout + performance-budget config with g | IN REVIEW | After T-1399 deploy: pages load ui-tokens.css (generated, byte-identical web/Desk) |
| T-1397 | UI B1: shared core (layoutCards, money, age, KPI state rules | IN REVIEW | After T-1399/T-1401 deploy: Desk serves /ui-core/<name>.js 200 |
| T-1398 | UI B2+B3: components on the shared core - web (PageBar, KpiS | IN REVIEW | After deploy: :3300 /ui-fixture renders; KPI strip/grid parity 1366/1920 |
| T-1420 | Decisions memory grows all week (daily peak 215 MiB -> 2.7 G | IN REVIEW | 23 Oct session: decisions RSS < 1.3 GB at 15:30 with Desk open (DONE < 1.5 GB) (a7e29874 live) |
| T-1424 | A staged idea that only ever reached APPROACHING never ends  | IN REVIEW | After 15:00 (needs deploy; 5405d1fd not in deployed ffae037f): APPROACHING-only idea shows EXPIRED 'entry was never reached' |
| T-825 | Trades reconcile said MISMATCH before the open (Kite ₹15,100 | IN REVIEW | Before 09:00 on a trading day: /personal-trades Kite reconcile says 'not comparable' (reason) instead of MISMATCH |
| T-820 | Corporate-action re-adjustment for stored minute/candle arch | IN REVIEW | On the next corporate-action ex-date: warm-up/backtest refetch a re-adjusted series (CANDLE-STORES-ADJUSTMENT.md); no live event yet |
| T-817 | Dashboard: say the session state once; plain words instead o | IN REVIEW | /dashboard: session state said once, Help menu holds Glossary, no T-/D- ids in text (may be moot after T-1402 deploy) |
| T-757 | RECURRING personal figures: product conversion reconciliatio | IN REVIEW | Owner opens a converted MIS->NRML trade on /personal-trades: leg kept, GTT shown as separate plan evidence |
| T-758 | RECURRING Desk session hygiene and broker plan display | IN REVIEW | Desk after midnight: no 'N alerts not on a row' from yesterday; Broker GTT line visible on phone Desk |
| T-756 | RECURRING Docker URL contract audit after live data-path ver | IN REVIEW | decisions catalogue/candles read INSIGHT_DATA_BASE_URL; Tracker accepts only orchestrator:8001 (container env + logs) |
| T-754 | Display broker GTT exit triggers separately from MIA rule ri | IN REVIEW | Desk/Trades row of a position with a GTT shows broker triggers separate from MIA stop |
| T-753 | RECURRING Docker data-path wiring: paused ideas and unreacha | IN REVIEW | GET /api/orchestrator/ideas/status shows no missing-credentials state; personal levels have no ConnectError |
| T-749 | Show per-instrument feed health and explicit influence class | IN REVIEW | Desk engine strip shows per-instrument feed health with stale symbols named |
| T-287 | ADR-6 single Kite market-data client: phase 1 callers move t | IN REVIEW | WS ticks live (T-1174/T-1188 rows 22 Oct: 216 subscribed); still check per-caller attribution: market-data /health historical_cache by_caller populated (after T-1313) |
| T-292 | Small defect batch: FT-24 FT-29 FT-31..FT-35 FT-38..FT-42 FT | IN REVIEW | Spot-check FT ids on live: /session after 17:00 recorder PASS+stopped (FT-24); Insight computed routes 200 (FT-29) |
| T-373 | Correct options exit labels and premium-stop mechanics | IN REVIEW | Desk option card guide shows round-trip cost in premium points at stop and premium break-even |
| T-376 | Verify personal-trade P&L, charges, reconciliation and accur | IN REVIEW | Owner runs python -m trade_tracker.console_compare <tradebook.csv> --day <d> on a real Console export; rows match |
| T-442 | Keep read-only idea requests free of state changes | IN REVIEW | Row counts of orchestrator.sqlite3 identical before/after a burst of GET /ideas,/monitor,/inbox (read-only copy compare) |
| T-452 | Codex: layout-shift and phone-width check (02 FT-28, E-gaps) | IN REVIEW | node tests/e2e/cls-check.cjs against :3300 pages: CLS < 0.1, no phone overflow |
| T-494 | Persist journal, alert timing, overrides and carry outcomes | IN REVIEW | orchestrator/tracker DBs carry journal, alert timing, overrides, carry-outcome rows after a session |
| T-499 | Redesign AI answer guarding and evidence grounding | IN REVIEW | Desk Ask on a live card returns an answer; guard still refuses advice (owner sample) |
| T-503 | Persist manual holdings and audit market-news tagging | IN REVIEW | Holdings page shows manual holdings from the server after a browser-storage clear |
| T-508 | AIAD answers fail "validation failure" (user 9 Oct 07:26: ma | IN REVIEW | Desk Ask/Explain returns an answer with a date in words (AI answered live 22 Oct per T-1292; refusal of invented figures not shown) |
| T-516 | AIAD grounding checks numbers with letters attached (re-revi | IN REVIEW | Recent AIAD answers with attached units/currency pass grounding (aiad request log) |
| T-521 | Live chart readability (user 9 Oct 09:50): charts too crowde | IN REVIEW | /chart at 1673 px: one fill marker per candle side, Show toggles remembered |
| T-523 | Reduce stock-idea detection latency below 90 seconds | IN REVIEW | GET /api/orchestrator/ideas/status timeliness: equity p90 <= 90 s in steady state |
| T-548 | Open stock-option positions priced 16-20 s old (demo check 1 | IN REVIEW | Open position row shows age from exchange time and 'delayed' after 30 s (seen 22 Oct per T-1327, but T-1327 shows a stale-vs-live mismatch) |
| T-564 | Orchestrator froze again 15:00-15:31 (59 x 30 s, after the T | IN REVIEW | decisions logs in a full session: no event_loop_blocked lines |
| T-568 | Reduce equity-scan latency with a measured fast lane | IN REVIEW | Same as T-523 for the hot list: p50 detection < 90 s (ideas/status timeliness) |
| T-585 | Remove legacy dashboard polls and excess DOM under Desk v2 | IN REVIEW | Desk network log: no legacy dashboard polls; DOM < 3,000 nodes (moot once T-1401 Desk deploys) |
| T-586 | Push instead of poll for the desk (T-551 C E1): the server a | IN REVIEW | New idea appears on Desk within 2 s of the event (Desk SSE), poll fallback when stream down |
| T-590 | Show immediate feedback for safe Desk actions | IN REVIEW | Desk ack/snooze shows at once; a forced server error rolls back with a message |
| T-732 | Resolve local Docker operational UI failures: Development bo | IN REVIEW | /system Session: prior-session archive coverage OK; Development board loads in Docker |

## C. SUPERSEDED / DUPLICATE (27)

| id | title | status | reason / evidence / check |
|---|---|---|---|
| T-1009 | Insight page: replace the full-width bands with vertical car | TODO | Insight card columns (reverted 22 Oct) overtaken by T-1394 one-layout pages (T-1402 Options/Insight) [judgement] |
| T-1010 | One app-wide card-width guard: a Playwright test over all ni | TODO | Card-width guard reverted with T-1009; per-page layout now from T-1394 config/T-1400 harness [judgement] |
| T-1078 | Desk market-context chip cut off: 'STALE · source KIT' (KITE | TODO | Desk right-rail chip replaced by T-1399 Market & status panel / T-1401 Desk template [judgement] |
| T-1102 | Development board page: most tickets sit in 'Show N more' fo | TODO | Dev board rework reverted 22 Oct; Dev board rebuilt in T-1403 (System + AI, Dev board) [judgement] |
| T-1146 | Charts pair view: levels of the other contract and unsynced  | IN REVIEW | Live check failed 22 Oct 11:49; work continues as RECURRING T-1309 (pair sync) |
| T-1170 | Top bar and footer cut and squeeze their contents at desktop | IN PROGRESS | Shell bar/footer replaced by T-1399 (one header, footer deleted); fix shipped in e5d717e3 |
| T-1178 | Architecture: AIAD knowledge intake and warm-up actually run | TODO | Row: 'deferred to T-1206' (needs AIAD routes); acceptance lives on in T-1206 |
| T-1213 | Visual baselines for every page before the component migrati | TODO | Baselines-before-migration overtaken: pages already migrated in T-1401..T-1403 (baselines rewritten there) [judgement] |
| T-1227 | Pages on the shared primitives (one page per ticket): System | TODO | Pages-on-primitives overtaken by T-1394 children T-1401/T-1402/T-1403 (pages on the one-layout template) [judgement] |
| T-1249 | Option ideas found hours late or not at all after midday: sl | IN REVIEW | Acceptance failed 22 Oct (option lane skipped 0-154); root cause and work continue in T-1429 |
| T-1303 | NIFTY 50 marked stale in the live-signals scanner in session | TODO | Root cause found in T-1308 (dropped lease unsubscribed NIFTY 50); fixed by T-1314 (pinned subscriptions) |
| T-1308 | Charts live check 22 Oct: live ticks missing - NIFTY 50 unsu | TODO | Fix built as T-1314 ('From T-1305 + T-1303 + T-1308') |
| T-1332 | 1366 layout clashes: Sectors card text overlap, OI ladder sp | TODO | 1366 clashes on pages being rebuilt by T-1402/T-1403 [judgement; re-check after deploy] |
| T-1347 | Desk cleanup: remove the Watchlist section; To decide cards  | IN PROGRESS | Row: 'absorbed by T-1348 (owner 22 Oct ~15:00)' |
| T-1377 | UX card sizing revision: half-height default cards with expa | TODO | Half-height cards are part of the frozen T-1394 layout (T-1401 'half-height card') [judgement] |
| T-506 | Retire duplicate Insight and legacy WSL copies after owner d | TODO | Legacy Insight/WSL copies retired by T-1144 (15062d06), T-1167, T-1204 [judgement] |
| T-554 | Verify evening Kite close-price rollover and AI warm-up | TODO | One-off 10 Oct WSL pre-open check; WSL runtime retired (T-1204), AI now on demand in Docker (T-1172) |
| T-566 | Inbox/monitor diet (T-551 B): /monitor p50 5.8 s p95 40.7 s, | IN REVIEW | Row: open part (rebuild < 0.5 s) moved to T-927 |
| T-587 | Fit Insight, Trades, Portfolio and Desk to one screen | IN REVIEW | One-screen page fit overtaken by T-1394 one-layout pages (T-1401/T-1402) [judgement] |
| T-606 | Desk columns by purpose (user 9 Oct ~18:35): LEFT column onl | IN REVIEW | Desk columns layout overtaken by Desk re-ramp and T-1401 Desk on template [judgement] |
| R-096 | (user, 6 Oct) Risk percent: use the market standard 2 percen | IN PROGRESS SUPERSEDED | Status itself: SUPERSEDED (owner 16 Oct: no personal rules; T-882 removed risk percent) |
| R-083 | (user decision, 5 Oct ~19:00) "Don't tighten anything for me | TODO | Child T-237 SUPERSEDED by T-271 (archive) |
| R-081 | UI (user, 5 Oct evening): one system the user keeps open wit | TODO | Children T-232/T-233/T-234 SUPERSEDED (T-272 -> T-389 desk v2, T-269) |
| R-077 | First task: the core system is robust, stable, self-healing  | TODO | Child T-232 SUPERSEDED by the 6 Oct forensic audit (R-103) |
| R-076 | Independent product review (user, 5 Oct ~17:35): functional, | TODO | Child T-232 SUPERSEDED by the 6 Oct forensic audit (R-103) |
| R-067 | Dashboards always offer a data-source choice and rebuild der | BACKLOG | Data-source choice retired: owner 20 Oct, T-1166 removes the selector (Kite only) |
| R-065 | Insight may be enhanced by us when data we need is missing ( | TODO | Child T-143 DROPPED 6 Oct (archive) |

## D. NOT DONE (148)

| id | title | status | reason / evidence / check |
|---|---|---|---|
| T-761 | C-03 arm64 image build check | DEFERRED to  | Claude (cloud) ; Codex-sized: no ; DEFERRED to 15 Nov (owner) |
| T-766 | C-08 NSE 2027 holiday calendar and forward-coverage warning | DEFERRED to  | Claude (calendar) ; Codex-sized: no ; DEFERRED to 15 Nov (owner); coverage warning built |
| T-767 | C-09 Laptop archive receiver with disk budget and external-d | DEFERRED to  | Claude (backup) ; Codex-sized: no ; DEFERRED to 15 Nov (owner) |
| T-808 | DF-4 subscription tiers A-D for the Kite WebSocket (master p | DEFERRED to  | Claude (Kite WS tiers) ; Codex-sized: no ; DEFERRED to 15 Nov (owner) |
| T-810 | Measured 7-day buffer and recovery targets (master prompt 5. | DEFERRED to  | Claude (storage budget) ; Codex-sized: no ; DEFERRED to 15 Nov (owner) |
| T-831 | Paper ledger: tape fills and REPLAY scoring of new rule vers | IN REVIEW | Claude (paper ledger service) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct: 198 rows FALLBACK fills, 0 REPLAY rows |
| T-880 | Remaining indicator / data deviations (P3) | TODO | Claude (indicator rules) ; Codex-sized: no: no files or test command in row ; TODO |
| T-901 | Mandatory cleanup: remove retired / unused code, folders and | IN REVIEW | Claude (cleanup) ; Codex-sized: partly: OPERATIONS.md 'iron condor' line yes; dead-code sweep no ; LIVE CHECK FAILED 22 Oct |
| T-904 | One source of truth: find and remove duplicated facts | IN PROGRESS | Claude (SSOT umbrella) ; Codex-sized: no ; IN PROGRESS, stale: no activity since 17 Oct audit |
| T-919 | Evening session bundle reads nightly reports from the same f | IN REVIEW | Claude (jobs/batches) ; Codex-sized: no: needs a session_bundle job in batches.yaml first ; LIVE CHECK FAILED 22 Oct: no bundle in Docker |
| T-921 | An idea-lifecycle test failed once and passed twice on rerun | TODO | Claude (orchestrator test) ; Codex-sized: yes (file + command named); waits for a recurrence log ; TODO, not reproduced |
| T-923 | Research: do order-block zones on stock and index charts pre | DEFERRED to  | Claude (research) ; Codex-sized: no ; DEFERRED to Dec (owner) |
| T-927 | Desk list rebuild under half a second on a busy day (per-row | TODO | Claude (orchestrator /monitor) ; Codex-sized: no: files not named ; Live check failed 19 Oct; overlaps T-1265/T-1316 |
| T-942 | Re-cite the E-4 margin rule in the staged family and check t | TODO | Claude (staged rules) ; Codex-sized: no: invalidates gate cache, needs deliberate rebuild ; TODO |
| T-943 | Family mappings marked UNPROVEN change backtest-gate verdict | TODO | Claude (backtest gate) ; Codex-sized: no: needs before/after verdict list + rebuild ; TODO |
| T-949 | Check why no NIFTY decision passed the old risk engine on 15 | IN REVIEW | Claude (lead review) ; Codex-sized: no ; Study answered (47 passed); lead to decide if option-evidence UNAVAILABLE gaps are a defect |
| T-966 | Desk takes ~15 s to fill with data: most reads wait ~8.5 s b | TODO | Claude (Desk v2) ; Codex-sized: no ; Live check failed 19 Oct; overlaps T-1265 |
| T-968 | Keep the market context warm during market hours so the firs | TODO | Claude (market context) ; Codex-sized: no ; Live check failed 19 Oct |
| T-976 | Option alerts show how easy the contract is to exit (bid / a | TODO | Claude (Desk card + liquidity) ; Codex-sized: no ; Live check failed 19 Oct (card lacks bid/ask/volume/OI); policy changed by T-1301 |
| T-980 | Close the review queue in live sessions: a market-day checkl | IN PROGRESS | Claude (PM process) ; Codex-sized: no ; IN PROGRESS, stale: no update since 18 Oct checklist |
| T-984 | Re-ramp the Charts, News and Backtest pages; Backtest also s | IN REVIEW | Codex (web Backtest) ; Codex-sized: no: plain-text part is T-1302; REPLAY data needs T-831 ; LIVE CHECK FAILED 22 Oct 11:44: developer text |
| T-987 | Development page comes alive: how Claude and Codex built the | BLOCKED | Codex (web Dev board) after Claude supplies git activity ; Codex-sized: no ; BLOCKED; eaa0d8a4 only on codex/T-987; Dev board also rebuilt in T-1403 |
| T-988 | Market events source unavailable on 16 Oct evening (repeated | TODO | Claude (market_events) ; Codex-sized: no: cause unknown, files not named ; TODO |
| T-991 | Near-ban warning on option alerts: NSE's 60% MWPL alert leve | TODO | Claude (ban data + Desk card) ; Codex-sized: no: files not named ; TODO |
| T-993 | Help the trader keep the day's gains: a 'kept today' line, a | TODO | Codex (Trades web) + Claude (Desk) ; Codex-sized: no: files not named ; TODO |
| T-995 | All-indices summary card: NIFTY, BANKNIFTY, FINNIFTY, MIDCPN | TODO | Claude endpoint + Codex web card ; Codex-sized: no ; TODO |
| T-996 | Direction meter per index (bullish / neutral / bearish scale | TODO | Claude (orchestrator) + Codex ; Codex-sized: no: needs replay study ; TODO |
| T-997 | ATM +-2 corridor summary on the OI ladder: total OI of the f | TODO | Claude (insight_data) + Codex ; Codex-sized: no ; TODO |
| T-998 | Intraday OI timeline: how call and put OI built up during th | TODO | Claude (insight_data archive) + Codex ; Codex-sized: no ; TODO |
| T-999 | Replay the day: rewind Insight, the Desk and charts to any m | TODO | Claude design + Codex ; Codex-sized: no: design doc first ; TODO |
| T-1002 | A background loop that fails continuously raises one clear i | IN REVIEW | Claude (orchestrator supervisor) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct: liquidity quote loop not supervised, no incident |
| T-1006 | Staged breakout ideas: add the three loss-cutting filters at | TODO | Claude (strategy rules; board says Codex) ; Codex-sized: yes files/acceptance/test, but trading-rule change + backtest rebuild ; TODO |
| T-1007 | Backtest coverage gap: the watch-then-pullback entry never f | TODO | Claude (replay_lab backtest; board says Codex) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-1008 | Re-score the staged-idea filters on sessions after 16 Oct as | TODO | Claude (study) ; Codex-sized: yes ; Time-gated: after ~20 sessions past 16 Oct (mid-Nov) |
| T-1023 | Calibrate the 71 UNCALIBRATED settings: classify each, fit t | IN PROGRESS | Claude (settings registry, single writer) ; Codex-sized: no ; IN PROGRESS, stale: no update since 18 Oct round 1 |
| T-1034 | Signal-engine signal families become trackable only after ev | TODO | Claude (signal_engine/orchestrator; board says Codex) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-1035 | Track trades taken from outside MarketMind (e.g. Liquide sug | TODO | Claude (tracker/alerts; board says Codex) ; Codex-sized: no: design-heavy ; TODO; touches T-1184 decision |
| T-1037 | AT-3: Stock ideas get a waiting / entered link | TODO | Claude lane (ideas config/monitor; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 decision |
| T-1038 | AT-4: The close records how the trade ended | TODO | Claude lane (ideas store; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1039 | AT-5: A lesson entry can be written | TODO | Claude lane (ideas router; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1040 | AT-6: Plan-exit overdue reminder | TODO | Claude lane (alerts; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1041 | AT-7: Entry detected notice | TODO | Claude lane (ideas monitor; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1043 | AT-9: Adopt the plan after a fill | TODO | Claude lane (ideas router; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1044 | AT-10: Retire the Tracker equity engine and the second link  | TODO | Claude lane (tracker/orchestrator; board says Codex) ; Codex-sized: yes ; TODO; after AT-3 live |
| T-1046 | AT-12: Plan card in *My trade* | TODO | Claude lane (Desk v2; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184; Desk being rebuilt (T-1401) |
| T-1047 | AT-13: Ended today close kind + one-tap lesson | TODO | Claude lane (Desk v2; board says Codex) ; Codex-sized: yes ; TODO; held by T-1184 |
| T-1073 | Nightly snapshot reports ok:false three nights running (17,  | IN REVIEW | Claude (deploy/docker) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct: 04:30 run CreateDirectoryArgumentError (20/21 Oct ok) |
| T-1082 | AI help on/off for client demos: one switch shows or hides e | IN REVIEW | Codex (web/AIAD) ; Codex-sized: yes once rebased ; 83c5cca4 only on codex/T-1082-1, not in develop; LIVE CHECK FAILED 22 Oct |
| T-1113 | Staged ideas from 16 Oct (APPROACHING / WATCH_ONLY / PENDING | IN REVIEW | Claude (idea lifecycle) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct 11:44: 54 entered ideas from earlier sessions still ACTIVE |
| T-1115 | A trailed stop that is hit is labelled 'Stop level reached'  | IN REVIEW | Claude (trade_tracker personal events) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct: personal-trade trailed stop still plain STOP_HIT |
| T-1116 | Small live-review leftovers: gate reason calls 09:15-15:40 ' | TODO | Claude (mixed services wording) ; Codex-sized: no: no files named ; TODO |
| T-1134 | Resilience during market hours: services stay responsive und | IN PROGRESS | Claude (resilience) ; Codex-sized: no ; IN PROGRESS, stale since 20 Oct; T-1265 measured Desk p95 4.1 s vs < 1 s target |
| T-1165 | Rename the Orchestrator's leftover FYERS source to INSIGHT ( | TODO | Claude (orchestrator rename + migration) ; Codex-sized: no: cross-service + data migration ; TODO |
| T-1166 | Remove the data-source selector now that Kite is the only pr | TODO | Claude (insight_data + web) ; Codex-sized: no: cross-service ; TODO |
| T-1172 | Services on demand: tier limits, AIAD and Ollama start when  | IN PROGRESS | Claude (deploy/AI) ; Codex-sized: no ; Remaining: System Start AI button, 30-min idle stop (T-1195), live run |
| T-1185 | Architecture: advisory trade levels stored apart from fill f | TODO | Claude (tracker schema) ; Codex-sized: no: migration ; TODO |
| T-1186 | Architecture: deterministic evidence state for each personal | IN PROGRESS | Claude (tracker) ; Codex-sized: no ; IN PROGRESS; rule set built, not wired; needs T-1044 first |
| T-1191 | [owner OK needed, after 15 Nov] Cloud: single live Kite writ | TODO | Claude (cloud) ; Codex-sized: no ; After 15 Nov + owner OK |
| T-1192 | Research: historical lot sizes for MODELLED backtest trades | TODO | Claude (backtest research) ; Codex-sized: no ; TODO |
| T-1193 | Configuration: registry guard covers trading-relevant code c | TODO | Claude (config registry) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-1195 | AI off by default: the server and decisions AI panels say 'A | TODO | Claude (server/decisions) + Codex (web panels) ; Codex-sized: no ; TODO; overlaps T-1219/T-1296/T-1329 |
| T-1197 | Insight: previous-session lookups (previous_indices, previou | TODO | Claude (insight_data) ; Codex-sized: yes (file, acceptance, test) ; TODO |
| T-1200 | Remove the Athena name completely: folders, packages, env va | TODO | Claude (repo-wide rename) ; Codex-sized: no ; Acceptance not met: git grep -il athena finds 194 files outside board |
| T-1216 | decisions GET /api/operations/board: one cached single-fligh | IN REVIEW | Claude (decisions ops board) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct: AI ReadTimeout, live-signals metrics null (history/restarts fixed by T-1333) |
| T-1217 | AI admin board at /ai inside MIA (top tab, footer link, g a) | IN REVIEW | Claude/Codex (web /ai; now moved by T-1403) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct 11:51: AI status read too slow -> UNAVAILABLE |
| T-1219 | AI-off state on the board: plain 'AI is off (on demand; trad | IN REVIEW | Claude (web AI-off block) ; Codex-sized: no: root cause in T-1216 ; LIVE CHECK FAILED 22 Oct 11:51: slow read shown as 'AI off' |
| T-1223 | News moves to /ai/news (out of the trading nav), rebuilt on  | IN REVIEW | Claude (web news) ; Codex-sized: no: root cause T-1216/T-1296 ; LIVE CHECK FAILED 22 Oct 11:50: 'AI is off' while AI runs |
| T-1224 | [Research only] Partial booking at T1 plus stop-to-cost vs t | TODO | Claude (research) ; Codex-sized: no ; Research only; owner approval before any config change |
| T-1226 | [Research only] Active OI strikes (highest call/put writing) | TODO | Claude (research) ; Codex-sized: no ; Research only |
| T-1228 | [Research only] Confirmed-break entries: hourly close beyond | TODO | Claude (research) ; Codex-sized: no ; Research only |
| T-1229 | [Research only] Sector-aligned stock option selection: puts  | TODO | Claude (research) ; Codex-sized: no ; Research only |
| T-1247 | RECURRING: option idea alerts fire then vanish seconds later | IN REVIEW | Claude (alerts/ideas) ; Codex-sized: no ; RECURRING; LIVE CHECK FAILED 22 Oct 11:50: 45 FIRED->RESOLVED WATCH_ONLY_THIN pairs (NO_QUOTE at save) |
| T-1248 | Desk position alerts flap: Target/Stop approaching fires and | IN REVIEW | Claude (alerts facts) ; Codex-sized: no ; LIVE CHECK FAILED 22 Oct 11:50: STOP_APPROACHING fired 76 s after STOP_HIT |
| T-1250 | Shrink the service import-boundary exceptions in owners.yaml | TODO | Claude (architecture) ; Codex-sized: no: many cross-service moves ; TODO |
| T-1251 | Shrink the ownership exceptions in owners.yaml (cross-servic | TODO | Claude (architecture) ; Codex-sized: no ; TODO |
| T-1252 | Review the three in-service clock schedules outside batches. | TODO | Claude (architecture decision per loop) ; Codex-sized: no ; TODO |
| T-1257 | [MIA-to-AIAD Migration] Verify the stored-news copy before r | TODO | Claude (AIAD news) ; Codex-sized: no ; After T-1159 live check; owner verification required |
| T-1259 | [MIA-to-AIAD Migration] Feed the server's news-derived marke | TODO | Claude (server news readers) ; Codex-sized: no ; TODO |
| T-1262 | [Quantitative Research] PBO via CSCV for certification (MAST | TODO | Claude (research stats) ; Codex-sized: no ; TODO |
| T-1265 | Performance: Desk monitor and Insight indices slow in market | TODO | Claude (performance umbrella) ; Codex-sized: no ; Fixes split into T-1266/T-1267/T-1268 |
| T-1283 | Heavy pages still above the 330 KB budget: Desk shell, Dev b | TODO | Codex (web page weight) ; Codex-sized: no: files not named ; TODO; overlaps T-1400/T-1404 budgets |
| T-1296 | News page says 'AI is off: not analysed' and Knowledge UNAVA | TODO | Claude (AIAD summary + web news) ; Codex-sized: no ; TODO; note commit 4443fbd4 tagged T-1296 is the quote-flapping fix, not this |
| T-1298 | Every alert sound says where it came from: a 'last sound' li | TODO | Codex (web shell) + Claude (alerts-fx) ; Codex-sized: yes-ish (test + files named) ; TODO |
| T-1299 | live-signals uses the most CPU (15% of a core) and candle-hi | TODO | Claude (signal engine) ; Codex-sized: no ; TODO |
| T-1302 | Developer text on trader screens: System 'Platform operation | TODO | Codex (web text) ; Codex-sized: partly: test command is a placeholder ; TODO; pages being rebuilt by T-1402/T-1403 |
| T-1306 | Shell alerts arrive by push: listen to /api/orchestrator/eve | TODO | Codex (web shell) ; Codex-sized: yes (file, test) ; TODO |
| T-1307 | A forced batch job ignored the market-hours guard (backtest  | TODO | Claude (batch_scheduler) ; Codex-sized: yes (file, test) ; TODO |
| T-1311 | Charts live check 22 Oct: position levels differ between Des | TODO | Claude (Desk + tracker levels) ; Codex-sized: no ; TODO |
| T-1316 | Desk build: finer read/finish timers, alert feed/stats reads | IN REVIEW | Claude (Desk build) ; Codex-sized: no ; Live partial 22 Oct 13:42: shared annotation never hits, quote wait always full; row says stays open |
| T-1317 | live-signals /bars claims gap-free coverage for a series tha | TODO | Claude (signal engine /bars) ; Codex-sized: no ; TODO |
| T-1318 | GET /api/orchestrator/history?limit=8&view=full answered HTT | TODO | Claude (orchestrator history) ; Codex-sized: yes (repro + test) ; TODO |
| T-1325 | Desk 'What this is and is not' popover pushes the Desk 185 p | TODO | Claude (Desk v2) ; Codex-sized: yes (test file named) ; TODO; check if T-1401 removed it |
| T-1326 | Desk 'Market context' card stays 'Context: loading...' forev | TODO | Claude (Desk v2) ; Codex-sized: yes (test file named) ; TODO |
| T-1327 | Same open position shows two prices: Desk row stale Kite sna | TODO | Claude (Desk/Tracker price source) ; Codex-sized: no ; TODO |
| T-1328 | Dashboard heatmap index switch hits the Kite quote limit (50 | TODO | Codex (web Dashboard heatmap) ; Codex-sized: no: test placeholder, quote limiter is backend ; TODO |
| T-1344 | Quote tape: record depth and keep quoting THIN contracts unt | TODO | Claude (quote tape) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-1346 | Alert review loop phase 2: holdout-once ledger, staged_param | TODO | Claude (alert review phase 2) ; Codex-sized: no ; TODO |
| T-1375 | UI tests: assert behaviour and the trader's needs, not a fro | TODO | Claude + Codex (UI tests) ; Codex-sized: no ; TODO |
| T-1378 | Coordinator recover fails when a stopped task worktree is al | TODO | Claude (coordinator) ; Codex-sized: yes (acceptance, test) ; TODO |
| T-1379 | cleanup-check run in WSL reports Codex's live Windows worktr | TODO | Claude (cleanup-check) ; Codex-sized: yes (test) ; TODO |
| T-1383 | Test a day: pick a recorded date, run the whole app on it in | TODO | Claude (Test a day umbrella) ; Codex-sized: no ; Children T-1386..T-1393 |
| T-1392 | Test a day 7/8: runner via jobs spool + read-only TEST API + | TODO | Claude (runner + Desk Review) ; Codex-sized: no ; TODO |
| T-1393 | Test a day 8/8: headless candidate mode + nightly batch + fo | TODO | Claude (batch candidates) ; Codex-sized: no ; TODO |
| T-1394 | One UI layout for the whole app: every page (Desk + web) use | IN PROGRESS | Claude (UI umbrella) ; Codex-sized: no ; Umbrella of T-1395..T-1405; children open |
| T-1399 | UI B4 + B4b: shell - one header, right rail (Market & status | IN PROGRESS | Claude (web shell) ; Codex-sized: no ; 60 e2e fails in 25 old specs to port; 45 baselines need review |
| T-1405 | UI B6: one data layer and render discipline in the web app - | TODO | Claude (web data layer) ; Codex-sized: no ; TODO |
| T-1425 | UI feature inventory and no-loss guard for T-1394 | IN REVIEW | Claude (UI guard) ; Codex-sized: no ; Spec not yet run against a production build |
| T-1429 | 5-minute option ideas fall behind through the day (slow pass | TODO | Claude (ideas slow pass) ; Codex-sized: no ; TODO; root cause recorded 23 Oct |
| T-1430 | Stricter approaching detection, stored-aware (no notice afte | TODO | Claude (staged ideas) ; Codex-sized: no ; TODO; follow-up of T-1428 |
| T-1431 | Header shows false 'Kite STALE' on Options and Charts (stale | TODO | Codex (web shell) ; Codex-sized: yes (file:line, fix, acceptance, test) ; New 23 Oct 14:18 (uncommitted board edit) |
| T-1432 | Options Rules table wraps 'NEUTRAL' mid-word | TODO | Codex (web Options) ; Codex-sized: yes (file, acceptance, test) ; New 23 Oct 14:18 (uncommitted board edit) |
| T-1433 | Trades 'How the money is counted' shows internal codes | TODO | Codex (web Trades) ; Codex-sized: yes (file, acceptance, test) ; New 23 Oct 14:18 (uncommitted board edit) |
| T-1434 | Backtest KPI reads '224 of 30 trades' (misleading fraction) | TODO | Codex (web Backtest) ; Codex-sized: yes (file:line, acceptance, test) ; New 23 Oct 14:18 (uncommitted board edit) |
| T-1435 | News feed says '4 sources failed' but never names them | TODO | Codex (web News) + server error names ; Codex-sized: yes for the UI part (file:line named) ; New 23 Oct 14:19 |
| T-1436 | System Health shows Jobs 'UNAVAILABLE' while the jobs servic | TODO | Claude (jobs metrics) ; Codex-sized: no: cause unknown ; New 23 Oct 14:19 |
| T-1437 | Desk 'held by backtest' cards show 'no live quote' | TODO | Claude (Desk quotes for held cards) ; Codex-sized: no ; New 23 Oct 14:19 |
| T-1438 | Holdings 'Today' shows ₹0 / 0.00 % during market hours | TODO | Claude (holdings payload) then web ; Codex-sized: no: server payload check first ; New 23 Oct 14:19 |
| T-1439 | Options page first load ~5.4 s | TODO | Codex (web Options perf) ; Codex-sized: no: profiling first ; New 23 Oct 14:19 |
| T-1400 | UI B5: performance harness - per-page budgets from config, C | TODO | Claude (UI perf harness) ; Codex-sized: no: test cmd present, files not named ; TODO |
| T-1401 | UI P1: Desk on the template - KPI strip, space-optimised Lis | IN REVIEW | Claude (Desk v2) ; Codex-sized: no ; In develop (96bdf014), not deployed; desk-v2-b/-c suites still failing |
| T-1402 | UI P2-P4: Trades + Holdings, Dashboard, Options on the templ | IN REVIEW | Claude (web pages, UI rebuild) ; Codex-sized: no ; In develop (1ac96700), not deployed; 25 Dashboard unit tests still on retired layout |
| T-1403 | UI P5-P8: System (+AI, Dev board), Backtest (+Paper results, | IN REVIEW | Claude (web pages, UI rebuild) ; Codex-sized: no ; In develop (8ed9629f), not deployed; baselines need re-take + review; precheck not run |
| T-1404 | UI F2: live performance probe per page in the post-deploy sm | TODO | Claude (smoke probe) ; Codex-sized: no ; TODO |
| T-1202 | Docker: remove the one-time rename migration (old service na | TODO | Claude (deploy) ; Codex-sized: yes (files, acceptance, test) ; TODO; T-1201 deployed |
| T-1203 | Session page: read the F&O ban-list times from mia/config/ba | TODO | Codex (web Session page) ; Codex-sized: yes (files, acceptance, test) ; TODO; path now mia/web |
| T-1204 | Retire the rest of the WSL runtime tier (scripts and launche | IN REVIEW | Claude (ops) ; Codex-sized: yes: delete mia/scripts/dev/*, mia/.vscode/tasks.json task; test pytest tests/ops ; LIVE CHECK FAILED 22 Oct 11:56: systemctl callers remain |
| T-1205 | Docs: drop the WSL/systemd runtime from README, OPERATIONS,  | TODO | Claude (docs) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-1206 | AIAD: token-guarded POST /v1/knowledge/intake and /v1/warm,  | TODO | Claude (AIAD + jobs) ; Codex-sized: no ; TODO |
| T-1208 | One config reader: web shell/context and market-insight/cont | TODO | Claude (web handlers + Orchestrator api) ; Codex-sized: no: cross-service ; TODO |
| T-1209 | One live-price stream path: retire the web SSE proxy app/api | TODO | Codex (web stream path) ; Codex-sized: yes (files, acceptance, test) ; TODO |
| T-286 | Keep runtime data and credentials in the Windows project dat | IN PROGRESS | Claude (data root) ; Codex-sized: no ; IN PROGRESS, stale since 13 Oct; rollback drill + owner verification remain |
| T-294 | Rule-change candidates for validation (trading domain change | BLOCKED | Claude (rules study) ; Codex-sized: no ; BLOCKED on 20 labelled sessions (T-211), then owner D-18/D-19/D-22 |
| T-367 | Harden local API mutations and tool access | IN REVIEW | Claude (security) ; Codex-sized: no ; Part 1 deployed 17 Oct; remaining API token on write routes, AIAD token scope, owner questions |
| T-370 | Audit P1-3 Dead code and dead settings removal (D-007, L-001 | IN REVIEW | Claude (lead review) ; Codex-sized: no ; Settings/registry + dormant ALERT-chain decisions open since 9 Oct (stale) |
| T-488 | Claude: ADR-16 database layer: one connect helper in market_ | IN REVIEW | Claude (DB layer) ; Codex-sized: no ; Slice 1 only; remaining list in status (stale since 10 Oct) |
| T-490 | Harden broker-login role checks, passcodes and incident hand | IN REVIEW | Claude (security) ; Codex-sized: no ; Same remaining scope as T-367 |
| T-491 | Add cached platform health and performance monitoring | IN REVIEW | Claude (ops) ; Codex-sized: no ; Open: budget report in evening bundle (bundle missing, T-919) |
| T-495 | Claude: event annotation from `market_events` (results, RBI, | IN REVIEW | Claude (event annotation) ; Codex-sized: no ; FAIL live 16 Oct; event_check depends on T-848 |
| T-496 | Calibrate option liquidity, slippage and near-ban warnings | IN REVIEW | Claude (liquidity calibration) ; Codex-sized: no ; Re-measure slippage after 5 recorded sessions (now available) |
| T-498 | Claude: provenance and data hygiene (audit K5, K7): staged l | IN REVIEW | Claude (provenance) ; Codex-sized: no ; Slices remaining; audit add-on needs owner approval |
| T-501 | Claude: risk and sizing records: ordered alternatives when a | IN REVIEW | Claude (risk records) ; Codex-sized: no ; Remaining list in status (stale since 16 Oct) |
| T-502 | Codex takeover: activated-idea STOP_HIT / invalidation visib | IN REVIEW | Claude (alert policy) ; Codex-sized: no ; Early-exit study and Review measures open (stale since 10 Oct) |
| T-504 | Claude: release tooling and trust: replay soak in the promot | IN REVIEW | Claude (release tooling) ; Codex-sized: no ; Parts 2+ open (stale since 9 Oct); release flow now PR + mm deploy |
| T-561 | Research opening-range breakouts without enabling live signa | TODO | Claude (research) ; Codex-sized: no ; TODO research |
| T-604 | Research safe rules for option-selling ideas | TODO | Claude (research) ; Codex-sized: no ; Parked as future by user 9 Oct |
| T-211 | **Validate the strategy research on enough data** (consolida | BLOCKED | Claude (validation) ; Codex-sized: no ; BLOCKED: waiting for >= 20 labelled sessions |
| R-103 | (user, 6 Oct) Multi-agent forensic audit and production-read | TODO | Claude (audit programme) ; Codex-sized: no ; children T-367, T-368, T-370, T-373, T-376 still open |
| R-104 | (user, 6 Oct) The system has two jobs: create alerts and tra | IN PROGRESS | Claude ; Codex-sized: no ; same open children as R-103 |

## E. NEEDS OWNER DECISION / ACTION (35)

| id | title | status | reason / evidence / check |
|---|---|---|---|
| T-781 | Laptop blue screen 15 Oct ~09:10 IST: VIDEO_TDR_FAILURE (0x1 | TODO | Owner updates the NVIDIA driver (owner action, since 15 Oct) |
| T-857 | Strategy: a burst of same-direction ideas at the open is one | IN REVIEW | Pick an open-burst cap variant from the REPLAY scores, or keep current |
| T-903 | Upgrade the web app from Next.js 14 to the patched 15.5.x li | TODO | Approve the Next.js 14 -> 15.5 upgrade (audit restriction: no implementation without owner approval) |
| T-928 | The first 15 minutes after the open are still a hard block i | IN REVIEW | Keep or drop the 15-minute post-open block (study done, CONVENTION label) |
| T-1067 | News as evidence, not a news archive: keep company events, 9 | TODO | Approve news retention/data movement (audit: owner approval before data movement) |
| T-1083 | Docker kept lean and tracked: a morning clean start before t | IN PROGRESS | OK the scheduled 07:30 clean start task and admin Docker disk compaction (stale since 20 Oct) |
| T-1087 | Main text too bright (near-white #e7eaef): one softer text c | IN REVIEW | Approve the softer text colour after the before/after view (tokens live) |
| T-1137 | Two stacks on one PC: production Docker (owner, :3300, the o | IN REVIEW | Approve the read-only market-data-only network for the dev mirror (live check FAILED 22 Oct: joins whole prod backend) |
| T-1148 | Kite: serve polled quotes from the WebSocket (signal engine) | TODO | Approve WS-first quotes / subscription changes (audit restriction; partly done by T-1314) |
| T-1149 | [Market Data] Reject malformed and non-finite packets before | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1150 | [Backtesting] Invalidate cached evidence when the shared fee | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1151 | [Risk Governance] Verify the deployed effective policy and c | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1153 | [Optimization] Record bounded experiment manifests and every | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1154 | [Optimization] Run resumable bounded searches through the ex | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1156 | [Quantitative Research] Audit EMA44 usage and preregister a  | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1157 | [Backtesting] Resolve historical fee schedules by trade date | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1160 | [Testing] Prove the full deterministic path survives optiona | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1161 | [Configuration] Version mutable regime thresholds without ch | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1163 | [Collaboration] Align native worktree task records and the D | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1164 | [Observability] Carry durable market-event lineage through d | TODO | Audit backlog: owner approves implementation (row restriction) |
| T-1176 | [owner OK needed] Architecture: one candle owner (Orchestrat | IN REVIEW | [owner OK needed] one candle owner (built in e5d717e3); also expose bar_source counters for the live check |
| T-1184 | [owner decision] Desk shows system alerts only and approval  | TODO | Desk shows system alerts only + approval means 'Monitoring' (holds T-1005/T-1036/AT tickets) |
| T-1261 | Alerts button opens the Desk on the alerted card (scroll + f | IN REVIEW | Whether action-tier alerts (new idea/activated) drive the Alerts chip + focus (live check FAILED 22 Oct 11:54) |
| T-1263 | [Strategy Registry] Approval withdrawal, suspension, rollbac | TODO | Approve building approval withdrawal/suspension/rollback (row: owner approval before implementation) |
| T-1264 | Backtest gate: retire shadow mode, enforce once the owner ha | TODO | Approve certified cells so the backtest gate can leave shadow mode |
| T-1281 | Desk Review menu repeats other pages: keep 3 Desk views, giv | TODO | Review the reworked Desk Review menu plan (merged then reverted 22 Oct) |
| T-1336 | Backtest study: do MIA's rules make money on hard-to-exit co | IN REVIEW | Accept PROVISIONAL hard-to-exit study result ('keep collecting') or ask for more |
| T-1342 | Staged breakdown activates on a one-bar wick out of a tight  | IN REVIEW | Staged-breakdown activation variants: keep all off, or forward paper test A and D |
| T-1350 | Pending idea whose premium closes at/below its stop before e | IN REVIEW | Turn on the default-off 'premium at/below stop cancels pending idea' candidate |
| T-1382 | Mockup: Board view of the Desk (Waiting / Decide now / In my | TODO | Review the Board-view mockup vs list Desk (owner decides) |
| T-1385 | Confirm with the owner: chart last-price pill no longer show | TODO | Confirm the chart last-price pill without the 'ticks ...' word is wanted |
| T-824 | Research metrics: daily IV series from the NSE F&O bhavcopy; | IN PROGRESS | OK to download one real NSE F&O bhavcopy to confirm IV derivation |
| T-298 | Legal and terms checks by a professional: personal-use bound | BLOCKED | Owner arranges professional legal/terms review (BLOCKED) |
| T-368 | Make replay and backtest evidence chronological and reproduc | TODO | Approve the replay/backtest reproducibility work (audit restriction) |
| T-113 | Rotate the Kite API secret after the secure migration | TODO | Owner rotates the Kite API secret (owner action, since 9 Oct) |

TOTALS {'A': 26, 'B': 112, 'C': 27, 'D': 148, 'E': 35} sum 348 open 348
MISSING []
EXTRA ['T-1428']
