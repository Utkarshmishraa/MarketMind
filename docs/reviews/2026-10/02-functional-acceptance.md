# 02 — Functional, black-box and acceptance test report (Lead Tester)

Product review T-232 (R-076). Branch `product-review-2026-10`. Run on Mon 5 Oct 2026, 17:40–18:05 IST, market closed,
on the RTX 2060 development machine (Windows 11 + WSL2 Ubuntu-22.04).

**System under test:** the deployed WSL stack at commit `e5ca6aa` (`/health` → `"commit":"e5ca6aa"`), mode SHADOW,
Telegram forwarding off. The working tree is three commits ahead (`1ea853e`, `4d9fc90`, `26d1e91`): those add the
review programme, T-231 phone access and the T-236 board entry. T-231 is therefore **not deployed** here and its
pages are BLOCKED, not failed.

**Method.** (1) HTTP GET sweep of every route in the four OpenAPI documents (:8000, :8001, :8002, :8004) and the
Next routes on :3000. (2) Headless Chromium (Playwright from the deployed client `node_modules`) over 25 Athena
routes and the five Orchestrator tabs at 1366 × 768 and 390 × 844; every non-GET request made by a page was
answered inside the browser and never reached a service. (3) Negative tests with curl. (4) Code reading for the
suspected cause of each defect. Scripts and screenshots are in the session scratchpad, not in the repository.

**Privacy.** The user's open positions are on this machine. This report gives counts and field names only; no
quantities, prices or rupee P&L of personal trades (R-080 rule).

**What I changed or called beyond plain reads (full disclosure).**
- `python scripts/board_summary.py` was run to read the counts; without `--check` it rewrites the status block of
  `docs/BOARD.md`. I restored the file at once (`git checkout -- docs/BOARD.md`; `git status` shows no tracked
  change). The side effect is itself finding FT-44.
- `GET /api/broker/kite/diagnostics` (through :3000) makes five read-only Kite calls on the server
  (profile, margins, quote × 2, historical). It is a GET and changed nothing, but it is a Kite call I did not
  intend. Chart and quote GETs also read Kite through the services.
- POSTs sent: only (a) cross-site probes with `Origin: http://evil.example` — all refused with 403 before any
  handler ran; (b) `approve`/`reject`/`links` in `mode=replay` against the non-existent id `NOSUCH-EVENT`/`NOSUCH`
  (404 / 409 / 422). No live approval, link, sync, login, credential or order call was made.
- No throwaway instance was started; write paths were judged from the above and from code.

Result words: **PASS** / **FAIL** / **BLOCKED** (could not be run; reason given). "Built" is not "accepted".

---

## 0. Summary

| Severity | Count | Meaning |
|---|---|---|
| P0 | 0 | blocks trading-day use |
| P1 | 13 | wrong or misleading information |
| P2 | 26 | usability / robustness |
| P3 | 13 | cosmetic / hygiene |
| **Total** | **52** | plus 3 BLOCKED areas (phone access, live approve → link flow, in-session behaviour) |

No P0: with the market closed nothing stopped a page from loading, no page threw a JavaScript error, and every
cross-site write was refused. But five P1s sit exactly on the screens the user watches during a session (Active
trades P&L, Personal trades list, sticky TEST mode, index-plan card, merged idea lifecycles) and should be treated
as "fix before the next session" items.

What works and should be kept: cross-site guard on all five services; replay links refused; stale-quote marking;
SHADOW / forwarding-off shown everywhere; the Orchestrator Triggered tab no longer reshuffles in steady state
(layout shift 0.0007 in 45 s); personal events are no longer in the approval queue; parameter validation on most
Orchestrator and Tracker routes.

---

## A. Functional and black-box test matrix

### A1. Orchestrator dashboard (`http://127.0.0.1:8001/`, also embedded at `:3000/orchestrator`)

| ID | Area / check | Expected (requirement) | Observed | Result | Evidence |
|---|---|---|---|---|---|
| O-01 | Page load, 5 tabs | Loads, no script errors | Title "MARKET INTELI ASSIST — NIFTY F&O"; tabs Triggered, Markets, Replay, Evidence, Operations; 0 page errors. Network never goes idle (see O-20) | PASS | Playwright `orch.cjs`: `pageErrors: []` |
| O-02 | Top bar | NIFTY price, change, H/L/VWAP, provider state, mode, IST clock | Price shown; change, H, L, VWAP all "—"; text clipped at 1366 px ("H — L — V…"); Zerodha STALE, Insight STALE, SHADOW, IST clock | FAIL (FT-25) | screenshot `orch-live-triggered.png`; `GET :8004/api/market/indices` has high/low/percent_change |
| O-03 | Active trades: content | Only OPEN positions, Zerodha-style names, SL / targets / verdict (R-074 3, R-072) | 2 rows = Tracker `status=open` count; names "NIFTY 6th w OCT … CE"; SL, T1/T2, verdict EXIT, last alert; LTP marked "stale" | PASS | `GET :8001/api/orchestrator/monitor` → `counts.active: 2`, `quote_stale: true`, `quote_age_seconds: 601.8` |
| O-04 | Active trades: P&L column | P&L agrees with LTP, average and quantity, and with the verdict text | `pnl` ≠ (ltp − avg_price) × quantity on both rows (ratio 0.55 and 6.5), while `pnl_pct` and the verdict headline use (ltp − avg) × quantity. Same row shows two different losses; header "open P&L" sums the inconsistent column | **FAIL (FT-01, P1)** | `/monitor` → `active[].pnl`, `pnl_pct`, `verdict.headline` |
| O-05 | Active trades: order | Latest / active on top (R-081) | Server order "carried first, then entry time" = oldest first | FAIL (FT-19) | `ideas-view.js:1218` comment; `/monitor` `opened_at` ascending |
| O-06 | Active trades: closed leave | Closed positions not shown (R-074 4) | 18 closed today not listed; header shows "18 closed today (gross …) → Athena · Personal trades" | PASS | `/monitor` → `closed_today.count: 18`, `config.closed_linger_seconds: 0` |
| O-07 | Active trades at 1366 px | Verdict and last-alert readable | Verdict headline cut ("Exit — open loss … i…"), last-alert time cut off | FAIL (FT-21) | screenshot |
| O-08 | Approval queue: content (live) | Only actionable ideas; no personal events (R-074 1) | 0 pending; 98 PERSONAL_TRADE rows are `ALERT_ONLY`; all idea rows `LAPSED` with "lapsed: end of session" | PASS | `GET /api/orchestrator/inbox?mode=live&limit=500` → ALERT_ONLY 98, APPROVED 1, LAPSED 288; `pending_by_segment {FNO:0, STOCK:0}` |
| O-09 | Approval queue: what is "an item" | One item per trade idea | Queue categories include WATCHLIST and every lifecycle notice of an idea (targets, trails, stops). In the TEST queue the first three rows are "STOP HIT" events with Approve / Reject | FAIL (FT-09) | `config/ideas.yaml:141-145`; Playwright replay `queueFirst` |
| O-10 | Approval queue: order | Latest on top (R-081) | "oldest first" by design; rows show HH:MM without the date, so a queue spanning two sessions reads 11:35, 11:40, 11:45, 09:30, 09:45 | FAIL (FT-18) | Playwright replay `queueFirst`; `ideas-view.js:971` |
| O-11 | Approve → "Approved — waiting for entry" → link on buy | R-074 2 | Not run: needs a live pending idea and a live approval, both out of scope | BLOCKED | covered only by `test_monitor_links.py`, `test_t229_inbox.py` |
| O-12 | Alerts feed | Newest first, readable contract names | 30 rows newest first; shows raw `NIFTY26O0622500CE`, truncated to "NIFTY26O062…" at 1366 px and on the phone, so the strike — the only difference between the two positions — is cut off | FAIL (FT-20) | `/monitor` → `alerts[].title: "LIMIT_STOP_ADVISED · NIFTY26O0622500CE (personal)"`; screenshot |
| O-13 | MIA ideas (paper): labelling | Clearly not the user's trades (R-074 5) | Collapsed section "MIA ideas (paper) · 6 open · 19 in history — … not your trades"; each card "PAPER · not your trade" | PASS | Playwright `ideasText` |
| O-14 | MIA ideas (paper): correctness | One card = one idea lifecycle; closed/expired leave the open list | UNITDSPR OCT 1380 CE card reads "ACTIVE · ACTIVATED … Recorded TARGET 1 HIT": two lifecycles on one idea id. 28 option ideas still ACTIVE at 17:45, two of them INTRADAY ideas opened 30 Sep and 1 Oct | **FAIL (FT-08 P1, FT-23)** | `GET /api/orchestrator/ideas?mode=live&limit=500` event lists (section C4) |
| O-15 | "Untracked (n)" toggle | Count of hidden ideas | Shows "Untracked (0)"; the API has 24 option + 51 stock ACTIVE ideas with `notify:false` | FAIL (FT-22) | `…/ideas?notified_only=true` → 42 ACTIVE; `notified_only=false` → 117 ACTIVE |
| O-16 | Live / Replay switch | TEST clearly labelled; live is the default on a trading day | TEST banner, TEST chip per row, "never forwarded" — good. But the choice is stored in `localStorage` and `test_mode.enabled` is `true`, so the page reopens in TEST and hides Active trades, waiting list and alerts | **FAIL (FT-05, P1)** | `ideas-view.js:11,1484,1511`; `GET /api/orchestrator/test-mode` → `enabled:true` |
| O-17 | TEST queue | Old TEST rows do not pile up | 172 PENDING_APPROVAL (88 F&O, 84 stock) from 30 Sep / 1 Oct, received 2 Oct, each with Approve / Reject | FAIL (FT-07) | `GET /api/orchestrator/inbox?mode=replay&limit=500` → `counts {PENDING_APPROVAL:172}` |
| O-18 | Index plan card | Names the CE and PE to watch; information only (T-234, T-225 D4) | TEST: "CE not named (rerun replay)" / "PE not named (rerun replay)", TEST chip, Approve / Reject. Live card of 5 Oct did name both contracts and lapsed at the close | **FAIL (FT-06, P1)** | section C1 |
| O-19 | Approval-item chart | Readable size; page scroll never captured (T-233) | Chart 1276 × 260 px, starts 580 px down the opened row (below the fold at 768 px). Wheel over the chart: page scrolled 0 px and the chart zoomed; same wheel outside: page scrolled 720 px | FAIL (FT-16, FT-17) | section C2 |
| O-20 | Polling cost | Quiet page | In 45 s: `/history` 25 requests (133 KB each, every 2 s from `trade-alarm.js` although mode is SHADOW), `POST /refresh` every 30 s per open tab, `POST /replay/kite` on every page load | FAIL (FT-26) | Playwright `poll45s`; `trade-alarm.js:55`, `dashboard.js:420`, `replay-view.js:39` |
| O-21 | Stability (jumping) | No reshuffle (R-074 6) | Triggered tab, live: cumulative layout shift 0.050 during load, 0.0007 over the next 45 s; rows patched by key | PASS | Playwright `cls45s: 0.0007` |
| O-22 | Markets tab | Default 1m / 5m / 15m / 1h, 1D selectable; open personal trades charted (R-073) | Frames `['1m','5m','15m','60m']` + selector; 14 canvases rendered; `watch/chart` returns 500 candles for 1m and 5m. Index picker lists ~100 indices including G-Sec and HANGSENG BEES-NAV | PASS (FT-41 cosmetic) | `option-alerts.js:5`; `GET /api/orchestrator/watch/chart?instrument_token=256265&timeframe=1m` → 200, 500 candles |
| O-23 | Replay tab | Loads a session on request | Fires `POST /replay/kite` on page load before the tab is opened; blocked by my read-only guard so the chart itself is BLOCKED | BLOCKED (FT-26) | Playwright: "Kite replay unavailable: Read-only verification" |
| O-24 | Evidence tab | Real values or an honest "unavailable" | Regime, direction and technicals shown. Market breadth card shows "STUB", "STUB", "Live breadth feed not yet wired" while `/breadth` returns 27 / 21. "Supertrend 22491.35 1" (raw direction). VWAP always "—" | FAIL (FT-13, FT-25) | Playwright `tab_Evidence`; `GET /api/orchestrator/breadth` |
| O-25 | Operations tab | True service and batch state | Release BLOCKED with reasons (correct in SHADOW). INCIDENT "Today's F&O ban list was not loaded … ban status is unknown" although the ban list for today is stored | **FAIL (FT-10, P1)** | `GET /api/orchestrator/ban-list` → 3 entries `as_of_date 2026-10-05`; `GET /api/orchestrator/batch-health` → `FO_BAN_LIST_NOT_LOADED` |
| O-26 | DEMO labelling | DEMO data never looks live | `/demo` → `"mode":"SIMULATED","warning":"This is DEMO data. Do NOT act on it."`; sample option chart symbol "DEMO NIFTY PE — NOT A LIVE CONTRACT"; banner hidden in SHADOW | PASS | `GET /api/orchestrator/demo`, `/demo/option-chart` |
| O-27 | Phone width (390 px) | Usable monitor (R-075) | No page-level horizontal scroll, but the Active trades table is 894 px inside a 314 px box: only the Name column is visible. Provider pills lose their names ("STALE STALE") | FAIL (FT-30) | Playwright `tableOverflow {scrollW:894, clientW:314}`; `orch-mobile-triggered.png` |

### A2. Orchestrator API

| ID | Call | Expected | Observed | Result |
|---|---|---|---|---|
| OA-01 | `GET /health` | Honest component state | `platform healthy`, zerodha connected with detail and check time, telegram disabled, notifier deferred | PASS |
| OA-02 | `GET /api/orchestrator/status` | Mode, providers with freshness | SHADOW; both providers STALE with "Market closed: no fresh quotes are expected (not an outage)". Insight row is still called `FYERS`, `last_success_at 2026-10-03`, `error_count 2487` | PASS (FT-39 naming) |
| OA-03 | `GET /api/orchestrator/monitor` | T-229 read model | 200 in 0.4 s, 15 KB; `active`, `waiting`, `queue`, `alerts`, `closed_today`, `version` | PASS |
| OA-04 | `GET /api/orchestrator/inbox?mode=live&limit=500` | List | 200, **1.2 MB**, 1.2 s | PASS (FT-27 size) |
| OA-05 | `GET /api/orchestrator/ideas?mode=live&limit=500` | List | 200, **2.2 MB**, 1.7 s; capped at 500 of 642 | PASS (FT-27 size) |
| OA-06 | `GET /breadth`, `/market/regime`, `/signals` after the close | Stale data labelled | All three say `"status":"LIVE"` at 17:44 IST. Breadth `top_contributors` = first five symbols alphabetically, each `net_change: 0`; `total: 48` of 50 | FAIL (FT-13) |
| OA-07 | `GET /api/orchestrator/options` | Option evidence | `UNAVAILABLE: "No live option-chain provider is configured."` although :8004 serves the Kite chain | FAIL (FT-39) |
| OA-08 | `GET /api/operations/summary` | Agrees with `/health` | INSIGHT `DEGRADED` (probe got HTTP 404) while `/health` says `insight: healthy` | FAIL (FT-38) |
| OA-09 | `GET /api/orchestrator/release` | Blocked with reasons in SHADOW | `BLOCKED`, three failing gates named | PASS |
| OA-10 | `GET /api/orchestrator/ideas/config` | Limits from config | daily loss 2500, per trade 1500, min R:R 1.5, `idea_gate.mode: enforce`, `backtest_gate.mode: shadow` | PASS |
| OA-11 | `GET /api/orchestrator/contract-facts` | Kite facts (R-068) | source KITE, lot sizes, expiries, `ready_time_ist 08:35` | PASS |
| OA-12 | `GET /api/orchestrator/paper-trades`, `/batch/daily` | Empty state | `{"items":[],"count":0}` | PASS |
| OA-13 | `GET /api/orchestrator/ideas/status` | Last pass time | `last_intraday_pass: null` after the 17:34 restart; nothing says when ideas were last computed | PASS (note) |

### A3. Athena pages (`http://127.0.0.1:3000`), desktop 1366 × 768 and phone 390 × 844

"CLS" is the cumulative layout shift measured while the page loads and settles (good < 0.1, poor > 0.25).

| ID | Page | Expected | Observed | Result |
|---|---|---|---|---|
| A-01 | `/` and `/dashboard` | Indices, heatmap, movers, research rail, stale and mode labels | 200, no script errors. Pills TEST MODE, QUOTES STALE, AFTER CLOSE; "50 stale". Header "BREADTH 31▲ 18▼" and Breadth tile "27▲ 21▼" on the same screen (FT-12). "NEWS" label clipped at 1366 px. CLS 0.10 desktop, **0.61–0.81 phone** (FT-28). TEST MODE pill is on all day because `test_mode.enabled` is true (FT-43) | FAIL |
| A-02 | `/session` Session control | Pre-open checklist; today's trades, open first | 5/6 checks; open rows first, then closed — good. "Session recorder FAIL … Last write 8013 s ago" and red "Recorder stale" pill after the recorder's own 15:35 stop (FT-24). Its total differs from two other pages (FT-02). Load 9.6 s (`/session/today` 5.2 s) | FAIL |
| A-03 | `/personal-trades` | Open positions only, open first, closed in history (R-074 4, user note 3) | Header "20 open"; section "Open positions" lists 20 cards, 18 marked CLOSED, oldest first, the 2 open ones last. Closed cards show a BOOK / TIGHTEN verdict (FT-03, FT-04). CLS 0.16 / 0.28 | **FAIL (P1)** |
| A-04 | `/insight` Market insights | Embedded Insight UI works on Kite data | Loads; four calls fail with **501**: `/api/signals/decision/{NIFTY,BANKNIFTY}`, `/api/signals/smart-money/{…}` (FT-29) | FAIL |
| A-05 | `/orchestrator` | Embeds the Orchestrator | iframe renders; same findings as A1 | PASS |
| A-06 | `/news` | Items with source and time | 200, items listed; `aiPreview.model: NOT_RUN` | PASS |
| A-07 | `/portfolio` | Holdings from Kite or a clear reason | "No holdings tracked yet — upload a CSV". Backend: `GET :8000/zerodha/holdings` → **503** "No broker account configured" and `/broker/active` → "No account connected", while `/broker/kite/status` → `connected:true` (FT-14) | FAIL |
| A-08 | `/backtesting` Research lab | Runs list | Renders; prints raw `2026-10-04T17:50:27Z` (FT-32) | PASS (cosmetic) |
| A-09 | `/chart` Live chart | Chart renders | 7 canvases, no errors | PASS |
| A-10 | `/system` System links | Links and health | Renders (2.6 s API) | PASS |
| A-11 | `/settings` | Kite section; data-source selector (R-067) | Tabs incl. "Zerodha API Connection", "Market data sources". `/api/data-sources` → selection KITE for all four data types, both providers healthy, rule "No automatic fallback". "Database Size (bytes) 236318720"; "Updated 05:50 pm IST" (12-hour) (FT-32, FT-33). Changing a source and saving credentials not exercised (live writes) | PASS (read) / BLOCKED (write) |
| A-12 | `/batches` Batch jobs | True job state | Job cards and alerts render; false ban-list incident (FT-10); "Observed 5/10/2026, 5:50:35 pm" without zone (FT-32); **CLS 0.65** (FT-28); instruction to "POST /api/orchestrator/ban-list" is not something a user can do from the page | FAIL |
| A-13 | `/development` | Counts equal the board | Header "116/150 tasks/reviews reported done". Deployed `docs/BOARD.md` has 155 ticket rows; five are silently dropped (FT-11) | **FAIL (P1)** |
| A-14 | `/finance`, `/audit`, `/ledger-maintenance`, `/chat` | Render or redirect | `/finance` 200 (7.6 s, AI call). `/audit`, `/ledger-maintenance` → 307 to Settings. `/chat` → 307 to `http://127.0.0.1:3100/?tab=knowledge` (hard-coded loopback; 292 px sideways overflow on the phone; raw UTC timestamp) (FT-31) | PASS (notes) |
| A-15 | `/fno`, `/signals`, `/analysis`, `/no-such-page` | 404 page | 404 | PASS |
| A-16 | `/login`, `/orchestrator-ui` | Login page; proxied dashboard (T-231) | **404 on the deployed build** — T-231 (`4d9fc90`) is not installed on this machine | BLOCKED |
| A-17 | All pages: script errors | none | 0 uncaught errors on 45 page loads; console errors only from the 501s (A-04) and 404s | PASS |
| A-18 | All pages: "undefined / NaN / Invalid Date / [object Object]" in text | none | none (the three hits on `/development` are ticket prose) | PASS |

### A4. Athena, Tracker and Insight-data APIs

| ID | Call | Observed | Result |
|---|---|---|---|
| T-01 | `GET :8002/api/tracker/personal/positions` | 20 items: CLOSED 18, OPEN 2; `?status=open` → 2; `?status=bogus` → 422. `sync.last_sync_status: "DEGRADED"`, `last_error: "All connection attempts failed"` left over from the 17:34 start (FT-37) | PASS (note) |
| T-02 | `GET :8002/api/tracker/personal/trades?from=…&to=…` | 18 items; 3 with `entry_at: null` (carried); all 18 `exit_price_basis: KITE_DAY_AVERAGE_EXIT`; `broker_realised` ≠ `gross_pnl` on all 18 | FAIL (FT-02) |
| T-03 | `GET :8002/api/tracker/risk-day` | `trades_taken 0, daily_loss_rupees 0.0` on a day with 20 personal positions — by design (docs/PERSONAL_TRADES.md), see B, R-072 | PASS (by design) |
| T-04 | `GET :8000/broker/kite/positions` | `status AVAILABLE`, open 2, net 12, day 12, `limitations` listed | PASS |
| T-05 | `GET :8000/broker/kite/trade-journal` | 60 fills, 33 same-day FIFO pairs, `costs_verified: false` | PASS (FT-02 basis) |
| T-06 | `GET :8000/broker/kite/ws-status` | `last_connect_error: "No module named 'src.services.market_data.kite_ws_client'"` | FAIL (FT-14) |
| T-07 | `GET :8000/portfolio` | `summary.bias: "Bullish"`, `positions[]` are two **news headlines** with `signal: INFORMATION` | FAIL (FT-15) |
| T-08 | `GET :8000/wealth/regime/current` | `TRENDING_LOW`, captured 4 Oct; Orchestrator says `TRENDING_BULLISH`; backtest gate says `TREND_DOWN` | FAIL (FT-46) |
| T-09 | `GET :8000/session/today` | 6 checks, recorder FAIL after hours; 5.2 s | FAIL (FT-24) |
| T-10 | `GET :8000/development/board` | `task_count 150, done_count 116`, `source BOARD.md` | FAIL (FT-11) |
| T-11 | `GET :8004/health`, `/api/market/session`, `/api/instruments/NIFTY`, `/api/snapshots/status` | provider KITE, token VALID, POST-CLOSE, lot 65, 375 snapshots each for NIFTY and BANKNIFTY, `keep_days 7` | PASS |
| T-12 | `GET :8004/api/market/indices` | `source: "KITE_CLOSED"`, timestamps in IST | PASS |

### A5. Negative and security tests

| ID | Test | Expected | Observed | Result |
|---|---|---|---|---|
| N-01 | `POST :8001/api/orchestrator/inbox/NOSUCH-EVENT/approve?mode=replay` with `Origin: http://evil.example` | 403 | `403 {"detail":"Cross-site request refused"}`; same for `reject`, `links/…/enter`, `replay/ideas`, `operations/events` | PASS |
| N-02 | Same with `Sec-Fetch-Site: cross-site`, `Origin: null`, `Origin: http://127.0.0.1:8001.evil.example` | 403 | 403 each | PASS |
| N-03 | Same with `Origin: http://127.0.0.1:3000` / `http://localhost:3000` / no Origin | reaches the handler | 404 "Inbox item not found" | PASS |
| N-04 | Evil-origin write to Athena (:8000), Tracker (:8002), Insight data (:8004), Next `/api/settings`, Next proxy `/mia-backend/…` | 403 | 403 on all five | PASS |
| N-05 | Replay links: `POST …/links/NOSUCH/{enter,skip,unlink}?mode=replay` | refused | 409 "Links are live-only; replay positions are never linked" (`enter` validates the body first: 422 without `position_id`) | PASS |
| N-06 | `GET …/monitor?mode=replay` | refused | 422 "The monitor covers live positions only" | PASS |
| N-07 | Bad `mode`, `segment`, `view`, `limit` (−1, 0, abc, 10⁸) on `/inbox`, `/ideas`, `/ideas/top`, `/history` | 422 | 422 with a clear message each | PASS |
| N-08 | Unknown ids: `/ideas/NOSUCH/chart`, `/ideas/NOSUCH/review`, `/evidence/nope`, `/explanation/nope`, `/alerts/nope/chart` | 404 | 404 each | PASS |
| N-09 | Unknown instrument: `/watch/chart?instrument_token=1`, `/watch/related?instrument_token=1` | 404 | **503** "Instrument must match exactly one current catalogue entry" | FAIL (FT-34) |
| N-10 | `/chart-data?timeframe=zz` | 422 | 200, 5-minute candles | FAIL (FT-34) |
| N-11 | `/batch/daily?date=2026-13-45` | 422 | 200 `{"items":[],"count":0}` | FAIL (FT-34) |
| N-12 | `/api/operations/events?limit=-1`; `:8000/news?limit=-1` | 422 | 200 with rows | FAIL (FT-34) |
| N-13 | Wrong dates on trade history (`from=2026-13-45`, `to` before `from`, 1900–2099) on :8000 and :8002 | 422 | 422 each, clear text | PASS |
| N-14 | Unknown symbols: `:8004/api/instruments/NOSUCH` (404), `/option-chain/NOSUCH` (400), `:8001/api/market/quotes?symbols=NOSUCH` (422), `/watch/contracts?underlying=NOSUCH` (200 empty) | clear refusal | as listed | PASS |
| N-15 | `:8000/broker/kite/dashboard/quotes?symbols=NOSUCH` | 404/422 | **503** "Quotes unavailable; check broker connection" | FAIL (FT-34) |
| N-16 | `:8000/tickers/NOSUCHSYM/analysis` | fast 404 | 404 after **4.1–8.6 s** | FAIL (FT-35) |
| N-17 | Path traversal `/api/orchestrator/../../etc/passwd`, `/dashboard/../config.py` | 404 | 404 | PASS |
| N-18 | `Host: evil.example` on :8001 and :3000 | refused | 200 (host guard is opt-in, `MIA_HOST_GUARD`) | FAIL (FT-36) |
| N-19 | Framing headers on :3000 and :8001 | `X-Frame-Options` or `frame-ancestors` | none | FAIL (FT-36) |
| N-20 | CORS for a foreign origin on GET | no `Access-Control-Allow-Origin` | none returned (Athena returns only `allow-credentials`, which browsers ignore without an allowed origin) | PASS |

### A6. Consistency of the same number across pages

| ID | Number | Sources compared | Result |
|---|---|---|---|
| X-01 | Open personal positions | Orchestrator Active trades 2 = `/monitor.counts.active` 2 = Tracker `status=open` 2 = Athena `/broker/kite/positions.open` 2 = Session control "Kite 2 open"; **Athena Personal trades header "20 open"** | FAIL (FT-03) |
| X-02 | Closed today | Orchestrator "18 closed today" = Tracker trades 18 = Session control "18 closed"; Dashboard "My trades" hover counts 33 round trips (FIFO pairs); Kite net rows 12 | FAIL (FT-02) |
| X-03 | Today's rupee result | Orchestrator "closed today gross", Dashboard "My trades" and Session control total are **three different figures, one with the opposite sign**; the Tracker's `gross_pnl` never equals its own `broker_realised` | FAIL (FT-02) |
| X-04 | Open P&L of one position | P&L column vs verdict text on the same row | FAIL (FT-01) |
| X-05 | Development counts | Page 116/150; deployed board 155 rows (121 DONE by first word); committed status block says "All (149)"; `board_summary.py` on the working tree says 155 of 160 rows | FAIL (FT-11, FT-44) |
| X-06 | NIFTY breadth | Dashboard header 31 / 18; Dashboard tile and Orchestrator API 27 / 21; Orchestrator Evidence tab "STUB" | FAIL (FT-12, FT-13) |
| X-07 | Market regime | Orchestrator `TRENDING_BULLISH`; Athena `TRENDING_LOW` (4 Oct); backtest gate `TREND_DOWN` | FAIL (FT-46) |
| X-08 | Paper ideas open | Segment button "6 paper" = section "6 open" = API `notified_only=true` 6 option ACTIVE | PASS |
| X-09 | Trading mode / forwarding | SHADOW and forwarding OFF on Orchestrator badge, `/status`, Session control, `/inbox.forwarding_enabled:false` | PASS |
| X-10 | Kite session | `/health` connected; Session control "Zerodha live"; Insight data `VALID`; but Portfolio says no account (FT-14) | FAIL |

---

## B. Acceptance

Status as recorded on the board, then my verdict against what is deployed and observable today.

### B1. Requirements R-061 … R-082

| Req | Board status | Verdict | Evidence | Missing before it can be accepted |
|---|---|---|---|---|
| R-061 bundle, launcher, self-healing, test committee, Liquide benchmark | IN PROGRESS | **Partly** | 9 units active, watchdog timer running, `/health` healthy, committee evidence in `evidence/testing/2026-10-04/` | After-close batches still on session 2026-10-01 with `market_events` FAILED and three jobs NEVER_RUN; no end-to-end test in the gate (section E); the Liquide scoreboard has 0 labelled ideas (session report) |
| R-062 Monday readiness: MIA authoritative, traceable signals, no-trade invariant | IN PROGRESS | **Partly** | SHADOW, forwarding off, release BLOCKED; no `place_order` / `modify_order` / `cancel_order` in non-test code; every write refused cross-site | Signals are not cleanly traceable while one idea id carries two lifecycles (FT-08) and 2 ideas keep both IDEA_EXPIRED and ACTIVATED |
| R-063 code in MarketMind only, AI out of MIA | IN PROGRESS | **Partly** | `/chat` redirects to AIAD; Settings "AI: Provided by AIAD" | `/finance` still calls an AI explanation from MIA (5.9 s); redirect is hard-coded to 127.0.0.1:3100 |
| R-064 analysis machine, controls with warning tooltips | IN PROGRESS | **Not testable here** | 5070 Ti only | — (BLOCKED) |
| R-065 Insight may be enhanced; Kite alternative with toggle | TODO | **Partly** | Data-source selector present, KITE selected | Kite-built Insight lacks `signals/decision` and `smart-money` (501) (FT-29); Orchestrator `/options` still "no provider configured" (FT-39) |
| R-066 `main` in sync with `develop` | ACTIVE | **Not verified** | no remote calls made | — |
| R-067 data-source choice on dashboards | BACKLOG | **Partly** | `/api/data-sources`: one provider per data type, history list, no silent fallback; "Data sources … Kite" strip on the Dashboard | Switching and rebuild not exercised (write); Orchestrator page has no source control |
| R-068 Kite as single source of truth for contract facts | IN PROGRESS | **Partly** | `/contract-facts` and `:8004/api/instruments/NIFTY` from Kite with `config_mismatch: {}`; contract validity "listed in today's Kite instrument list" | 2 ACTIVE ideas `UNVERIFIED` ("Kite instrument list unavailable"); stored replay ideas carry no display names |
| R-069 AIAD advisory only | ACTIVE | **Accepted (as far as testable)** | Session control "AI ready" is a check, not a gate; no MIA decision field depends on AIAD in the payloads read | AIAD-down behaviour not exercised (no restarts allowed) |
| R-070 AIAD retention 7 / 30 days | ACTIVE | **Partly** | Insight snapshots `keep_days: 7` | AIAD request-detail retention not inspected (out of scope) |
| R-071 every idea backtested before approval | TODO | **Not accepted** | `backtest_gate.mode: shadow`; every verdict today is HOLD (UNPROVEN_FAMILY / VIX_UNAVAILABLE, "no gate cache"); ideas still reached PENDING all day | Gate must enforce; a proven-strategy library and a gate cache must exist; VIX must be available |
| R-072 personal trades: stop, targets, plain HOLD / TIGHTEN / BOOK / EXIT | IN REVIEW | **Partly** | Verdict on Orchestrator rows and Athena cards; LIMIT_STOP_ADVISED / LIMIT_LOSS_EXIT alerts recorded | The verdict's loss differs from the P&L shown next to it (FT-01); closed positions show verdicts (FT-04); 31 LIMIT_STOP_ADVISED for 20 positions is noise; the daily loss limit ignores personal trades (risk-day 0 trades) |
| R-073 Markets tab 1m default + personal charts | IN REVIEW | **Accepted with notes** | frames 1m / 5m / 15m / 1h, 1D selectable; candles load for 1m; personal panels synced from `/personal/positions` | Seen after hours only; wheel capture also applies to these charts (FT-16) |
| R-074 monitoring focus (6 parts) | TODO | **Partly** — see B2 | | |
| R-075 single live machine; phone access behind a login | TODO | **Not accepted (not deployed here)** | `/login` and `/orchestrator-ui` → 404 at `e5ca6aa` | Deploy T-231; phone layout fails today (FT-30); `/chat` redirect breaks off-loopback (FT-31) |
| R-076 independent product review | TODO | **In progress** | this report | PMO go-ahead per finding |
| R-077 robust, self-healing core; all logs kept | TODO | **Partly** | Operations collector has per-service request metrics; 0 ERROR incidents today | Batch failures unresolved for 4 days; false incident (FT-10); health views disagree (FT-38); stuck DEGRADED sync text (FT-37) |
| R-078 every feature has a recorded reason | ACTIVE | **Not accepted** | Pages with no requirement behind them are still in the nav or reachable: Finance, Portfolio "positions" built from news, Research lab, Market breadth "STUB" card | PMO decision per page |
| R-079 decisions checked against practice | ACTIVE | n/a for this track | — | — |
| R-080 analysis of the 5 Oct trades | TODO | **Not accepted** | not started (T-235) | Three P&L bases must be reconciled first (FT-02), otherwise the analysis starts from disputed numbers |
| R-081 one system; readable charts that never zoom on scroll; latest on top; expired leave | TODO | **Not accepted** | wheel capture reproduced; lists oldest first; user must still use Orchestrator + Athena Personal trades + Session control | T-233, T-234, ordering, single view |
| R-082 session outcomes on the Orchestrator dashboard | IN PROGRESS | **Not accepted (not built)** | no outcomes panel or endpoint in the working tree (`26d1e91` changes the board only) | T-236; and FT-08 must be fixed first or outcomes are miscounted |

### B2. R-074 part by part

| Part | Verdict | Evidence |
|---|---|---|
| 1. Queue holds only actionable ideas, never personal events | **Partly** | Personal events are ALERT_ONLY (PASS). Queue still holds watchlist rows and every target / trail / stop notice of an idea as approvable items (FT-09) |
| 2. Approved idea waits as "approved, not entered", becomes Active when bought | **Not verified** | Built and unit-tested; no live approval allowed today (BLOCKED) |
| 3. Active trades = entered + open personal positions, with SL, exit watch, live updates | **Partly** | Present and stable; P&L column wrong against its own verdict (FT-01); oldest first |
| 4. Closed hidden from live views; open first | **Partly** | Orchestrator PASS; Session control PASS; **Athena Personal trades FAIL** (FT-03); Athena Dashboard batch 3 not started |
| 5. Expired / non-existent contracts never shown as active | **Partly** | `contract_state` on rows and ideas; "IDFCFIRSTB OCT 82 CE" is now a paper card, labelled, in a collapsed section. Still: 2 ideas with unvoided IDEA_EXPIRED + ACTIVATED; intraday paper ideas from 30 Sep and 1 Oct still ACTIVE |
| 6. Stable layout | **Partly** | Orchestrator Triggered PASS (0.0007 / 45 s). Athena pages shift on load: Batches 0.65, Dashboard 0.61–0.81 (phone), Personal trades 0.16–0.28 |

### B3. The user's complaints of 5 Oct

| # | Complaint | Verdict | Evidence / what is missing |
|---|---|---|---|
| N1 | Too many options in F&O approval; personal ST/TR events included | **Partly** | Personal events gone from the queue. One idea still produces several approval rows (watch, idea, activation, each target, stop) |
| N2 | Approved request gets lost; no way to select the active trade | **Not verified** | Waiting list and "I took this" exist in code; not exercised live |
| N3 | Personal trades should not show closed trades; open priority | **Not accepted** | Athena Personal trades unchanged: 18 closed cards above the 2 open ones (FT-03) |
| N4 | Active + entered trade for SL and exit watch, dynamic | **Partly** | Active trades table works; P&L defect; phone view shows names only |
| N5 | Expired idea shown as active trade | **Partly** | See B2 part 5 |
| E1 | Charts on approval items too small and zoom on page scroll | **Not accepted** | Reproduced (C2) |
| E2 | One application, no switching | **Not accepted** | Closed trades and history only in Athena; checklist only in Athena; ideas only in Orchestrator |
| E3 | Latest / active on top; expired leave | **Not accepted** | Active trades, queue and paper ideas are all oldest first (C3) |
| E4 | Index plan "CE not named (rerun replay)", TEST, Approve / Reject | **Not accepted** | Reproduced (C1) |
| E5 | Things jumping between boards | **Partly** | Fixed on the Orchestrator Triggered tab; not on Athena pages (C4) |
| E6 | Analyse today's trades | **Not accepted** | T-235 not started |

---

## C. The specific complaints, traced

### C1. Index plan card: "CE not named (rerun replay)", TEST, Approve / Reject

Reproduction: open `http://127.0.0.1:8001/`, press **Replay** in the Trade monitor header, open the row
"09:30 NIFTY index plan". Text shown: "ABOVE ₹22,753.25 · BULLISH — CE not named (rerun replay)", "BELOW ₹22,659.8 ·
BEARISH — PE not named (rerun replay)", "A watch, not an entry…", with a TEST chip and Approve / Reject.

`GET /api/orchestrator/inbox?mode=replay&limit=500` → two rows `INDEX_PLAN:NIFTY:2026-09-30` and `…:2026-10-01`,
`source: REPLAY`, `status: PENDING_APPROVAL`, `received_at: 2026-10-02T15:43Z`, payload keys `atr, bearish_below,
bullish_above, downside, previous_close, session, symbol, upside` — **no `contracts` key**. The live row
`INDEX_PLAN:NIFTY:2026-10-05` has `contracts.CE/PE` ("NIFTY 13th w OCT 22600 CE/PE") and is `LAPSED`.

Why the contract is not named — four causes stacked:

1. **Stale rows.** The replay rows were written on 2 Oct. Naming the contracts arrived with T-179 (`3eed9d1`,
   5 Oct 02:20). `index_levels()` adds `contracts` only when it is given the option catalogue and the session
   (`orchestrator/ideas/staged.py:103-108`); rows written earlier never get it.
2. **"Rerun replay" cannot be done from the page.** The ▶ button posts `/api/orchestrator/replay/ideas`, which
   runs `replay_lab.replay_ideas.run`. That function clears and rewrites only BREAKOUT / PULLBACK / INTRADAY_*
   (`replay_ideas.py:235`). The INDEX_PLAN rows are written only by `replay_lab.staged_replay.replay_universe`
   (`staged_replay.py:245-254`), which has a command-line entry point and no button, API route or batch job
   (`config/batches.yaml` `replay_universe` runs `fetch_universe`, a different module). The hint sends the user to
   an action that does not fix it. ▶ is also hidden during market hours (`runBtn.hidden = … !testMode.active`).
3. **Why the user saw TEST at all.** The Live / Replay choice is saved in `localStorage` (`ideas-view.js:11`,
   `:1484`) and `replay_lab/settings.yaml` has `test_mode.enabled: true` (its own header says "set `enabled:
   false` before live-market operation"). `refresh()` leaves replay mode only when test mode is *disabled*
   (`:1511`), not when the market is live. So after one click on Replay the page keeps opening in TEST, with
   Active trades, the waiting list and alerts hidden (`applyMode`, `:1474`), and shows the 2 Oct rows.
4. **The same wording can appear live.** If the catalogue is loaded but no strike qualifies, `plan["contracts"]`
   is `{}` and the live card prints "CE not named (rerun replay)" (`ideas-view.js:794`) — wrong advice for a live
   card. If the catalogue is missing, the key is absent with the same result.

Why Approve / Reject on "a watch, not an entry": the plan is filed `PENDING_APPROVAL` in every mode except
backtest-gate *enforce* (`service.py:303-307`; `INFO_ONLY` only at `:314-318`). The button is drawn for any pending
row (`ideas-view.js:880`). Approving it only records a decision (it is not in `link.categories`). Replay rows also
never lapse — the lapse sweep is "live store only; replay rows are history" (`monitor.py:228`) — hence 172 pending
TEST rows.

Expected: the card names both contracts or states the actual reason (catalogue not loaded / no eligible strike /
row older than the feature); it is information-only without approve buttons in every mode; TEST never opens by
default on a trading day; TEST rows older than the replayed sessions are not offered for approval.

### C2. Chart size and scroll-zoom on approval items

Measured in the TEST queue at 1366 × 768 (the same `chartBox()` draws live rows):

- Chart area **1276 × 260 px** (`dashboard.css:381` `.idea-chart-area { height:260px }`; `createChart(area,
  {height: 260, autoSize: true, …})`, `ideas-view.js:318`). The opened row is 663 px tall and the chart is its
  last element, starting 580 px below the top of the page: at 768 px the chart is below the fold, so the user must
  scroll to it.
- Mouse over the chart, five wheel steps of 240: **page scroll 0 px; the chart image changed (zoom)**. Same wheel
  with the pointer outside the chart: page scrolled 720 px.
- Price-line labels overlap: "TARGET 1" is hidden under "TARGET 2 / 3" and the 8.00 axis label under "ENTRY".

Cause: none of the four chart factories sets the wheel options, so Lightweight Charts' defaults apply
(`handleScroll.mouseWheel: true`, `handleScale.mouseWheel: true`; the library calls `preventDefault()` on wheel
events over the canvas): `ideas-view.js:318`, `option-alerts.js:15`, `related-charts.js:68`, `replay-view.js:21`.
The Replay tab even documents it: `aria-label="NIFTY candlestick chart — scroll to zoom, drag to pan"`
(`index.html:247`). No automated test covers wheel behaviour.

Expected (T-233): `handleScroll: {mouseWheel: false, pressedMouseMove: true}`, `handleScale: {mouseWheel: false,
pinch: true}` by default, wheel-zoom only after a click or with Ctrl held; a taller chart placed directly under
the row summary.

### C3. Latest / active on top; expired leave the list

| List | Order today | Leaves when done? |
|---|---|---|
| Active trades | Carried first, then entry time ascending (oldest first) — server order, `monitor.py`; UI keeps it (`ideas-view.js:1218`) | Yes, closed rows go at once (`closed_linger_seconds: 0`) |
| Approval queue | "oldest first" (`ideas-view.js:971`; `inbox?view=queue`) ; no date on rows | Live: lapses at the close. TEST: never |
| Approved — waiting | Not observed (empty) | — |
| Alerts | Newest first | Capped at 30 |
| MIA ideas (paper) | "fixed order by trigger time", ascending (`byEntry`, `ideas-view.js:591`) | Closed / expired move to History; intraday ideas stay ACTIVE after the close and across days (FT-23) |
| Athena Personal trades | Tracker order, oldest first, closed and open mixed | **No** — closed cards stay in "Open positions" (FT-03) |
| Athena Session control "Today's trades" | Open first, then closed | Closed shown below (acceptable here) |

Stable order was chosen on purpose in T-229 so rows do not move. That conflicts with "latest on top" only if new
rows are inserted at the top while the user reads; inserting at the top with a short highlight and never
re-sorting existing rows meets both. This needs a decision from the UI/UX track.

### C4. Things jumping

- Orchestrator Triggered tab, live: PASS. Rows are patched by key, charts are not destroyed, layout shift 0.0007
  over 45 s with polling running. Not verified in a live session with events arriving (BLOCKED until tomorrow).
- Athena pages still shift while loading: Batch jobs 0.65 (desktop), Dashboard 0.10 desktop and 0.61–0.81 on the
  phone, Personal trades 0.16 / 0.28, Session control 0.32 on the phone. Personal trades re-renders 20 cards every
  15 s; a closing position does not leave, it changes label in place.
- Data-level "jumping": an idea that hit Target 1 or its stop is re-armed on the same idea id by a later pass and
  goes back to ACTIVE (FT-08). Examples from `GET /api/orchestrator/ideas?mode=live&limit=500`, 5 Oct:
  - UNITDSPR OCT 1380 CE: IDEA 14:15, ACTIVATED 14:15, STOP_TRAILED 14:16, TARGET_1_HIT 14:18, WATCHLIST 14:24,
    IDEA 14:37, ACTIVATED 14:38 → status ACTIVE.
  - OIL OCT 450 CE: ACTIVATED 09:50, STOP_HIT 11:57, WATCHLIST 13:13, IDEA 13:13, ACTIVATED 13:19, STOP_HIT 13:54
    → two losing trades stored as one idea.
  - BSE OCT 3150 CE, PIIND OCT 2200 PE, UPL OCT 505 PE: IDEA + ACTIVATED in the same minute, then WATCHLIST,
    IDEA, ACTIVATED again later.
  Nine option ideas opened today have such a sequence. On the card this reads "ACTIVE · ACTIVATED … Recorded TARGET
  1 HIT". Any outcome count (R-082, scoreboard, backtest certification) built on idea ids is wrong for these.

---

## D. Defect list

Severity: P0 blocks trading-day use · P1 wrong or misleading information · P2 usability / robustness · P3 cosmetic.
"Steps" assume the stack as deployed (`e5ca6aa`), after the close.

### P1

| ID | Defect | Steps | Expected | Actual | Suspected place |
|---|---|---|---|---|---|
| FT-01 | Active trades P&L disagrees with its own row | `GET :8001/api/orchestrator/monitor`; for each `active[]` compare `pnl` with `(ltp − avg_price) × quantity` and with `verdict.headline` | One open-P&L figure per position, basis stated | `pnl` differs from the computed value on both rows (one about half, one about six times); `pnl_pct` and the verdict use the computed value; the header total sums `pnl` | Tracker passes Kite's net `pnl` (includes realised result of earlier round trips in the same contract) next to its own average: `trade_tracker` personal positions → `orchestrator/ideas/monitor.py` active row; display `ideas-view.js:1049`, `:1232` |
| FT-02 | Three different "today" results and three trade counts | Compare Orchestrator Active-trades header ("18 closed today (gross …)"), Athena Dashboard "My trades", Athena Session control "Kite 2 open · 18 closed · …"; `GET :8002/api/tracker/personal/trades` (`gross_pnl` vs `broker_realised`), `GET :8000/broker/kite/trade-journal` | One figure, or each figure labelled with its basis next to it | Three rupee totals, one opposite in sign; counts 18 (Tracker), 33 (FIFO pairs), 12 (Kite net rows); `broker_realised` ≠ `gross_pnl` on 18 of 18 rows | `trade_tracker` closed-trade P&L (`KITE_DAY_AVERAGE_EXIT`); `athena … trade_journal` (`same-day-fifo-v1`); `components/dashboard/HeaderStats.jsx:51-55`; `SessionControl.jsx` |
| FT-03 | Athena Personal trades lists closed positions as open | Open `:3000/personal-trades` | "2 open"; open positions only; closed in the table below | "20 open"; 20 cards under "Open positions", 18 with a CLOSED chip, oldest first, the 2 open ones last | `lib/personal-trades.js:244` (no `?status=open`); `components/personal/PersonalTrades.jsx:61-63, 91` |
| FT-04 | Closed position cards show a live verdict | Same page, first cards | No verdict on a closed position | "BOOK — Book part at T1; keep the rest…" and "TIGHTEN — Hold with a tighter stop…" on CLOSED cards; the API sends `verdict: null` for all 18 closed rows | client-side fallback in `components/personal/OpenPositionCard.jsx` / `lib/position-advice` |
| FT-05 | Orchestrator reopens in TEST mode on a trading day | Click Replay once, close the tab, reopen (any day, any time) | Live view by default; TEST only on request, never while the market is open | Page opens in TEST: Active trades, waiting list and alerts hidden; stale TEST queue with Approve / Reject | `ideas-view.js:11`, `:1474-1487`, `:1511`; `replay_lab/settings.yaml` `test_mode.enabled: true` |
| FT-06 | Index plan: "not named (rerun replay)", approvable | Section C1 | Section C1 | Section C1 | `ideas-view.js:794`, `:880`; `replay_lab/staged_replay.py:245-254`; `replay_lab/replay_ideas.py:235`; `orchestrator/ideas/service.py:303-307` |
| FT-08 | One idea id carries two lifecycles | Section C4 | A re-entry after a target or stop is a new idea (or an explicit RE-ENTRY leg) and the first outcome stays final | Status reset to ACTIVE; events of both lifecycles merged; 9 option ideas today | `orchestrator/ideas/staged.py` (`simulate_staged` idea id for the watch path and the direct-breakout path) and `orchestrator/ideas/store.py` `save_ideas` (append events, overwrite status) |
| FT-10 | False incident "F&O ban list was not loaded … ban status is unknown" | `GET :8001/api/orchestrator/ban-list` then `GET …/batch-health`; open `:3000/batches` or Orchestrator → Operations | No incident when today's list is stored | Ban list has 3 entries `as_of_date 2026-10-05, source NSE`; batch-health raises `FO_BAN_LIST_NOT_LOADED` for 2026-10-05 and tells the user to POST by hand | `orchestrator/batch_health.py` (ban-list check) vs `orchestrator/ban_list.py` |
| FT-11 | Development board drops five tickets | `GET :8000/development/board` → `task_count: 150`; count `^\| T-` rows in the deployed `docs/BOARD.md` → 155 | Every ticket row counted, or the page says how many rows it could not read | T-206, T-154, T-155, T-204, T-071 are skipped because their row has a different number of `\|` cells than the header (9, 5, 5, 7, 7 vs 6). `scripts/board_summary.py` reuses the parser, so both show the same wrong total | `mia/athena/app/ai/src/services/development_workspace.py:56` (`len(cells) != len(headers)` → `continue`) |
| FT-12 | Two NIFTY-50 breadth figures on one screen | Open `:3000/dashboard` | One breadth, or two clearly named universes | Header "BREADTH 31▲ 18▼", tile "27▲ 21▼ A/D 1.29" | `components/dashboard/HeaderStats.jsx:39` (heatmap quotes) vs `IndexStrip.jsx:83-89` (Orchestrator `/breadth`) |
| FT-13 | After-close data marked LIVE; breadth card is a stub | `GET :8001/api/orchestrator/breadth`, `/market/regime`, `/signals` at 17:44 IST; Orchestrator → Evidence | Stale / closed status after the close; real breadth or "unavailable" | `"status":"LIVE"` on all three; `top_contributors` alphabetical with `net_change: 0`; `total: 48`; Evidence card prints "STUB / STUB / Live breadth feed not yet wired" | `orchestrator/breadth.py`, `orchestrator/api.py` (status fields); `dashboard/index.html:138-150` |
| FT-14 | Portfolio says no broker account while Kite is connected | `GET :8000/broker/kite/status` (`connected:true`), `GET :8000/broker/active` ("No account connected"), `GET :8000/zerodha/holdings` (503), `GET :8000/broker/kite/ws-status` | Holdings from the connected session, or one consistent reason | 503 "No broker account configured. Add one in Settings → Broker Connections"; ws-status `No module named 'src.services.market_data.kite_ws_client'` | Athena holdings controller still reads the old broker-accounts table; missing `kite_ws_client` module |
| FT-46 | Three different market regimes at once | `GET :8001/api/orchestrator/market/regime`; `GET :8000/wealth/regime/current`; any idea event `detail.backtest_gate.regime` | One regime vocabulary, each value dated | `TRENDING_BULLISH` (live); `TRENDING_LOW` captured 4 Oct; `TREND_DOWN` as of 1 Oct close | `orchestrator/regime.py`; Athena `wealth` regime; `orchestrator/ideas/backtest_gate.py` |

### P2

| ID | Defect | Steps / evidence | Expected | Suspected place |
|---|---|---|---|---|
| FT-07 | TEST inbox never lapses | `inbox?mode=replay` → 172 PENDING from 30 Sep / 1 Oct | TEST rows are history, not approvals | `monitor.py:228` (sweep is live only) |
| FT-09 | Lifecycle notices are approval items | TEST queue rows "STOP HIT … Approve / Reject" | Queue = entry decisions only; notices go to a feed | `config/ideas.yaml:141-145` |
| FT-16 | Wheel over a chart zooms it and blocks page scroll | Section C2 | Page scrolls; zoom on click / Ctrl | four `createChart` calls (C2) |
| FT-17 | Approval chart small, below the fold, labels overlap | Section C2 | Readable chart directly under the summary | `dashboard.css:381`; `ideas-view.js:744-818` (chart appended last) |
| FT-18 | Queue oldest first; no date on rows | TEST queue order 11:35, 11:40, 11:45, 09:30 | Newest first or dated rows | `ideas-view.js:845`, `:971` |
| FT-19 | Active trades oldest first | `/monitor` `opened_at` ascending | Per R-081: latest on top | `monitor.py` active ordering |
| FT-20 | Alerts show raw, truncated trading symbols | Alerts feed at 1366 px and 390 px | Zerodha-style name; strike always visible | `ideas-view.js:1363`; `monitor.py` alert rows (no `name`) |
| FT-21 | Verdict text and last-alert time cut off at 1366 px | Active trades row | Full text or two-line cell | `dashboard.css` `.mon-table` column widths |
| FT-22 | "Untracked (0)" while 75 untracked active ideas exist | Triggered tab; `ideas?notified_only=false` | Real count, or no count until loaded | `ideas-view.js:598` (counts only what was fetched with `notified_only=true`) |
| FT-23 | Intraday paper ideas stay ACTIVE after the close and across days | `ideas?mode=live`: 28 option ideas ACTIVE at 17:45; INTRADAY_BREAKOUT of 30 Sep and INTRADAY_BREAKDOWN of 1 Oct still ACTIVE | Intraday ideas close at the session end | `orchestrator/ideas/lifecycle.py` / `simulate.py` end-of-session exit |
| FT-24 | "Session recorder FAIL / Recorder stale" after the recorder's scheduled stop | `:3000/session` after 15:35 | Outside 08:50–15:35 show "stopped as scheduled" | Athena `session_controller` recorder check |
| FT-25 | Top bar change, high, low, VWAP always "—"; VWAP unavailable for the index | Orchestrator top bar; `/signals` `vwap: null`, index candles `volume: 0` | Values from the index quote; VWAP from futures or dropped | `dashboard.js` top-bar render; `orchestrator/indicators.py` |
| FT-26 | Hidden polling and writes from an idle page | Section A1 O-20 | Alarm poll only in PAPER / ALERT; replay loaded on demand; one refresher | `trade-alarm.js:51-55`; `replay-view.js:39`; `dashboard.js:420` |
| FT-27 | Very large list payloads | inbox 1.2 MB, ideas 2.2 MB per call (each event repeats the full backtest-gate verdict) | Summary rows; details on demand | `orchestrator/ideas/router.py` list serialisation |
| FT-28 | Layout shift while Athena pages load | Section C4 figures | CLS < 0.1 | `BatchWorkspace.jsx` (alerts inserted above cards); dashboard skeleton heights |
| FT-29 | Market insights: four 501 responses | `:3000/insight` → `/api/signals/decision/*`, `/api/signals/smart-money/*` | Implemented or the panels hidden with a reason | `insight_data` (Kite-built) lacks these routes' data |
| FT-30 | Phone: Active trades shows names only; provider pills unnamed | 390 px | Card layout with verdict, SL, P&L | `dashboard.css` (`.mon-table-wrap` 894 px table) |
| FT-36 | No framing protection; Host header not checked by default | N-18, N-19 | `frame-ancestors 'self'` (the Athena embed is same-site); host allow-list on by default | `market_observability/web_guard.py`; `next.config.js` headers; `MIA_HOST_GUARD` opt-in |
| FT-38 | Operations says Insight DEGRADED while `/health` says healthy | `GET /api/operations/summary` → INSIGHT `http_status 404` | Probe a real health path | `orchestrator/operations.py` probe URL |
| FT-39 | Orchestrator has no option-chain provider; Insight still labelled FYERS | `GET /api/orchestrator/options`; `/status` providers | Chain from :8004; provider named for what it is | `orchestrator/insight_options.py`, `providers.py` |
| FT-43 | Athena Dashboard shows "TEST MODE" all day; header overflows at 1366 px | `:3000/dashboard` | Pill only while a replay view is open; no clipped label | `SignalHeatmapDashboard.jsx:100` |
| FT-45 | The only Orchestrator-dashboard behaviour test never runs in the gate | `release-gate.sh` runs pytest in `mia/tests`, which holds only `test_orchestrator_chart_ui.js` → "[SKIP] no tests collected" | Run it with `node --test` | `scripts/release-gate.sh:44-46` |
| FT-47 | Replay ideas keep raw trading symbols; replay queue uses a different name style | `ideas?mode=replay` contract `HDFCBANK26OCT730CE` (no `display_name`); queue "LTF 27 OCT 270 PE" vs live "MCX OCT 3150 PE" | One Kite-style name everywhere | `market_contracts/kite_names.py` not applied to stored replay rows; `ideas-view.js:25-32` |
| FT-48 | Two ideas still hold both IDEA_EXPIRED and ACTIVATED (not voided) | `ideas?mode=live&limit=500` | Voided as for the other 35 (T-229 RC5) | `orchestrator/ideas/store.py` void migration |
| FT-49 | `/portfolio` API returns news headlines as "positions" with "bias: Bullish" | `GET :8000/portfolio` | Remove or rename | Athena portfolio controller |
| FT-50 | Ban-list incident text asks the user to POST JSON by hand | `:3000/batches` | A "Load now" control with a warning tooltip (R-064 rule) | `orchestrator/batch_health.py` message; `BatchWorkspace.jsx` |

### P3

| ID | Defect | Evidence | Suspected place |
|---|---|---|---|
| FT-31 | `/chat` redirect hard-coded to `http://127.0.0.1:3100`; AIAD knowledge page overflows 292 px on the phone | `curl -sD- :3000/chat` → `Location: http://127.0.0.1:3100/?tab=knowledge` | `app/chat/page.jsx` |
| FT-32 | Times not in one IST format | Batches "5/10/2026, 5:50:35 pm" (no zone); Settings "05:50 pm IST" (12-hour); Research lab `2026-10-04T17:50:27Z`; AIAD page raw `…+00:00`; chart crosshair "30/9/2026, 12:45:00" | `BatchWorkspace.jsx`, Settings header, backtesting runs list, `ideas-view.js:321` |
| FT-33 | Settings shows the database size in raw bytes | "Database Size (bytes) 236318720" | Athena settings DTO |
| FT-34 | Parameter validation gaps and wrong status codes | N-09 … N-12, N-15 | `orchestrator/api.py` (`chart-data`, `batch/daily`, `watch/*`), `operations.py`, Athena news and dashboard quotes |
| FT-35 | Unknown ticker analysis takes 4–8.6 s | N-16 | Athena ticker analysis (external lookups before the 404) |
| FT-37 | Tracker sync status text stuck on the start-up error | T-01 | `trade_tracker` personal sync status |
| FT-40 | Personal event log shows raw enum names and "PERSONAL_OPENED 06:20" for a carried position | `:3000/personal-trades` first card | `OpenPositionCard.jsx:85` |
| FT-41 | Small text and layout slips on Orchestrator cards | "BUY PE · bearishLTF 27 OCT 270 PE" (missing space); SCORE "—" on every option card; "Supertrend 22491.35 1"; index picker with ~100 entries (G-Sec, HANGSENG BEES-NAV) | `ideas-view.js:744-760`, `:419-438`; `dashboard.js`; `watch_market.py` |
| FT-42 | Backtest line shows "n 1 · T1 100%" as if it were evidence | TEST queue row LTF | `ideas-view.js:696` |
| FT-44 | `docs/BOARD.md` status block is stale at HEAD; the generator rewrites the file unless `--check` is passed; no pre-push hook is installed | `python scripts/board_summary.py --check` → exit 1; block says "All (149)" | `scripts/board_summary.py`; `.git/hooks` has no hook |
| FT-51 | Slow page data: `/session/today` 5.2 s, `/finance/forecast` 5.9 s, `/system/links` 2.6 s | curl timings | Athena controllers (serial probes; AI call inside a GET) |
| FT-52 | `enter` link validates the body before the mode | `POST …/links/NOSUCH/enter?mode=replay` with `{}` → 422, with `position_id` → 409 | `orchestrator/ideas/router.py` link routes |
| FT-53 | Equity ideas created at the 15:30 bar | `ideas?mode=replay`: `entry_at 2026-10-01 15:30:00` (four ideas) | `orchestrator/ideas/equity.py` last-bar handling |

### Blocked areas (not defects)

| Area | Why blocked | What is needed |
|---|---|---|
| Phone access: `/login`, session cookie, `/orchestrator-ui`, LAN gateway (T-231) | Not deployed at `e5ca6aa`; LAN path cannot be tested on loopback | Deploy on the live machine; test from a phone; re-run N-01…N-05 through the gateway |
| Live approve → waiting → auto-link → Active (R-074 2) | No live approvals allowed | A throwaway instance with a seeded live store, or a supervised check in a session |
| Behaviour during a session: arriving alerts, lapse timing, stale → fresh transitions, jumping under load | Market closed | Tomorrow's session with the same scripts in watch mode |

---

## E. Test-coverage gaps

Inventory: about 842 Python tests (Orchestrator 64 files, Tracker 5, Athena 60), 163 client unit tests (vitest,
`lib/` logic only), 18 Playwright tests in 5 spec files, 1 Node test file for Orchestrator chart code, 40 AIAD
test files.

**Is there an end-to-end test?** Not in any automated run. The Playwright specs
(`mia/athena/app/client/tests/e2e/`) exist, but:

- `scripts/release-gate.sh` does not run Playwright. It runs pytest suites, vitest, an AIAD type check and
  `node --check` (syntax only) on the Orchestrator dashboard files.
- `marketmind verify` after an update checks health and readiness, not page behaviour.
- The specs run against whatever is live, so their result depends on the day's data; several use fixtures only.
- `mia/tests/test_orchestrator_chart_ui.js` is never executed by the gate (FT-45).
- No test drives the chain Orchestrator → Tracker → Orchestrator inbox → page with real processes.

**User-visible behaviours with no automated test:**

| Behaviour | Why it matters | Closest existing test |
|---|---|---|
| Wheel over any chart must not capture page scroll | T-233 | none |
| Index-plan card text when `contracts` is missing or empty; no approve buttons on a watch | T-234 | `test_backtest_gate_enforce.py` covers INFO_ONLY in enforce mode only; nothing for the card or for shadow mode |
| The ▶ replay button regenerates what the hint promises (INDEX_PLAN rows) | T-234 | none (`staged_replay` has no API or test through the route) |
| Page opens in Live on a trading day; TEST mode not sticky | FT-05 | none |
| Orchestrator Triggered page rendering: Active trades cells, P&L vs verdict, truncation, order | R-074 | `test_t229_dashboard.py` = 5 static string checks of the source files |
| Active-trade P&L equals (LTP − average) × quantity, or names its basis | FT-01 | `test_position_verdict.py` tests the verdict only |
| One number across pages (open count, closed count, day result) | FT-02, FT-03 | none; no cross-service contract test |
| Athena Personal trades shows open positions only, open first; no verdict on closed | R-074 4 | `tests/personal-trades.test.js` covers formatters, not the page |
| An idea that hit target or stop is not re-armed on the same id | FT-08 | `test_t229_staged_expiry.py` covers premature expiry only |
| Intraday paper ideas close at session end | FT-23 | none found |
| Development board counts equal the ticket rows (rows with extra `\|`) | FT-11 | `test_development_workspace.py` uses well-formed rows |
| Ban-list incident only when the list is really missing | FT-10 | `test_batch_health.py`, `test_ban_list.py` separately, not together |
| After-close status fields are not "LIVE" | FT-13 | none |
| Alerts and queues use Zerodha-style names | user rule of 5 Oct | `test_kite_names.py` tests the function, not where it is applied |
| Phone layout of the Orchestrator page | R-075 | none (the mobile project in Playwright covers Athena pages) |
| Layout stability (no shift) on any page | R-074 6 | none |
| Stale / closed labelling of every quote on every page | committee area 2 | partial fixture specs for the Dashboard |
| TEST inbox never offers old rows for approval | FT-07 | none |
| Portfolio with a connected Kite session | FT-14 | `test_zerodha_endpoints.py` with mocks |
| Framing and Host-header protection | FT-36 | `test_web_guard.py` covers Origin / Sec-Fetch-Site only |
| Session control recorder check outside recorder hours | FT-24 | `test_session_controller.py` (in-hours cases) |

**What the release gate does not cover:** any browser run; the Orchestrator dashboard's behaviour (syntax only);
the Node chart test; cross-service consistency; the deployed configuration (for example `test_mode.enabled: true`
shipping to a live machine); data migrations against a copy of a real database; phone access PowerShell scripts
(`scripts/tests/Test-PhoneAccess.ps1` is separate); performance budgets; and the after-close batch chain, which
has been failing since 1 Oct without failing any gate.

**Recommended minimum before the single PR is merged (for PMO decision, not started):**

1. A seeded, offline end-to-end run in the gate: start Orchestrator + Tracker on temp databases with fixture
   quotes (no Kite), open the Orchestrator page in headless Chromium, assert Active trades, queue, alerts, index
   plan card, wheel behaviour, phone width.
2. Run `node --test mia/tests` in the gate.
3. A cross-page consistency check (the X-01 … X-10 table above) as a script against the running stack, added to
   `marketmind verify`.
4. A configuration check in `marketmind verify`: test mode off (or not sticky) on the live machine.

---

## Appendix — commands used (representative)

```bash
# Service state and versions
curl -s http://127.0.0.1:8001/health
curl -s http://127.0.0.1:8001/api/orchestrator/test-mode
# T-229 read model, inbox and ideas (live and TEST)
curl -s "http://127.0.0.1:8001/api/orchestrator/monitor"
curl -s "http://127.0.0.1:8001/api/orchestrator/inbox?mode=live&limit=500"
curl -s "http://127.0.0.1:8001/api/orchestrator/inbox?mode=replay&limit=500"
curl -s "http://127.0.0.1:8001/api/orchestrator/ideas?mode=live&limit=500"
# Personal trades, three bases
curl -s "http://127.0.0.1:8002/api/tracker/personal/positions"
curl -s "http://127.0.0.1:8002/api/tracker/personal/trades?from=2026-10-05&to=2026-10-05"
curl -s "http://127.0.0.1:8000/broker/kite/trade-journal"
# Ban list contradiction
curl -s http://127.0.0.1:8001/api/orchestrator/ban-list
curl -s http://127.0.0.1:8001/api/orchestrator/batch-health
# Cross-site refusal (replay mode, non-existent id)
curl -s -X POST -H "Origin: http://evil.example" -H "Content-Type: application/json" -d '{}' \
  "http://127.0.0.1:8001/api/orchestrator/inbox/NOSUCH-EVENT/approve?mode=replay"      # 403
curl -s -X POST -H "Content-Type: application/json" -d '{"position_id":"NOSUCH"}' \
  "http://127.0.0.1:8001/api/orchestrator/links/NOSUCH/enter?mode=replay"              # 409
# Board counts (read-only form)
python scripts/board_summary.py --check
```

Browser runs: Playwright Chromium from `/opt/marketmind/mia/athena/app/client/node_modules`, viewports 1366 × 768
and 390 × 844, timezone Asia/Kolkata, `context.route('**/*')` answering every non-GET locally. Wheel test:
pointer at the centre of `.idea-chart-area`, five `mouse.wheel(0, 240)` steps, `window.scrollY` and an element
screenshot before and after.
