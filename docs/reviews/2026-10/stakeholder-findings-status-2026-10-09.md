# Stakeholder findings status, 9 Oct 2026

Request (user, 9 Oct): check every stakeholder review and audit finding against the code, config, board, board archive and git log as of `42b4489`..`1377e44` (develop, 9 Oct ~03:00 IST), classify it, and put every open item on the board. Read-only check by nine review agents; nothing in the code was changed. Uncommitted work in the tree (T-370 dead-code move and others) is counted as NOT done.

Statuses: **ADDRESSED** (fixed, commit or file cited), **PARTLY** (what is missing is named), **NOT ADDRESSED**, **SUPERSEDED/DECIDED** (a user decision with date overrides the finding). A finding under an open ticket keeps its status and names the ticket. New tickets: **T-431..T-506** and decisions **D-30..D-34** on `docs/BOARD.md` (section "Stakeholder findings follow-up").

## Summary

| Status | Findings |
|---|---|
| ADDRESSED | 363 |
| PARTLY | 167 |
| NOT ADDRESSED | 181 |
| SUPERSEDED/DECIDED | 73 |
| **Total** | **784** |

About a third of the PARTLY / NOT ADDRESSED items were already under open tickets (T-292, T-294, T-297, T-347, T-366..T-373, T-376, T-414, D-xx); the rest are now T-431..T-506.

New tickets: 5 IN PROGRESS for Claude (fixed in this build by another agent: T-431..T-435), 50 TODO for Codex (T-436..T-485), 1 for the user (T-486), 20 TODO for Claude after 15 Oct (T-487..T-506), 5 user decisions (D-30..D-34).

Board decision rows corrected with DECISION-LEDGER / commit evidence: D-07 (T-411 browser user agent + previous-day fallback d955241, user 9 Oct), D-16, D-23, D-29 (DECISION-LEDGER note 8 Oct ~22:05). D-24 stays PENDING (values built in T-273/T-322, no user confirmation recorded). Other rows that agents found decided (D-01, D-02, D-06, D-09, D-10, D-12, D-20, D-21, D-25..D-28) are listed for the lead in T-505, not flipped here.

## Most important open concerns

1. **No proven edge yet** (PR §1.1, audit FV§1c, 05 C6/C8): every family is negative after costs; reward:risk to T1 about 0.7; certification standard (T-297) not built; strategy families still labelled PROVEN in `strategies.yaml`. Open: T-297, T-294, T-347, T-211 (user decides R:R on 15 Oct).
2. **Data-integrity and fail-open defects found by the audit** (volume glitch spike, Kite 429 read as "no bars", 15m EMA200 re-seed, Athena alert gate passing BUY on missing inputs, wrong-side invalidation accepted, gap-through-stop booked at the stop): being fixed now, T-431..T-433.
3. **Security** (01 S3, ML R-001/R-002, 14-safety): unauthenticated loopback writes, host guard off by default, weak loopback prefix checks (T-434 in progress), least-privilege AIAD client, :3017 preview can write to the live system. Open: T-367, T-490.
4. **Bulk acceptance closed tickets with unbuilt parts** (T-261 NIFTY state after restart, T-289 numbered migrations, T-290 HTTPS; T-277/T-269/T-276 claim FT-49/FT-52/E-3 that the code lacks) and untracked commits without user acceptance (2048dfd, 021933b, fbead9b). T-487, T-488, T-436, T-437, T-440, T-505.
5. **Evidence and reliability** (PMO L3/L6/L7, 01 F10/F11): 14 unhandled Orchestrator errors on 8 Oct, the 8 Oct evening study used a pre-session export, no labelled-session counter, `signal_engine.outcomes` never scheduled, event calendar empty so the R-100 event flag never fires. T-491, T-476, T-441, T-483, T-495.

Also notable: the five redesigned pages T-399/T-401/T-402/T-403/T-404 are canvases only; all Athena v2 pages are still opt-in (D-30); 11 advice phrases still pass the AIAD guard (T-475, T-499); the off-machine bundle mirror sits on the same disk as the WSL image (D-09).

## Findings by source

"new C1 / N5 / K4" style references in the Ticket column are the review agents' proposal ids; the mapping line above each table gives the board ticket.

### PRODUCT-REVIEW-2026-10.md + 01-architecture.md

Counts: ADDRESSED 31 / PARTLY 23 / NOT ADDRESSED 20 / SUPERSEDED-DECIDED 3 (77 findings; some rows group several).

Proposal to ticket mapping: Codex 1 batch state -> T-441; 2 read paths -> T-442; 3 telegram formatter -> T-453; 4 session date -> T-443; 5 clock -> T-444; 6 watchdog -> T-445; 7 Kite/gap events + 8 outbox -> T-446; 9 AIAD intake -> T-447; 10 runbook -> T-448; 11 verify rotation -> T-450. Claude 12 -> T-487; 13 -> T-488; 14 -> T-489; 15 -> T-490; 16 -> T-491; 17 -> T-505. D-001 in DECISIONS.md: fixed in e6bc1a0 (no ticket).

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| PR §1.1 | No proven edge: targets about 0.7× the stop vs the 1.5 gate; 31% first-target hits vs 59% needed; all option families lose | NOT ADDRESSED (waiting for data, by design) | Gate stays shadow; user: keep the 1.5 minimum, decide 15 Oct (10c3786) | T-294, T-347, T-211 (open) |
| PR §1.2 | Core not robust (browser drives the cycle, logs lost, silent workers) | ADDRESSED | T-260..T-265 built (757c173, 897e789, 562a1ca); bulk accepted 9 Oct | – |
| PR §1.3 | Evidence loop broken (0/67 labelled, batch stuck) | ADDRESSED (live proof pending) | T-268 post-conditions, T-265 bundle after batches, T-267 outcome fields | T-429 (open) |
| PR §1.4a / FT-01/03/14, TA F2/F5 | Closed trades shown open; P&L from Kite day average | ADDRESSED | T-270, T-277, T-405..T-407 (fills basis) | T-376 (open): Console tradebook check |
| PR §1.4b / FT-02 | Three pages, three day results | ADDRESSED | T-277 one set of totals | T-417 (open): counting-basis label |
| PR §1.4c / TA F1/F8 | Alerts median 15 min late; 3 of 9 EXIT alerts false | PARTLY | T-267 simulated p50 31 s; T-273 budget checked live; no live latency figure; freshness filters not done | T-366 (open) |
| PR §1.4d / FT-06, D11, P1-11, ADR-14 | Index plan approvable, "rerun replay" text | ADDRESSED | T-269 information-only, decoupled from gate mode | – |
| PR §1.4e / FT-05 | Page reopened in TEST mode | ADDRESSED | T-419 server-checked test mode; desk v2 default bfc0498 | – |
| PR §1.4f / O-1, FT-16 | Charts zoom on scroll | ADDRESSED | T-284 (d272289), T-389 desk v2 | – |
| PR §1.5, §8 | Process failure: commit storm, no acceptance | PARTLY | Freeze in tools (T-274) and PROCESS.md exist; 22 commits inside 08:30–15:45 on 8 Oct (hotfix trial); bulk acceptance replaced per-ticket checks | – |
| PR §7 | Acceptance steps 1–14 (kill drill, WSL stop, session verify, timing) | PARTLY | T-275 notes say drills were not run on live services; session verify on live not yet recorded | T-429, T-430 (open) |
| PR (new) | Bulk acceptance closed tickets with unbuilt parts | NOT ADDRESSED | T-261 (P1-14), T-289 (ADR-16, clock), T-290 (TLS) accepted though their notes say not done | – |
| PR §3 ADR-7, 01 P2-1/P2-2 | One Next.js Desk; static dashboard retired | SUPERSEDED/DECIDED | T-288 dropped 6 Oct (R-102); desk v2 in the static dashboard accepted 8 Oct | – |
| PR §4 | Known leftovers T-278..T-285 | ADDRESSED | All DONE in the bulk acceptance (T-283 hooks and T-285 history timer noted as leftovers) | – |
| PR §5 | Release conditions (independent review, browser gate, replay soak) | PARTLY | Browser gate T-276 done; Codex work reviewed only on 15 Oct; no replay-soak record found | – |
| PR §6 | D-01, D-02, D-06, D-07, D-10, D-16, D-18, D-20, D-21, D-23, D-24, D-25, D-26, D-28 still PENDING on the board | SUPERSEDED/DECIDED (board stale) | R-100 6 Oct (renew Kite, stocks on paper, brakes as information, event days annotated); T-295; T-297; T-424; fbead9b; R-098; T-288 dropped; T-373 carry | T-299 (hygiene) |
| PR §6 | Still undecided: D-03 D-04 D-05 D-08 D-11 D-12 D-13 D-14 D-15 D-17 D-19 D-22 D-27 D-29 | NOT ADDRESSED | Waiting for the user; D-05 partly answered (fbead9b 30-min window) | D-xx (open) |
| PR §6 D-09 / 01 ADR-4.5 | Off-VM mirror on a second disk | PARTLY | Mirror is `%LOCALAPPDATA%` on C: (same disk as the VHDX), copies kept 60 days | – |
| PR / DECISIONS | D-001 "intraday only" vs user's 8 Oct carry allowed | NOT ADDRESSED | DECISIONS.md:19 vs T-373 / 06862fd | – |
| 01 F1 | Kite expiry not told or recorded; runbook says restart insight-data | PARTLY | Shell Kite pill and session check exist; no transition event; OPERATIONS.md:64 still says restart, though kite.py reads the token per request | – |
| 01 F2, S6, P1-5, ADR-12 | Dev machine can log in to Kite; no record of which host | PARTLY | Role is shown in the UI and the Kite status call is skipped on dev (SettingsV2.jsx:91); Athena does not refuse the login | – |
| 01 F3, P1-6 | 429s, four limiters, one symbol aborts the pass | PARTLY | Per-symbol isolation (ideas/service.py:328); shared limiter T-413; no failed_symbols, 429s not counted | T-287 (open) |
| 01 F4 | NSE download failures | ADDRESSED | T-411 browser UA, T-424 previous-day fallback, fail closed | – |
| 01 F5, P2-9 | AIAD crash loops | ADDRESSED | T-291: not crash-looping, advisory only | – |
| 01 F6 | WSL stop / in-memory state lost | PARTLY | Windows watchdog Watch-MarketMindWsl.ps1 (T-275); recorder timer Persistent; in-memory state not restored | – |
| 01 F7, P1-16 | Disk check measures the virtual disk | ADDRESSED | T-285 disk_guard.py + marketmind-disk-guard.timer | – |
| 01 F8, D12, P2-6 | Clock check; `date.today()`; three "today" helpers | PARTLY | `clock_status()` exists (security_guards.py:78) but nothing uses it; `date.today()` remains at api.py:1581, watch_market.py:11, trade_tracker/storage.py:419 | – |
| 01 F9 | SQLite: several connect helpers, telemetry in the decision DB | PARTLY | BEGIN IMMEDIATE in decide; telemetry batched (T-262); about 8 connect helpers remain; Operations still in orchestrator.sqlite3 | – |
| 01 F10 | Snapshot gaps have no marker row | NOT ADDRESSED | No gap or missed-minute event anywhere | – |
| 01 F11, P1-9 | Batch post-conditions, recovery, corrupt state | PARTLY | Post-conditions done (e5ca6aa, T-268); recovery_sessions still 5; corrupt state.json silently becomes {} (runner.py:94-97); no per-job log file | – |
| 01 F12, P0-3, ADR-2 | Unsupervised workers; constant /health | ADDRESSED | supervisor.py, /health/ready, Restart=always (T-261, 897e789, 4a0bb04) | – |
| 01 F13, D6, P0-4, ADR-1 | Browser drives the decision cycle | ADDRESSED | decision_scheduler.py (757c173); live: 455 of 457 gaps within 30 ± 5 s | – |
| 01 F14 | Logs lost while the Orchestrator is down | ADDRESSED | JsonLineHandler writes to journald (market_observability/client.py:164) | – |
| 01 F15 | Tracker status constant | ADDRESSED | Tracker /health/ready (4a0bb04) | – |
| 01 F16, P1-10 | Athena 500s; error rate not watched | PARTLY | Response models fixed + regression test (e5ca6aa); no 5xx-rate alert | – |
| 01 F17 | Ideas pass slow; age not a health input | ADDRESSED | Fast pass (T-267); ideas_worker heartbeat (03fb4ae) | – |
| 01 F18, F19, P2-7 | lan-gateway, timers, watchdog age not watched | PARTLY | Recorder has Restart=on-failure; watchdog.sh list lacks mia-lan-gateway; timer age only in status_all on demand | – |
| 01 F20 | Update during the session | ADDRESSED | T-274 freeze refusal; `--force-reason` logged as an incident (PROCESS.md §5a) | – |
| 01 P0-1, ADR-3 | Log message text discarded | ADDRESSED | Message and traceback kept, redacted (client.py:74, 175); T-264 | – |
| 01 P0-2 | journald limits enforced on install and update | ADDRESSED | zz-marketmind.conf from logging.yaml (20 GB / 120 days), mm_logs.py, install-suite.sh:164 | – |
| 01 P0-2, §4.10 | Quieter AIAD intake (by session window) | PARTLY | aiad-knowledge-intake.timer still every 120 s, around the clock | – |
| 01 P0-6 | Operations in own store, aggregates, prune only after bundle | PARTLY | Archive-before-prune with checksums done (archive.py); still in orchestrator DB, 14 days, 25% GET sampling, prune not tied to bundle verify | – |
| 01 P0-5, ADR-4 | Nightly bundle + mirror + verify | ADDRESSED | marketmind-session-bundle.timer 19:20; session verify (7402b54); mirror (50e9e0f) | T-429 (live proof) |
| 01 §3.1 bundle a–c | Bundle grows, runs before batches, stays on the VM | ADDRESSED | Waits for batches; slim export (session_transfer.py:206); mirror | – |
| 01 §4.8, ADR-11, P1-8 | No record of the config in force | ADDRESSED | config_snapshot.py with CONFIG_CHANGED_MID_SESSION; T-365 provenance | – |
| 01 §3.1 | Incident files deleted after 30 days | ADDRESSED | Kept 400 days (logging.yaml, 7402b54) | – |
| 01 §3.1, P3 | Verify reports never rotated | NOT ADDRESSED | No retention key for verify reports | – |
| 01 §4.3, ADR-6, P1-7, P2-5, D13 | Four Kite clients, per-process instrument dumps | PARTLY | Shared limiter T-413 only; api.kite.trade still in orchestrator/config.py, insight_data, signal_engine, Athena | T-287 (open) |
| 01 §9 | "No fifth Kite client" | NOT ADDRESSED | signal_engine/service.py calls Kite directly (new since the review) | T-287 (open) |
| 01 §4.4, ADR-5, P1-1, S4 | Runtime DBs and token inside the checkout | NOT ADDRESSED | Default paths unchanged | T-286 (open) |
| 01 §4.5, ADR-16, P2-3 | No schema version, ad-hoc ALTERs | NOT ADDRESSED | No `user_version` anywhere; T-289 closed with "ADR-16 NOT done" | – |
| 01 §4.6 | Read paths that write | NOT ADDRESSED | GET /inbox runs the sweep (ideas/router.py:333); GET /decision creates one (api.py:1437) | – |
| 01 §4.7 | Personal-trade verdict duplicated in JS | ADDRESSED | personal-trades.js:342 says there is no client-side verdict | – |
| 01 §4.7, §4.9 | Delete list (recorder, Node Insight servers, stray files, app.sh duplicates) | PARTLY | Stray `=2.0` and `.patch` files deleted in the working tree, not committed (T-370 in progress); recorder and :4173/:4174 remain | T-370, T-299 (open) |
| 01 §4.7, P2-8, ADR-8 | Orchestrator imports telegram_bot formatter; boundary doc and test | PARTLY | Boundary test exists but skips telegram_bot; inbox.py:318 still imports `_format_message`; SERVICE_RESPONSIBILITIES.md last changed 75123f5 | – |
| 01 §4.7, P3 | Athena decision-era services | NOT ADDRESSED | Still present | T-371, T-370 (open) |
| 01 P1-13 | One origin; static dashboard frozen | PARTLY | Launcher opens :3000 and :3100 (Start-MarketMind.ps1:156); CORS lists remain; freeze dropped with T-288 | – |
| 01 D1, D2, ADR-10, P1-12 | Ideas rebuilt each pass; bar time vs wall time | ADDRESSED | T-266 (bar_time/detected_at), T-361 closed bars only | – |
| 01 D3, D4, D8, ADR-9, P1-4 | Approval atomic and recorded | PARTLY | BEGIN IMMEDIATE + status check (inbox.py:256); snapshot (router.py:702) lacks quote and age, config hash, commit, link id; verdict still recomputed per read | – |
| 01 D5, P0-7 | Stale approvals forwarded when Telegram is switched on | ADDRESSED | orchestrator/forward_guard.py (T-263) | – |
| 01 D7, P1-14 | NIFTY setup state lost on restart | NOT ADDRESSED | Fresh `ForecastEngine()` at api.py:119; no restore, no reset marker (T-261 claims it) | – |
| 01 D9 | Gate blocks everything | SUPERSEDED/DECIDED | Gate stays shadow; T-217 decision 15 Oct (10c3786) | T-347 (open) |
| 01 D10 | Outbox conflict dropped after one warning | NOT ADDRESSED | api.py:170-172 | – |
| 01 S1 | Phone can approve over plain HTTP | ADDRESSED | Phone read-only until HTTPS (web-access.mjs:223) | – |
| 01 S2, P2-10 | Global lockout; no HTTPS for the phone | NOT ADDRESSED | passcode.mjs:57 global (PC exempt); T-290 notes "TLS still open" | T-388 / D-27 (related) |
| 01 S3 | Unauthenticated loopback writes | NOT ADDRESSED | – | T-367 (open) |
| 01 S5, P1-15 | Rotate the Kite secret | NOT ADDRESSED | User does it 9 Oct after 15:45 | T-113 (open) |
| 01 S7 | Incident files readable by everyone (644) | NOT ADDRESSED | watchdog.sh:57 `chmod 644` | depends on D-11 |
| 01 S8, P2-11 | Operator not in group `mia` | NOT ADDRESSED | Decision pending | T-228 / D-11 (open) |
| 01 S9 | Cloud CLIs receive evidence | ADDRESSED | Opt-in AIAD_ANALYSIS_PROVIDERS, evidence only (CLAUDE.md rule) | – |
| 01 ADR-13, P1-2 | User alarmed by sound; system status; host watchdog | PARTLY | Windows watchdog + incident (T-275); Kite pill, critical banner (T-394.3); no /api/system/status; no sound for platform faults | – |
| 01 ADR-15 | /monitor as the single read model | ADDRESSED | T-270/T-271 server verdicts | – |
| 01 P2-4 | Hot-store pruning + weekly VACUUM | NOT ADDRESSED | decision_evidence never pruned (immutability trigger, storage.py:104); VACUUM only in the slim export | – |
| 01 P3 | Monthly restore drill; Notifier formatter in market_contracts | NOT ADDRESSED | No restore-drill timer | – |
| 01 §9 | Gates not enforced; Telegram stays off | ADDRESSED | Backtest gate shadow, forwarding off | – |

### 02-functional-acceptance.md + 03-performance.md (13/15 defect batches)

Counts: ADDRESSED 47 / PARTLY 17 / NOT ADDRESSED 7 / SUPERSEDED-DECIDED 3 (74 findings; some rows group several).

Proposal to ticket mapping: 1 FT-15/49 -> T-436; 2 FT-52 -> T-437; 3 V12 -> T-438; 4 V10 + 5 V15 -> T-439; 6 V13 -> T-450; 7 E-3 -> T-440; 8 FT-51/V14 -> T-451; 9 FT-28 -> T-452; 10 V3 -> T-489; 11 budgets -> T-491. T-292 row lists FT-24/29/33/34/38/50 that are already fixed -> T-505.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| 02 | FT-01 P&L on an Active trades row disagrees with its own verdict | ADDRESSED | `monitor.py:785` sends `leg_pnl` and `pnl_basis` from fills. T-270 DONE (accepted 9 Oct) | — |
| 02 | FT-02 three different "today" totals and trade counts | PARTLY | `fills_basis.day_summary` (8899fbf). Still open: matching the Zerodha Console tradebook, and the counting basis on the v1 KPI strip | T-376, T-417 (open) |
| 02 | FT-03 Personal trades lists closed positions as open | ADDRESSED | `lib/personal-trades.js:297` asks for `?status=open`. Closed trades sit in their own panel (T-270/T-277) | — |
| 02 | FT-04 closed cards show a live verdict | ADDRESSED | `verdictOf()` (personal-trades.js:345) shows only the server's verdict; the client fallback is gone | — |
| 02 | FT-05 Orchestrator reopens in TEST mode | ADDRESSED | `ideas-view.js:12` always starts `mode='live'`. Server switches replay off from 09:00 (e80c71f, `go_no_go.py:298`) | — |
| 02 | FT-06 index plan says "rerun replay" and can be approved | ADDRESSED | `service.py:924-933` files the plan as INFO_ONLY with the reason. T-269 DONE | — |
| 02 | FT-07 TEST inbox never lapses | ADDRESSED | `ideas-view.js:1491` lists the TEST backlog read-only, never approvable | — |
| 02 | FT-08 / FT-23 / FT-48 one idea id carries two lifecycles; intraday ideas stay active; expiry not voided | ADDRESSED | T-266 DONE: a re-entry is a new leg, intraday ideas close at session end, replay shows 0 voided expiries | — |
| 02 | FT-09 lifecycle notices appear as approval items | ADDRESSED | `monitor.py:540`: only ENTRY rows can be approved; tested in `test_t254_desk.py` | — |
| 02 | FT-10 false ban-list incident | ADDRESSED | `batch_health.py` uses `ban_loaded(today)` and falls back to the previous day as a WARNING (T-268, T-424) | — |
| 02 | FT-11 Development board drops rows | ADDRESSED | Row splitter in `development_workspace.py:44` respects escaped pipes (562a1ca) | — |
| 02 | FT-12 two breadth figures on one screen | ADDRESSED | `HeaderStats.jsx` removed; Dashboard v2 (T-277/T-395) | — |
| 02 | FT-13 data marked LIVE after the close; STUB breadth card | ADDRESSED | T-282 (d272289) labels by calendar; `index.html:150` has no STUB wording | — |
| 02 | FT-14 Portfolio says no broker while Kite is connected; ws-status import error | ADDRESSED | `holdings_sync_service.py:163` treats the Kite session as the account; ws-status now says honestly that ticks are not in this build | — |
| 02 | FT-15 / FT-49 `/portfolio` returns news headlines as "positions" with "bias: Bullish" | NOT ADDRESSED | `domain_views.py:85-110` still ranks news into positions and bias; `app/api/portfolio/route.js` still proxies it | (T-299 overlaps) |
| 02 | FT-16 wheel over a chart zooms it | ADDRESSED | `MIA_CHART` forces the wheel options (`index.html:317-326`); Athena `lib/chart-interaction.js` (T-284) | — |
| 02 | FT-17..FT-22, FT-25, FT-30 chart size, order, names, truncation, untracked count, top bar, phone | ADDRESSED | Superseded by desk v2 (T-389, user-accepted 8 Oct). Index VWAP dropped (T-398) | — |
| 02 | FT-24 recorder shows FAIL after its scheduled stop | ADDRESSED | `session_controller.py` returns "Stopped as scheduled" and has a test. The T-292 row still lists it | — |
| 02 | FT-26 hidden polling and writes from an idle page | ADDRESSED | `trade-alarm.js` uses SSE plus a 30 s cursor recovery; Replay loads only on click; server scheduler (T-260) | — |
| 02 | FT-27 list payloads of 1-2 MB | ADDRESSED | `events=compact` (`router.py:179`); one batched event query (`store.py:1011`) | — |
| 02 | FT-28 Athena pages shift while loading | PARTLY | Pages were replaced by v2 (T-391/395/396), but nothing has measured or tested the shift since | — |
| 02 | FT-29 Insight returns 501 | ADDRESSED | `insight_data/signals_api.py`; deployed copy answers 200 | — |
| 02 | FT-31 `/chat` redirect hard-coded; AIAD page overflows on the phone | PARTLY | `aiadBaseFor(host)` fixed the redirect; the 292 px AIAD overflow is unchecked | T-292 (open) |
| 02 | FT-32 time formats mixed | ADDRESSED | `istStamp()` in `lib/ist-format.js` is used on Batches, Settings and Research | — |
| 02 | FT-33 database size shown in raw bytes | ADDRESSED | `_human_bytes()` in `domain_views.py` | — |
| 02 | FT-34 parameter validation gaps | ADDRESSED | `orchestrator/tests/test_ft34_validation.py` plus Athena tests (15-defect-batch-2) | — |
| 02 | FT-35 unknown ticker takes 4-8.6 s | PARTLY | Down to 2.7 s; a cache for "no data" answers still needs a decision | T-292 (open) |
| 02 | FT-36 no framing protection; Host header not checked | PARTLY | Frame headers now on :8001 (`security_guards.py`) and :3000. Host guard is still off by default (`web_guard.py:83`) | T-367 (open) |
| 02 | FT-37 Tracker sync text stuck on the start-up error | ADDRESSED | A successful sync clears `last_error` (`personal_trades.py:723`) | — |
| 02 | FT-38 Operations and /health disagree about Insight | ADDRESSED | Probe now targets the local :8004 `/api/runtime` | — |
| 02 | FT-39 no option-chain provider; FYERS label | PARTLY | `/options` now says it is a placeholder. The FYERS name remains (`providers.py`, `dashboard.js:408`) | T-292 (open) |
| 02 | FT-40 raw event names; carried position shows time only | PARTLY | Event names humanised. Carried date still uses `fmtTime` (`OpenPositionCard.jsx:33,98`) | T-292 (open) |
| 02 | FT-41 small text slips on cards; index picker has ~100 entries | PARTLY | Missing space fixed. Picker still takes every NSE INDICES row (`watch_market.py:28`) | T-292 (open) |
| 02 | FT-42 "n 1 · T1 100%" reads like evidence | NOT ADDRESSED | `desk-format.js:148` still prints `n ${s.n} · T1 …` with no small-sample label | T-292 (open) |
| 02 | FT-43 TEST MODE pill on all day | ADDRESSED | Test-mode state is checked on the server (`useTestMode`, e80c71f) | — |
| 02 | FT-44 board status stale; no pre-push hook | ADDRESSED | `board_summary.py --check` plus `.githooks/pre-push` | — |
| 02 | FT-45 Node dashboard test never runs in the gate | ADDRESSED | `release-gate.sh:75` runs `node --test` on 9 files | — |
| 02 | FT-46 three different market regimes | PARTLY | Orchestrator has one vocabulary (`regime_vocab.py`). Athena `/wealth/regime/current` still uses its own labels | T-371 (open) |
| 02 | FT-47 replay ideas keep raw trading symbols | ADDRESSED | `simulate.py:141` sets `display_name`. Rows stored before that keep raw names until the replay is regenerated | — |
| 02 | FT-50 ban-list text asks the user to POST by hand | ADDRESSED | `BanListPanel.jsx`; the message points to the panel | — |
| 02 / 03 | FT-51 / V14 slow `/session/today` and `/finance/forecast` | PARTLY | The forecast no longer calls AI. `/session/today` has no cache and runs its probes one after another; not re-measured | — |
| 02 | FT-52 `enter` link checks the body before the mode | NOT ADDRESSED | `LinkEnter.position_id` has `min_length=1` (`router.py:41`), so `{}` still gets 422 before the 409. T-269 claimed it | — |
| 02 | FT-53 equity ideas created on the 15:30 bar | PARTLY / decision | Risk gate stops approval after 14:45 (`risk.yaml:22`), but ideas are still created. This is a trading-rule decision | T-292 (open) |
| 02 | E-1 seeded offline end-to-end run in the gate | ADDRESSED | `release-gate.sh:82-87` runs `tests/e2e/run-smoke.sh` (T-276) | — |
| 02 | E-3 cross-page consistency check in verify | NOT ADDRESSED | `scripts/verify.py` has no comparison of open counts, closed counts or the day's result. T-276 claimed it | — |
| 02 | E-4 verify checks that test mode is off | ADDRESSED (differently) | Server turns replay off in session; go-no-go reads it | — |
| 02 | E-gaps: Orchestrator phone layout, layout shift, after-close status tests | PARTLY | Desk `.cjs` e2e tests exist; no layout-shift or 390 px desk overflow test | — |
| 02 | R-071 backtest gate must enforce | SUPERSEDED / DECIDED | Lead decision on the board: gate stays shadow; D-03, D-04, D-14, D-16 pending | D-03/04/16 |
| 02 | R-072 31 LIMIT_STOP_ADVISED alerts are noise; daily loss ignores personal trades | SUPERSEDED / DECIDED | Those events are retired under R-083 (`personal_trades.py:38-46`); personal limits are advisory (D-006) | — |
| 02 | R-075 phone access not deployed | ADDRESSED | T-231 DONE. Turning it on is gated by D-27; Tailscale is T-388 | D-27, T-388 |
| 02 | R-078 / R-063 pages with no requirement (Finance, Research lab); AI call inside MIA | PARTLY | Redirect fixed; the pages are still reachable | T-299, T-370 (open) |
| 02 | R-080 analysis of the 5 Oct trades | ADDRESSED | T-235 DONE (`06-trade-analysis.md`) | — |
| 02 | R-082 session outcomes panel | ADDRESSED | T-236 DONE (`outcomes-panel.js`, `/session-outcomes`) | — |
| 02 | R-061 after-close batches failing | ADDRESSED | T-268 DONE (batch post-conditions, same-session dating) | — |
| 02 | C3 "latest on top" versus stable row order | SUPERSEDED / DECIDED | Lead decision "lists newest first"; desk v2 freezes rows on hover (T-272 → T-389) | — |
| 03 | V1 `/history` polled every 2 s (530 KB each) | ADDRESSED | `trade-alarm.js:55-64` uses SSE plus a 30 s `/history/latest?after=` recovery | — |
| 03 | V2 event loop stalls | ADDRESSED | `asyncio.to_thread` used 18× in `router.py` and 49× in `api.py` (9a227eb, T-262) | — |
| 03 | V3 `decision_evidence` grows with open tabs and cannot be deleted | PARTLY | Server-side 30 s scheduler (T-260). Each decision still stores a full ~100 KB payload; no compression or delta (`storage.py:107,323`) | — |
| 03 | V4 `/ideas` N+1 queries, no session filter | ADDRESSED | Events read in batched `IN` queries (`store.py:1011`); compact events | — |
| 03 | V5 Orchestrator serves nothing compressed | ADDRESSED | `http_perf.py` adds GZip and skips SSE | — |
| 03 | V6 chart cache TTL equals the refresh; cache check inside the semaphore | ADDRESSED | `ChartCache` lifetime per bar interval; cache checked first; stale served on error (`api.py:387-418`) | — |
| 03 | V7 `/operations/summary` slow | ADDRESSED | Result cached and aggregated with `json_extract` (`operations.py:82-92`) | — |
| 03 | V8 journald cap too small | ADDRESSED | T-264 DONE (`scripts/mm_logs.py`, 45+ days) | — |
| 03 | V9 batch unit timeout shorter than its jobs | ADDRESSED | `TimeoutStartSec=20h` (`mia-batches.service.in:22`); T-268 | (T-429 measures) |
| 03 | V10 empty log events; ClientDisconnect tracebacks; wrong service attribution | PARTLY | Empty INFO records filtered (`client.py:131-135`). ClientDisconnect still not caught (`operations.py:197`); attribution unfixed | — |
| 03 | V11 Windows `localhost` adds ~211 ms | ADDRESSED | T-223 DONE (Windows URLs use 127.0.0.1) | — |
| 03 | V12 15 s polls and hidden-tab polling | PARTLY | Desk poller pauses when hidden. `release-ui.js:41` polls every 15 s always; `operations.js` polls even when its tab is closed | — |
| 03 | V13 `news_history` is never pruned | NOT ADDRESSED | No DELETE or retention anywhere; `market_feed.py` is the only writer | — |
| 03 | V15 no memory limits; RSS reported only on Windows | NOT ADDRESSED | `MemoryHigh` only on mia-collector; `/api/runtime` memory only when `os.name=='nt'` (`client.py:227`) | — |
| 03 | V16 browser telemetry sends one POST per event | ADDRESSED | `telemetry.js` batches its flush; the collector accepts arrays (F6-09) | — |
| 03 | V17 SIGKILL stop timeouts | ADDRESSED | T-223 DONE (graceful shutdown) | — |
| 03 | V18 deploys during the session | ADDRESSED | Change freeze 08:30-15:45 (562a1ca, `ops.conf`, CLAUDE.md) | — |
| 03 | §8.1 budgets B1-B14 not enforced | NOT ADDRESSED | No automated performance-budget check in the gate, verify or a batch | — |
| 03 | §3.3 every chart refresh re-sends all 500 bars | PARTLY | Lessened by gzip and charts only on demand; `watch/chart` still has no incremental parameter | — |

### 04-ui-ux.md, ux-T-389..T-404 reviews, 17-ui-audit-*

Counts: ADDRESSED 72 / PARTLY 26 / NOT ADDRESSED 26 / SUPERSEDED-DECIDED 14 (138 findings; some rows group several).

Proposal to ticket mapping: Abbreviations in this table: A/P/N/S = ADDRESSED/PARTLY/NOT ADDRESSED/SUPERSEDED-DECIDED. 1 news order -> T-435 (IN PROGRESS); 2 news labels -> T-462; 3 holdings -> T-463; 4 LAN writes -> T-464; 5 /chat LAN -> T-465; 6 handoff -> T-467; 7 tokens + 8 targets -> T-468; 9 iframe fallback -> T-469; 10 AIAD wording + 11 a11y -> T-466; 12 research label -> T-470; 13 outcomes comparisons -> T-471; 14 cloud transparency -> T-500; 15 alert quality -> T-502; 16 idea stop -> T-501; 17 portfolio LAN -> D-31 + T-503; 18 v2 default -> D-30; 19 split T-414 -> T-505.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| 04 | O-1 mouse wheel over a chart zooms it and the page stops scrolling | A | `index.html:318-360` wheel off, Ctrl/focus zooms; `lib/chart-interaction.js:9-115`; T-284 `d272289` | |
| 04 | O-2 approval chart small, low and far from the decision | S | User decided charts are an overlay opened on demand only (T-389 `bec41c8`) | |
| 04 | O-3 queue lists events, not ideas; Approve shown on STOP HIT | A | desk v2 one row per subject (`desk-model.js` lanes); T-266, T-423 | |
| 04 | O-4 index plan card has Approve/Reject and "rerun replay" | A | T-269 DONE; "rerun replay" is gone from the dashboard | |
| 04 | O-5 phone Active trades shows only the Name column | A | desk v2 phone read-only rows; T-338 puts trades first on the phone | |
| 04 | O-6 oldest first; user wants newest on top | A | desk v2 sorts by `opened_at` (`desk-model.js:290`); T-272 superseded by it | |
| 04 | O-7 charts for a position are on another tab | S | F overlay on the same screen (user decision: charts on demand) | |
| 04 | O-8 Markets tab charts 2 px tall | S | Markets tab is not part of desk v2; never confirmed as a defect (review question 6) | |
| 04 | O-9 three names for one contract | A | one `kiteName()` formatter (`desk-model.js:217`); `test_kite_names.py` | |
| 04 | O-10 verdict truncated; loss figure differs from the P&L cell | A | desk v2 case file labels each rupee figure | |
| 04 | O-11 "stale" has no age or market-closed state | A | `desk-model.js:939` "market closed (last price at the close)" / "STALE as of"; T-421 | |
| 04 | O-12 alerts feed is flat, no priority | A | T-273 tiers and dedupe, verified live 8 Oct | |
| 04 | O-13 two things named "Replay" | A | `desk-v2.js:157-174` "Live / TEST data"; day replay moved under Review | |
| 04 | O-14 Evidence tab shows a STUB breadth card | A | T-277; `index.html:150` no STUB wording | |
| 04 | O-15 number formats differ inside one card | A | desk v2 uses `MIA_FMT` (desk-format.js) | |
| 04 | O-16 trailed stop shown as "SL = T1, R:R 1.00" | A | `desk-model.js:621` records "stop trailed" as a fact; T-271 | |
| 04 | O-17 sound off by default; alarm silent in SHADOW | A | alerts-fx sound owner (T-394.3 `7981386`), visible sound state (T-273); legacy `trade-alarm.js:46` still ignores SHADOW | |
| 04 | O-18 header text explains the system instead of the state | A | desk v2 short labels with "why" popovers | |
| 04 | O-19 three colour palettes stacked in one stylesheet | P | `dashboard.css` still has 5 `:root` blocks; desk v2 uses its own CSS | |
| 04 | O-20 text as small as 9 px | P | `dashboard.css:51,83,118,142` still 9 px; `desk-v2.css` minimum 10.5 px | |
| 04 | M-1/M-2 four charts per contract; long explainer copy | S | Markets tab replaced by one overlay chart in desk v2 | |
| 04 | M-3 "Load SIMULATED" charts in the live workspace | P | disabled during market hours (`release-ui.js:28`, T-419) but still in the workspace | |
| 04 | R-1/R-2 Replay tab POSTs to Kite on page load; "scroll to zoom" hint | A | `replay-view.js:81-83` loads on first tab visit only; hint now says "Ctrl + scroll" | |
| 04 | P-1 Operations shows raw JSON | A | `operations.js:4` puts JSON behind `<details>` | |
| 04 | P-2 Evidence tab overflows on a phone | S | v1 tab, no longer the default view (not re-measured) | |
| 04 | A-1 "Open positions" lists closed positions | A | T-277 DONE; personal v2 | |
| 04 | A-2 verdict computed twice (browser and server) | A | `lib/personal-trades.js:344` client `positionAdvice` removed | |
| 04 | A-3/A-4 position card 400 px tall; disclaimer repeated per event | P | personal v2 trade file built (`0e28ac2`) but opt-in; v1 is the default | |
| 04 | A-5 Session page lists closed trades inline | P | session v2 is checklist-only, but opt-in | |
| 04 | A-6 Orchestrator inside Athena is an iframe | S | T-288 Next.js desk DROPPED 6 Oct (R-102); iframe kept | D-25 |
| 04 | A-7 dashboard "MY TRADES" figure unlabelled and inconsistent | P | dashboard v2 day block labelled; opt-in | |
| 04 | A-8 breadth shown twice with different values | A | T-277; dashboard v2 shows "n quoted" | |
| 04 | A-9 hover card covers header stats | A | T-339 header rework `2156f26` | |
| 04 | A-10 13 nav entries; phone nav scrolls sideways | P | shell v2 nav by job + phone bottom bar (`ef2de2d`); opt-in | |
| 04 | A-11 research caveat truncated | A | `lib/market-display.js:4-19` fixed 7 Oct; v2 drops "DO NOT CHASE" | |
| 04 | A-12 mixed 12 h / 24 h time and date formats | A | `dashboard/format.js` `istClock`, 24 h (T-339) | |
| 04 | A-13 Athena charts hijack the wheel | A | T-284 `d272289` | |
| 04 | A-14 Settings one 3,377-line page; recorder age in seconds | P | settings v2 split; session v2 shows a clock time; v1 default unchanged | |
| 04 | A-15 lime green means everything | P | tokens v1.1 reserve colours; v1 `globals.css` still lime | |
| 04 | §4/§9 one Next.js app, five destinations, retire the static page | S | T-288 DROPPED 6 Oct; lane and product name still pending | D-25 |
| 04 | §4.3 session modes from the exchange calendar | A | T-283 session mode; T-394/T-395 phase models | |
| 04 | §4.4 lifecycle rules: hover freeze, closed rows linger, carried divider | A | T-389 desk v2; values await one-session confirmation | D-05 |
| 04 | §4.4.6 "To approve" display cap / top-only selection | S | user 9 Oct: approve lane shows 15 rows, no idea cap (`fbead9b`) | D-26 |
| 04 | §5 chart interaction spec (pop-out, 2x2 overlay, default indicators, keys) | P | wheel/focus/touch done (chart-interaction.js); pop-out and 2x2 view not found | |
| 04 | §6.1-6.2 alert tiers, grouping, dedupe | A | T-273 DONE | |
| 04 | §6.3 alert-quality measures shown in Review (interrupts/hour, ack time) | N | no such block in outcomes or desk; budget values pending | D-24 |
| 04 | §6.4 server-side acknowledge/snooze, tab title, OS notification | A | T-283 `alert-acks.js`; `alerts-fx.js:715` tab title; Notification API deliberately not used | |
| 04 | §7 index plan becomes a Watch card with `contract_reason` | A | T-269 DONE | |
| 04 | §8 Session outcomes comparisons (regime, gate, time, taken vs not), date range, sparkline, tag override | P | T-236 panel has family, regime, gates, failure reason (`outcomes-panel.js`); comparisons missing | |
| 04 | §9.2 one SSE stream instead of many timers | P | T-389.1 shared poller (one poll per source), not one stream | |
| 04 | §11 lane ownership and product name | N | pending decision | D-25 |
| 17-athena | Density rework (rail, tables, cards) | A | `2156f26` (T-339, superseded by v2 pages) | |
| 17-athena | Colour used for urgency only (needs JSX tone classes) | P | v2 pages on tokens; v1 unchanged | |
| 17-athena | Portfolio empty state: broken glyph, tall box | P | glyph replaced by an `Icon` (`portfolio/page.jsx:1021`); tall dashed box remains | |
| 17-athena | `/chat` 682 px wide on a 390 px phone | N | `/chat` now redirects to AIAD `:3100`, which is unreachable on the LAN (`app/chat/page.jsx`) | |
| 17-orch | Density changes (scanner collapsed, top bar, tabular figures) | S | superseded by desk v2 (T-338 SUPERSEDED) | |
| 17-orch | Daily loss used in the sticky bar | A | desk v2 polls risk-budget and risk-day (`desk-v2.js` URLS) | |
| 17-orch | Second grid column for queue and alerts | S | desk v2 lanes | |
| T-389 | MF1 chart overlay only; f/F key clash | A | `desk-v2.js` header comment: overlay on demand (F); `bec41c8` | |
| T-389 | MF2 every level in points and ₹ per lot | A | `desk-model.js:83` per-lot rupees | |
| T-389 | MF3 sizing from live rules, not ₹1,500/₹2,500 | A | T-400 `0e28ac2` lots = min(risk, cash, cap) | |
| T-389 | MF4 live premium, age and CHASE on idea rows | A | `desk-model.js:173-184,344` | |
| T-389 | MF5 liquidity as numbers | A | `desk-model.js:187-199` bid/ask, ₹/lot, lots | |
| T-389 | MF6 session clock, expiry day, auction freeze | A | `desk-model.js:253-262`; `desk-v2.js:405` | |
| T-389 | MF7 stale feed limit defined | P | QUOTE_STALE alert exists (alerts-fx); freshness filter still open | T-366 |
| T-389 | MF8 backtest HELD is never approvable | A | `desk-model.js:332` | |
| T-389 | MF9 discipline shown as facts | A | `desk-model.js:619-638` stop moved, last loss | |
| T-389 | MF10 Kite symbol visible | A | `desk-v2.js:125` | |
| T-389 | SF stop hit: qty to exit, "no SL-M on options" | P | "pts past the stop" present (`desk-model.js:766`); qty and SL-M note not found | |
| T-389 | SF "Quality checks PASS · edge NONE SHOWN" | P | "Quality checks" label present (`desk-model.js:847`); edge wording not verified | |
| T-389 | SF unlinked fill inherits the idea's stop as "idea stop (not yours)" | N | not found in trade_tracker or desk | |
| T-389 | SF "Orchestrator unreachable" fallback for the Athena iframe | N | `app/orchestrator/page.jsx` renders the iframe with no fallback | |
| T-389 | Missing info: delta, IV, MIS/NRML on row; price after exit; alert-to-action time | P | theta per lot present (`desk-model.js:160`); the rest not found | |
| T-389 | Domain errors (15:40 close, retired limits, R:R basis, arithmetic) | A | design `0c061db`; T-400; R:R minimum still being measured | T-347 |
| T-391 | MF1 "trade R" vs "account R"; net R arithmetic | A | `TradeFile.jsx` `fmtTradeR` / `fmtAcctR` | |
| T-391 | MF2 trade R uses the stop recorded at entry | A | `personal_trades.py:1687` initial stop from `levels_at_entry` | |
| T-391 | MF3 keep MIA rule levels on unlinked trades | A | "MIA rule levels" in personal-v2 `model.js` and `PersonalTradesV2.jsx` | |
| T-391 | MF4 partial exits | A | `TradeFile.jsx:98-113` `partialExit` | |
| T-391 | MF5 15:15 and broker square-off; RMS charge in costs | P | T-406 exit source BROKER_SQUARE_OFF; RMS charge and critical TIME EXIT not verified | T-373 |
| T-391 | MF6/MF7 stop reached detail; chased fill cost | A | `TradeFile.jsx` `exitAfterStop`, fills table | |
| T-391 | MF8/MF9 calendar from `market_calendar.json`; charts on demand | A | `PerformanceV2.jsx:3,58` | |
| T-391 | MF10 night reconciliation against the tradebook | P | `JournalView.jsx` block exists, no backend endpoint | T-376 |
| T-391 | SF/missing: profit factor, losing streak, IV at entry, rule adherence | P | not individually verified | |
| T-392 | MF1-MF10 (OI walls with runner-up, bid/ask, one name per index, baselines, PCR window, expiry) | A | `eaa40a1`; v2 `ContextBand.jsx:79`, `teach.js` (runner-up, theta, unstable) | |
| T-392 | Missing: NIFTY FUT price, basis and VWAP | S | D-002: futures VWAP later | |
| T-393 | MF1/MF2 missing states (ADVISORY, PROVIDER, phases, PAUSED, EXPIRED, REPLAY); FROZEN scope | A | `tokens.json:301-388` v1.1 (`6894848`) | |
| T-393 | MF3/MF4 state-cue contrast, light down colour, blue with five meanings — in code | P | tokens fixed; chart-v2, session-v2, settings-v2, shell-v2 CSS still v1.0 values | T-416 (2 files only) |
| T-393 | MF5 hit areas 24/44 px, 11 px minimum text | P | `.why` `min-height:22px` in SessionV2, SettingsV2, MarketInsightV2 CSS | |
| T-393 | MF6 risk templates on the corrected T-400 basis | A | dashboard-v2 `model.js:222-249`; settings teaching | |
| T-393 | SF chart-series tokens, focus rules, density attributes | A | `tokens.json:260-283` chart block | |
| T-394 | MF1 complete phase model (EARLY, AUCTION, LAST HOUR from config) | A | shell-v2 `model.js:7-35` | |
| T-394 | MF2 honest Kite and data age; auction "frozen"; dev PC; source pill | A | shell-v2 `model.js:135-180` | |
| T-394 | MF3 critical alert while tab hidden; one sound | A | T-394.3 `7981386` | |
| T-394 | MF4 no page lost (Development, Insight original, Research lab) | A | shell-v2 `nav.js:26-38` | |
| T-394 | MF5 read-only pill from the server; `/kite-callback` PC-only | A | `read-only.js`; `web-access.mjs:148` | |
| T-394 | MF6 one readiness line in the strip ("Checks n/7") | N | not found in shell-v2 | |
| T-394 | MF7 skip link, More disclosure, button targets | A | `ShellV2.jsx:121,134` (sizes not measured) | |
| T-394 | MF8 teaching built for the shell | A | shell-v2 `teaching.js` | |
| T-394 | SF page title "Athena Market Intelligence" | N | `app/layout.jsx:6` unchanged | D-25 |
| T-394 | SF "NIFTY 13th w OCT" is not a Kite name | S | this is Kite's own display style, pinned by `test_kite_names.py` (O-9); the review's claim looks wrong | |
| T-394 | Command palette (T-394.5) and LAN link rewrite (T-394.6) | N | `ShellV2.jsx:6` "Not here yet" | T-414 |
| T-394 | Shell v2 is opt-in | P | `shell-v2/switch.js` default is the old shell | |
| T-395 | MF1 EARLY phase; honest pre-open gap and VIX | A | dashboard-v2 `schedule.js:181-233` | |
| T-395 | MF2 one place for readiness | A | `eaa40a1` (readiness owned by Session v2) | |
| T-395 | MF3 gap day: open marker, "from open", movers "vs open" | P | "from open" on indices; movers "vs open" shows UNAVAILABLE (`model.js:162`) | |
| T-395 | MF4 auction freeze covers every F&O stock | A | `model.js:182-186` | |
| T-395 | MF5 daily budget on the corrected basis, fails closed | A | `model.js:222-249` | |
| T-395 | MF6 data age from the quote time | A | `model.js:58` | |
| T-395 | MF7 teaching built for this page | A | dashboard-v2 `teaching.js` | |
| T-395 | SF event file's last-updated date | P | `model.js:310` "not provided by the endpoint" | |
| T-395 | Missing: GIFT Nifty statement, NIFTY FUT pre-open, previous-day high/low, results today | N | not found in dashboard-v2 | |
| T-396 | MF1-MF7 06:00 routine, automatic ban-list fetch, data health, Kite profile probe, risk source, restored rows, expiry facts | A | `f11abed`; session-v2 `model.js:15-343` | |
| T-396 | SF/missing: masked user ID, last night's batch result per job, alerts cap in one place | P | not verified, or UNAVAILABLE | |
| T-397 | MF1 server refuses credentials over the LAN on HTTP and HTTPS | A | `web-access.mjs:127-148` | |
| T-397 | MF2 request token never displayed or kept in the URL | A | `kite-callback/page.jsx`; `settings/page.jsx:719` `replaceState` | |
| T-397 | MF3 Kite expiry 06:00 next day; session that dies mid-day | A | settings-v2 `model.js:11-41` | |
| T-397 | MF4 redirect URL read from configuration | A | settings-v2 `server-config.js:12-40` | |
| T-397 | MF5 risk % change shows its effect | A | settings-v2 `model.js:313-361` | |
| T-397 | MF6/MF7 "override" vs "never" chips; risk rows and glossary on T-400 basis | A | settings-v2 `model.js:147-171`; `teaching.js:14-22` | |
| T-397 | SF key hint, probe cause, disconnect wording, new-key warning | A | `KiteSection.jsx:18-20`; `model.js:78-97` | |
| T-397 | Missing: masked Kite user ID | P | `KiteSection.jsx:124` says UNAVAILABLE (Athena does not report it) | |
| T-398 | MF1 trade lines from fills | A | archive DONE (fills from the trade journal); `3efc070` | |
| T-398 | MF2 freeze zone for index and CAS stocks; official close | A | `ChartV2View.jsx:249` | |
| T-398 | MF3 timeframes match Kite and the code | A | chart-v2 `model.js:147-153` uses `RANGE_TIMEFRAMES` | |
| T-398 | MF4 forming vs closed candle; quote-time age | P | client `splitForming`, closed-only indicators; T-414 still lists forming-candle/quote-age work | T-414 |
| T-398 | MF5 no index VWAP or volume; VWAP intraday only | P | index VWAP null (`chart_history_service.py:488`); server still computes VWAP on day candles | |
| T-398 | MF6/MF7 keyboard OHLCV readout; page-specific teaching | A | `ChartV2View.jsx:254` aria-live; chart-v2 `teaching.js` | |
| T-398 | SF Fin NIFTY, Refresh, phone lines, poll by timeframe | P | Fin NIFTY and Refresh back (`model.js:17`); phone and cadence not verified | |
| T-398 | Volume bar and candle contrast | P | `ChartV2.jsx:129` still uses v1.0 `#b0520f` | |
| T-399 | MF1/MF3 result panel claims costs and lots the daily engine cannot produce | N | `backtest_service.py` daily, yfinance fallback, no costs; no label in `ResearchWorkspace.jsx` | T-414 |
| T-399 | MF2 out-of-sample shown separately; embargo | P | open tickets for embargoed split and certification | T-368, T-297 |
| T-399 | MF4 option-evidence labels in the gate view | N | research lab v2 not built | T-414 |
| T-399 | MF5/MF7 demo arithmetic; teaching built for the page | A | design `6894848` | |
| T-399 | MF6 LAN denial of backtest run and knowledge sync | N | not in `LAN_DENIED_ROUTES` (`web-access.mjs:134-145`) | T-414 |
| T-399 | SF trial count/FDR, data source, sync states, pagination, form-border contrast | N | not built | T-414 |
| T-401 | MF1 holdings quantity missing T1 and pledged | N | `holdings_sync_service.py:109` keeps `quantity` only | T-414 |
| T-401 | MF2 day change defaults to 0 | N | `holdings_sync_service.py:117-121`; `zerodha_service.py:166-171` `or 0` | |
| T-401 | MF3 honest age; auction and expired-token states | N | portfolio v2 not built | T-414 |
| T-401 | MF4 rupee figures on a plain-HTTP phone | N | no user decision recorded | |
| T-401 | MF5/MF6 teaching; nothing dropped from the canvas | A | design `6894848` | |
| T-401 | SF sector source, `toFixed` amounts, account nickname, phone GET triggers a Kite sync | N | not built | |
| T-402 | MF1 list not in publication-time order | N | `market_feed.py:470,862` sort by `rankScore` | T-414 |
| T-402 | MF2 "India context (editorial)" is a keyword rule | N | `news_context.py:17`; v1 page shows it unlabelled (`news/page.jsx:177,207`) | |
| T-402 | MF3/MF6 news must not create event flags; teaching | A | design `6894848` | |
| T-402 | MF4 "YOUR SYMBOLS" is a name match, needs UNAVAILABLE | N | not built | |
| T-402 | MF5 publisher vs feed; honest feed and outlet counts | N | not built | |
| T-402 | MF7 phone rows open nothing | P | drawn in the canvas, not built | |
| T-402 | SF `_connect_db` bypasses the shared `connect_db()` | N | `market_feed.py:237-238` `sqlite3.connect` | |
| T-402 | SF STALE state, 30-day window, hide Refresh on LAN, virtualised list | N | not built | |
| T-403 | MF1/MF4 complete route mapping; batch schedule from `batches.yaml` | P | drawn in the canvas; pages not rebuilt | |
| T-403 | MF2 `/api/audit` and `/api/ledger-maintenance` mean something else | P | pages redirect to `/settings`; endpoints and unused client functions remain | T-370 |
| T-403 | MF3 LAN denial (ledger repair, performance batch, ban-list load) on HTTPS; append-only repair log | N | not in `LAN_DENIED_ROUTES`; UX-design reviews route already refuses LAN | |
| T-403 | MF5 teaching on each page | A | design `6894848` | |
| T-403 | MF6 Development handoff branch and freeze | N | `DevelopmentBoard.jsx:37` "D:\Projects\MarketMind… branch develop… 09:00-15:35" | (T-299 may remove the page) |
| T-403 | SF chat `?symbol=` kept; Approve confirmation; chat LAN dead end | P | symbol kept, confirm kept (`UxDesignReview.jsx:103`); LAN dead end remains | |
| T-404 | MF1 never a silent cloud send; real provider order; switch announced | N | `runner.py:365` `_cloud_chain` emits no stage event; no provider-order strip | |
| T-404 | MF2 evidence preview before a cloud send | P | "Evidence sent" kept in Requests; no preview | |
| T-404 | MF3 fixed answer header with model, provider, data quality | S | user 8 Oct ~22:30: "AI" chip only, model kept in Requests log (`c28a72b`) | |
| T-404 | MF4 streaming is announced token by token | N | `Chat.tsx:157` `role=log aria-live` wraps the whole conversation | |
| T-404 | MF5 MIA must serve the phone page | N | `lib/aiad.js:8-12` builds `http://<lan-host>:3100` | |
| T-404 | MF6/MF7 teaching; nothing dropped | A | design `6894848` (no rebuild, so nothing dropped in code) | |
| T-404 | MF8 GPU, model-load and shadow-run state | N | not built | |
| T-404 | SF "validated runs" wording, port 3000 vs 3100, Repository Apply during the freeze | N | `History.tsx:102`; `package.json:7,9`; Apply protection is in an open ticket | T-367 (Apply part) |

### 05-trading-domain, 06-trade-analysis, market-expert-panel, 18/21 market-expert

Counts: ADDRESSED 33 / PARTLY 22 / NOT ADDRESSED 30 / SUPERSEDED-DECIDED 11 (96 findings; some rows group several).

Proposal to ticket mapping: N1 -> T-460; N2 -> T-456; N4 -> done in e6bc1a0 (DECISIONS.md D-001/R-100), board D-rows flipped here; N12 -> T-457; N5 + N6 -> T-494; N7 -> T-495 (+ T-483 calendar data); N8 -> T-493; N9 + N10 -> T-496; N11 -> T-497.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| 05 | C1 Show the no-skill baseline and the break-even rate after costs beside every T1 rate | ADDRESSED | T-293 (d272289), baseline helper and report blocks; bulk-accepted 9 Oct | — |
| 05 | C2 / §3 No limit stop or TIGHTEN; an oversized position says skip or "lots that fit" | ADDRESSED | T-271. `personal_trades.py` RETIRED_EVENT_TYPES; `OVER_BUDGET "over 1R: N lots fit"` | — |
| 05 | C3 / §1 Test the signal on the underlying first; pick the vehicle by cost in R | NOT ADDRESSED | Every intraday family is still option buying. Blocked on data (T-211) | T-294, D-19 (open ticket) |
| 05 | §1 / T-320 Offer a cash vehicle when lots = 0 | NOT ADDRESSED | grep finds no cash-vehicle code; the T-320 row was closed without it | D-19 (open) |
| 05 | C4a A live quote is mandatory; liquidity checks block approval | ADDRESSED | T-278 (Insight quote, NO_QUOTE blocks); T-362: no usable live quote means never approvable | — |
| 05 | C4b Spread ≤ 10 % of rupee risk; calibrated volume/OI floors | PARTLY | Only a 2 %-of-premium spread check. The `nifty_weekly` block is `enabled: false`. No R-based spread check | new N9 |
| 05 | C5 / §4 One exit policy per family; no "book part" on one lot | PARTLY | Personal verdict fixed (TARGET_REACHED_SINGLE_LOT). Labeller `t1_or_stop` and lifecycle ratchet still differ. `messages.py:225` "book a partial lot" | T-294 (open); new N2 |
| 05 | C6 / D-18 Replace the Liquide-derived 0.28/0.44 ATR levels | NOT ADDRESSED | `ideas.yaml:86-87` unchanged | T-294, T-347, D-18 (open) |
| 05 | C7 Fail-closed event-risk gate | SUPERSEDED/DECIDED | R-100 (user, 6 Oct): event days are annotated, never blocked; T-296 closed on that basis | — |
| 05 | C7 / §7 Event annotation actually filled in; VIX level, percentile and 1-day change on every card | PARTLY | `option_guide.py` reads `event_calendar.yaml`, which has `events: []`. `market_events` is not wired into ideas. No VIX 1-day change | new N7 |
| 05 | C8 / §10 ≥200 trades, ≥40 sessions, t≥3, trial ledger, embargo, rename PROVEN | NOT ADDRESSED | `validation.yaml development_trades: 30`; `strategies.yaml` has 21 PROVEN. User approved D-16 on 8 Oct | T-297, T-368 (open) |
| 05 | C9 Point-in-time universe, contract-true lots, report in R | PARTLY | `lot_size_basis` is recorded per trade; there is no dated lot table or point-in-time universe | T-297, T-294 (open) |
| 05 | C10 / §2 Capital base, weekly/monthly brakes, personal count/cooldown/daily-loss shown as information | PARTLY | T-400: capital from Kite, day budget, count info (6ef5b33). Weekly/monthly brakes appear nowhere (grep finds none) | D-20 (open) |
| 05 | §2 Warn when per-trade risk is above 1 % of capital | ADDRESSED | T-400 shows the recommended 0.5–1 %. The user chose 2 % on 8 Oct ~23:15 | — |
| 05 | C11 / §11.1 Alert tiers, limit advice once, ≤10 interrupts | ADDRESSED | T-273 (verified live, max 5 per hour); T-322; tiers in `alerts.yaml` | — |
| 05 | C12a Costs: equity NSE charge 0.00307 %, futures block | ADDRESSED | c2a4309, d955241; `costs.yaml:84, 107-114` | — |
| 05 | C12b Measured slippage per liquidity bucket, 90th-percentile stress | NOT ADDRESSED | `fallback_pct_of_premium_per_side: 0.5` is UNCALIBRATED, stress is still ×2. T-295 was closed without this part | new N9 |
| 05 | C13 Index minimum 3 days to expiry, stock options none from E−4, one DTE source | NOT ADDRESSED | `ideas.yaml index_min_days_to_expiry: 2`; `risk.yaml min_days_to_expiry: 1` (two keys) | D-22, T-294 (open); new N12 |
| 05 | C14 Replace `option_bias` (EMA9 + MACD) with S1; time-of-day relative volume; ablation | NOT ADDRESSED | `options.py:56` is unchanged | T-294 (open) |
| 05 | C15 Trailing stays experimental; test an underlying-based trail | NOT ADDRESSED | `exits.trailing.mode: apply` is unchanged | T-294 (open) |
| 05 | C16 / §12 Notifier limited to the owner; legal and terms checks | NOT ADDRESSED | `telegram_bot/api.py` sends to any `TELEGRAM_CHAT_ID`; forwarding is OFF | T-298, T-367, D-29 (open) |
| 05 | §3.3 Option exit on the underlying invalidation close, premium stop as backstop | NOT ADDRESSED | `exits.underlying_invalidation.enabled: false` | T-373 (open) |
| 05 | §3.5 Backtest stop fills at min(stop, next open) | ADDRESSED | `replay_lab/outcomes.py:156` | — |
| 05 | §4 Gate based on expectancy per cell, not a fixed 1.5 R:R | PARTLY | `rr_basis: t2`; R:R is display-only (T-362). No expectancy gate | T-347 (open) |
| 05 | §4.5 Equity flash R:R 0.5 (needs >67–79 % hit rate): redesign or hold | NOT ADDRESSED | `ideas.yaml:29-31` still 0.75 / 1.5 ATR | new N10 |
| 05 | §8 Early warning when a stock nears the MWPL ban | NOT ADDRESSED | No code found | new N9 |
| 05 | §10.6–10.7 MODELLED layer may only HOLD; decay monitor; daily IV from bhavcopy | NOT ADDRESSED | `risk.yaml:122` OPTION decides on `MODELLED\|5minute`; no decay monitor | new N11 |
| 05 | §11.2 Pre-trade checklist on the approval card | PARTLY | `coach.js` has R:R with break-even, stop vs 1R and last entry; the event line is empty | new N7 |
| 05 | §11.3–5 Journal record, fixed failure vocabulary, weekly review | PARTLY | `session_outcomes` failure_code = exit event type; personal analytics has week/month. No process fields or fixed vocabulary | new N5 |
| 05 | §12 Count overrides, show them and review each | NOT ADDRESSED | Override reason is stored, but no count or review in the summary (grep) | new N5 |
| 05 | §12 No "proven"/accuracy claims; conditional wording | PARTLY | T-363 wording done, R-087 active; the PROVEN label remains | T-297 (open) |
| 05 | §14 Daily metric set | PARTLY | T-236 / T-293 / analytics give drawdown and streaks. Missing: would-have of BLOCKED/HELD, modelled-vs-real error, exit efficiency | new N11, N5 |
| 06 | F1 Late idea alerts (8–22 min) | ADDRESSED | T-267: fast pass 5 s after each 1-minute close; T-361 adds the price at alert | — |
| 06 | F2 Personal P&L from Kite day average | PARTLY | Fills basis T-270 / T-400 / T-405..407 is done. Comparison with the Console tradebook is still open | T-376 (open ticket) |
| 06 | F3–F5 Wrong-basis alerts, lagging price, stops moved away | ADDRESSED | T-270 (STOP_HIT cannot silence checks, stops never move away); T-421 (df4b0e1) ticks | — |
| 06 | F6 Idea records rewritten; expiry notice after activation | ADDRESSED | T-266 (re-entry is a new leg, no expiry after activation); T-361 closed bars only | — |
| 06 | F7 No index guidance | ADDRESSED | T-409 / T-415 / T-422: NIFTY market-context card and staged index ideas (a different mechanism from the proposed plan-level events) | — |
| 06 | F8 LIMIT_STOP_ADVISED is noise | ADDRESSED | T-271; the event type is retired | — |
| 06 | F9 Outcomes not computable at the close | ADDRESSED | T-267 bar archive; `gates_json.risk_gate_at_entry` stored; T-236 panel | — |
| 06 | W1 R:R about 0.7 by construction | NOT ADDRESSED | Levels unchanged; user decides 15 Oct | T-294, T-347, D-18 (open) |
| 06 | W2 One lot risks about 2× the limit | PARTLY | T-400 shows lots that fit or skip; strikes are not chosen to fit | D-20, T-294 (open) |
| 06 | W3–W5 Exit management gives winners back; no time-of-day/range filter; no no-progress exit | NOT ADDRESSED | Replay waits for 20 sessions | T-294 (open) |
| 06 | W6 Keep the "premium must trade through" trigger | ADDRESSED | Kept; T-361 closed bars | — |
| 06 | (iii) / §4.5 Over-trading and process indicators | PARTLY | Analytics has revenge, overtrading, oversizing, late-day and give-back (6ef5b33). No trade-number-of-day breakdown, no adds-above-average | new N1 |
| 06 | §6 Session-outcomes panel and missing fields | PARTLY | T-236 Table 1 built. Missing: price/bid/ask at alert, market_json, `first_shown_at`, index_plan_events, `personal_verdict_log`, `acted_at`, `personal_day_state` | new N5 |
| Panel | Q1.1–1.2 Intraday only, 15:15 outcome labels, carry rule shadow-only | SUPERSEDED/DECIDED | User 8 Oct 17:45: carry allowed (DECISION-LEDGER note); T-373 dropped the 15:15 labels | — |
| Panel | Q1.3 Ledger should say equity ideas are POSITIONAL | PARTLY | Code says so (`ideas.yaml:28`, `lifecycle.py:16`). `docs/DECISIONS.md` D-001 row still says "intraday only" | new N4 |
| Panel | Q1.4 Card wording on carry | SUPERSEDED/DECIDED | 06862fd: gap/weekend risk on carried ideas; `nifty_context` 15:15 notice | — |
| Panel | Q1 measure: counterfactual carry, gap-through-stop rate, carried results reported separately | NOT ADDRESSED | No carried split in `session_outcomes`; `horizon_sessions: 2` mixes intraday and overnight | new N6 |
| Panel | Q2.1 Recommend 1 % risk | SUPERSEDED/DECIDED | User chose 2 % on 8 Oct ~23:15 (6ef5b33) | — |
| Panel | Q2.2 Daily budget in R and %, realised plus open risk | ADDRESSED | T-400; `daily_budget.py daily_budget_pct_of_base`; 3R kept | — |
| Panel | Q2.3 Trade-count chip, cooldown note | SUPERSEDED/DECIDED | Count shown as information from the 10th trade (6ef5b33); `guardrails enabled: false` (D-006 default) | — |
| Panel | Q2.4 Header strip, one daily critical, chips, 15:15 notice, costs in R | PARTLY | DAILY_BUDGET_USED, PLAN_EXIT_REACHED, late-entry and OVER_BUDGET chips exist. Costs in R in the summary not found | new N5 |
| Panel | Q2 measure: expectancy by trade sequence, after a loss | PARTLY | `analytics.py` dimensions lack trade number of the day | new N1 |
| Panel | Q3 CONVERTED → close at the stop, optional separate idea | ADDRESSED | 2bda3b3, 12e941f; `convert_on_flash_stop: false`. Old CONVERTED text is dead code in `messages.py:232-243` | T-370 (open, dead code) |
| Panel | Q3 measure: follow-up vs independent short-term ideas | NOT ADDRESSED | Follow-up switch is off; nothing to measure until it is enabled | — (defer) |
| Panel | Q4.1, Q4.4, Q4.5 Ranked list, 15:45 summary by tier, gate-failed listed but silent | ADDRESSED | 06862fd (top-ranked sound, Today's summary); 2048dfd (kept-out list) | — |
| Panel | Q4.2 Group correlated alerts across contracts and index direction | PARTLY | `alerts.yaml grouping` folds only the same symbol + type within 300 s | new N8 |
| Panel | Q4.3 Cost and break-even on each alert | NOT ADDRESSED | Not on cards | T-373 (open) |
| Panel | U-Q4a/b Top-tier sound; quiet after 14:45 and at the open | ADDRESSED | `alerts.yaml`: `new_idea_sound: top_ranked`, `until 14:45`, `opening_quiet` | — |
| Panel | §1 / §3.6 Personal trades must state its count basis (32 vs 33) | NOT ADDRESSED | v1 KPI strip still ambiguous | T-417 (open) |
| 18 | D-01 Kite renewal | NOT ADDRESSED | User decision pending | D-01 |
| 18 | D-02 Change freeze | PARTLY | Built (T-274, PROCESS.md); formal confirmation pending | D-02 |
| 18 | D-03 / D-04 Empty queue, gate design | PARTLY | Index plan is information-only (T-269, T-409); the rest is pending | D-03, D-04 |
| 18 | D-05, D-08, D-09, D-12, D-13, D-14 | NOT ADDRESSED | Pending user decisions | D-05, D-08, D-09, D-12, D-13, D-14 |
| 18 | D-06 Session-end exit for intraday options | PARTLY | PLAN_EXIT alerts at 15:15; carry is allowed; cut-off not decided | D-06 |
| 18 | D-07 Ban-list source | ADDRESSED | T-411 browser UA, T-424 previous-day fallback (d955241); board row is stale | (D-07 row stale) |
| 18 | D-10 / index only first: stock ideas as paper record | SUPERSEDED/DECIDED | R-100: NIFTY first, stocks on paper; 9 Oct: no stock idea count cap | D-10 |
| 18 | D-16 Stricter certification | NOT ADDRESSED | User approved 8 Oct; not built | T-297 (open) |
| 18 | D-17 S6 stays disabled | ADDRESSED | `strategies.yaml:100` status DISABLED | D-17 |
| 18 | D-18 / D-19 / D-22 and trailing/partials replay | NOT ADDRESSED | Replay waits for data | T-294 (open) |
| 18 | D-24 Alert tiers and budget | ADDRESSED | T-273 verified live; T-322 | (D-24 row stale) |
| 18 | FT-53 No idea on the 15:30 bar | NOT ADDRESSED | In the defect batch | T-292 (open) |
| 18 | Second independent live source | SUPERSEDED/DECIDED | User U2, 8 Oct ~18:20: Kite is the single stated source | — |
| 18 | picks `enforce_min_rr` stays false | ADDRESSED | `picks.yaml:31` | — |
| 18 | Backtest gate stays shadow | ADDRESSED | Decided and in config | — |
| 18 | Sizing rows: 2 % vs ₹1,500, ₹2,500/day, 5 trades, end the day after 2 stops | SUPERSEDED/DECIDED | T-400 (3R from capital), R-100 (no stop-the-day), 6ef5b33 (advisory count from 10) | — |
| 18 | Keep the 15-minute opening no-trade window | ADDRESSED | `risk.yaml opening_session_no_trade_minutes: 15` | — |
| 18 | Note 1: never shrink a stop to fit the budget | ADDRESSED | R-083, T-271 | — |
| 18 | B Coach content | ADDRESSED | `coach.js`, teaching layers (T-340 → v2) | — |
| 18 | C Fact check (lots, expiry, IPFT, 0.00307 incl. delivery, futures) | ADDRESSED | c2a4309, T-377, d955241 | — |
| 18 | D Questions 1–7 to the user | SUPERSEDED/DECIDED | Answered in R-100 (6 Oct) | — |
| 21 | R2.1 T-345 volume/OI compared in units | ADDRESSED | c2a4309; NIFTY-specific limits deliberately disabled until 20 sessions | (N9 for calibration) |
| 21 | R2.2 R:R gate on T2 or blended; show T1/T2/T3 | ADDRESSED | c2a4309: `risk.yaml rr_basis: t2` | — |
| 21 | R2.3 IPFT, 0.00307, futures block, batch the edits and run `backtest_run` | ADDRESSED | c2a4309, d955241 | — |
| 21 | R2.4 Daily ₹2,500 vs ₹3,000 | SUPERSEDED/DECIDED | T-400 daily budget 3R | — |
| 21 | R2.5 First-week watch list and 8-field journal | PARTLY | T-236 / T-391 / analytics; no "rule followed" or lesson field | new N5 |

### 07-product-pmo, 15-board-hygiene, user-direction review, 19-next-session-plan

Counts: ADDRESSED 34 / PARTLY 27 / NOT ADDRESSED 15 / SUPERSEDED-DECIDED 7 (83 findings; some rows group several).

Proposal to ticket mapping: N1 study export -> T-476; N2 Kite routes -> T-477; N3 .env -> T-478; N4 icons -> T-479; N5 manifest -> T-480; N6 requirements table -> T-505; N7 WIP -> T-481; N8 run doc -> T-482; N9 calendar -> T-483; N10 leading metrics -> T-484; N11 exceptions -> T-491; N12 release tooling -> T-504; N13 preview write block + N14 secret scan -> T-490; N15 docs/process -> T-448 + T-505; N16 trust + N17 levels -> T-504; N18 second Insight + N19 vasun -> T-506 (D-34); N20 -> T-505 / T-370.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| PMO 0.1, 1.4 | The product is a session monitor plus evidence recorder; non-goals (no orders, SHADOW mode, no forwarding) | ADDRESSED | Safety table in DECISIONS.md; `risk.yaml:133` mode SHADOW; R-098 observe-only | — |
| PMO 0.2, item 17, 7#1, L5 | Evidence loop: all batch jobs succeed for the same session; SUCCESS with no output counts as FAILED | ADDRESSED | T-268 DONE (bulk); 8 Oct report shows all 11 jobs SUCCESS for 7 Oct | — |
| PMO L6, item 18, G1-G6 | At least 95% of ideas labelled; 20 labelled sessions before R3 | PARTLY | 8 Oct scoreboard n=0 (0 entered ideas); no labelled-session counter anywhere | T-211 (open, blocked) |
| PMO L7, item 24, 7#29 (**new defect**) | The evening study must cover that day's session | PARTLY | Auto-publish works (6004c1e), but the 8 Oct study used the 02:03 export: 0 recorder rows, 0 archive files, no provenance | — |
| PMO 1.3 L1-L12, 5.3, D14 | Leading metrics in the evening report and a one-screen status | PARTLY | Report lacks deploys during the freeze (L2), snapshot minutes (L4), L12, and any target table | T-299 (status screen only) |
| PMO L3, items 1/43, 7#3 | Zero unhandled server exceptions | NOT ADDRESSED | 8 Oct: 14 Orchestrator "RuntimeError: No response returned"; 2 insight-data JSONDecodeError | none (T-292 covers FT ids only) |
| PMO item 2, L8, 7#8 | Approval queue holds ideas only, in a stable order | ADDRESSED | T-389 desk v2 accepted 8 Oct; T-229 superseded; T-423 | — |
| PMO item 3, L10, 7#11 | Personal-trade alert noise: one alert per state change | ADDRESSED | T-271 removed TIGHTEN and limit alerts; T-273 live peak of 5 interrupts | — |
| PMO items 4/12, 7#17, R2 | One session screen with active trades on top | ADDRESSED | T-389 desk v2, T-394 shell v2, T-390 design approval | — |
| PMO item 5, L9, 7#4 | Lifecycle correctness: no expiry before activation; every outcome has an ACTIVATED event | ADDRESSED | T-266, T-361 DONE (bulk) | — |
| PMO item 7 | Store the risk-gate verdict with the idea | ADDRESSED | T-263 atomic approval stores both verdicts (757c173) | — |
| PMO item 8, 7#19/22 | Backtest gate stays in shadow; no enforce | ADDRESSED | `risk.yaml:105` mode: shadow; `allow_override: false` | — |
| PMO item 9, 7#10 | Index plan information-only, contracts named | ADDRESSED | T-269 DONE; `risk.yaml` `index_plan: info_only` | — |
| PMO item 10 | Two decision engines is one too many | DECIDED | You, 8 Oct ~18:20: NIFTY engine became a read-only context card (T-409, 06862fd) | — |
| PMO item 6, 7#30, D11 | Stock ideas out of the queue (paper record only) | DECIDED (the other way) | fbead9b (9 Oct): no stock cap, stays in the lane; contradicts R-100(2) "stocks as paper record" | D-10 |
| PMO item 11, D7, 7#20 | Time or session-end exit | DECIDED | You, 8 Oct: carry allowed, nothing force-closed (DECISION-LEDGER notes 17:45 and 18:20) | D-06, T-373 |
| PMO items 15-16, L4 | Snapshot recorder and archive; per-minute completeness reported | PARTLY | Recorder and archive DONE (bulk); L4 minute count not in report | T-429 |
| PMO item 19, D8 | Ban list loads unattended, or the day shows BLOCKED | ADDRESSED | 0ad0325 browser user-agent; f11abed; d955241 previous-day fallback (T-424) | — |
| PMO items 20/25, 7#2, D10 | Archive before pruning; daily journal goes into the session archive | ADDRESSED | T-264/T-265; `logging.yaml` archive "kept indefinitely"; bundle includes journal units; mirror | — |
| PMO item 21, L11, 7#5 | Fault drills on the live machine | ADDRESSED | T-275 DONE (bulk); `coldstart_drill.sh`; Run-Fault-Drills | — |
| PMO item 23, 7#7 | Update and Repair refuse during the freeze; morning go/no-go | ADDRESSED | T-274 DONE 8 Oct; `go-no-go.sh`; `ops.conf` 08:15-15:45 | — |
| PMO 3.3, D2 | Freeze from 20:00 the evening before to 15:45 | DECIDED | You, 8 Oct (012bdb4): freeze 08:15-15:45 only, release window 15:45-08:15; hotfix trial (PROCESS §5a) | D-02 |
| PMO item 29, 7#18 | Phone access off until R1 exits | DECIDED | You enabled read-only LAN access (T-380; T-231 accepted) | D-27 |
| PMO item 32, 7#24 | Remove the second Insight copy (:4174) and its compare timer | NOT ADDRESSED | T-145 dropped 6 Oct, but `mia-insight-reference` and `mia-insight-compare` are still installed and started on 8 Oct | — |
| PMO items 33/35, 7#23/26 | Freeze the data-source selector; drop chips and CSS cleanup | ADDRESSED | T-192, T-143, T-018, T-072 DROPPED (archive) | — |
| PMO items 36-41 | Trim navigation; frozen pages under More | ADDRESSED | T-394 shell v2 (Trade / Market / More); 70cc883 | — |
| PMO item 45 | System links page becomes one health strip | PARTLY | Shell status strip exists; `app/system` page still present | — |
| PMO items 46-47, 7#14 | Remove the Development page and dead routes | PARTLY | 70cc883 removed `/fno`, `/signals`, `/analysis`; `development`, `audit`, `chat`, `ledger-maintenance`, `login` remain | T-299 |
| PMO item 48 | Merge the manual journal into Personal trades | ADDRESSED | 4ef74de (T-385); `TradeJournal.jsx` deletion still uncommitted | — |
| PMO item 49, 7#31 | Audit and remove dead Athena AI-era services | PARTLY | Deletions exist only as uncommitted changes in the working tree | T-370, T-299 |
| PMO item 50, 7#6/27, D13 | Fix the AIAD crash loop; freeze AIAD | ADDRESSED / SUPERSEDED | T-291 DONE; freeze overtaken by AI work you asked for (T-420, e5a9227, 1bafde2) | D-12 |
| PMO items 55-56, 7#21 | Research code frozen until 20 labelled sessions | ADDRESSED | T-211 and T-294 BLOCKED on data | T-211, T-294 |
| PMO item 57 | `promote.py` has no once-only holdout ledger | PARTLY | Trial ledger is in T-297 (approved 8 Oct, TODO) | T-297 |
| PMO 2.7 | Housekeeping: stray patches, migration scripts, merge MONDAY_RUNBOOK | PARTLY | Patches deleted (uncommitted); `migrate-*`, `rollback-legacy-mia.sh`, `MONDAY_RUNBOOK.md` still tracked | T-370 (partly) |
| PMO 3.3 DoR | Every ticket has an R-id, sign-offs and a rollback note | PARTLY | PROCESS §1 written; rows T-416..T-430 have no R-id or sign-off | — |
| PMO 3.3 DoD | Replayed-session soak before a release | NOT ADDRESSED | `release-gate.sh` runs only the test suites | — |
| PMO 3.3 cadence | One release a day; known-good tag after a clean session | PARTLY / SUPERSEDED | You, 8 Oct: promote after a feature or 10 commits (2d4a276); no known-good tag since 5 Oct | — |
| PMO 3.3, 7 WIP | At most 2 IN PROGRESS and 5 awaiting you | PARTLY | Rule in PROCESS §7; no tool checks it | — |
| PMO 3.3 intake | Intake list, triage twice a week, close untriaged reviews | NOT ADDRESSED | No Intake section; the reviews folder acts as a backlog | — |
| PMO 4 | Roles, RACI, list of things agents never do | ADDRESSED | PROCESS §8-9 (role holders not recorded) | D-13 |
| PMO D9 | Independent review | PARTLY | Codex builds and Claude reviews (you, 9 Oct, 305b675); not recorded as a decision | D-08 |
| PMO 5.1-5.2 | Board as Now / Next / Later, rows of 200 characters or less, archive | PARTLY | DONE rows archived (6bb9323, 1bccd57); rows still hundreds of characters | T-299 |
| PMO 6.4, D3 | One PR with a cut line | SUPERSEDED | Bulk acceptance; releases go through develop and main (cc0855f) | — |
| PMO 6 R1(b) | Reconstruct any minute of a session from the archive | PARTLY | Bundles and `session verify` exist; replay reproduction still open | T-368 |
| PMO 7#16 | Kite secret hygiene | PARTLY | T-147 and T-083 DONE (bulk); secret rotation pending | T-113, T-430 |
| PMO 7#12/13/25 | Trade analysis, outcomes panel, stock contract facts | ADDRESSED | T-235, T-236, T-191 DONE (bulk) | T-430 (check) |
| PMO 1.3 rule, R-087 | No figure quoted without sample size and baseline | ADDRESSED | T-293; reports withhold rates below the minimum n | — |
| PMO 7#28 | T-016, T-119, T-199 moved to Later | ADDRESSED | Archive rows superseded or dropped | — |
| BH 1 | Archive Tier A and Tier B rows | ADDRESSED | 6bb9323 | — |
| BH 1 | Dangling references (R-062/063/064/092; R-061 points to T-109, which exists nowhere) | NOT ADDRESSED | Requirements table unchanged | — |
| BH 2 | Stale IN PROGRESS children, summary drift, DONE rows outside the Done section | ADDRESSED | 1bccd57; status block (31 rows) matches the rows | — |
| BH 2 | DONE without your acceptance (R-086) | ADDRESSED | Bulk acceptance of 110 rows | — |
| BH 3 | Umbrella rows duplicating their children | ADDRESSED | T-250..T-256 SUPERSEDED (archive) | — |
| BH 4 | Reviewer names and self-review; T-113 reviewer "—" | PARTLY | Codex rows reviewed by Claude; Claude rows still "Claude review agent"; no review-file cell | — |
| BH 4-5 | Requirement statuses stale; R-062, R-070, R-089 should close | NOT ADDRESSED | Worse now: R-071..R-099 mostly TODO / IN PROGRESS with every ticket DONE or SUPERSEDED | — |
| UD-1 | Stop vasun's account from starting WSL; retire its copy | NOT ADDRESSED | No check script, no ticket, no commit | — |
| UD-2 | LAN-safe links | PARTLY | adf5145 plus guard in `lan-links.test.jsx`; four Kite `route.js` files still default to `http://localhost:8000` | — |
| UD-3 | CalVer tags, version shown in the app, a release note per version | NOT ADDRESSED | Only 2 tags (5 Oct); `docs/releases` has one file | — |
| UD-4 | Separate push from deploy; decide the hotfix lane on 15 Oct | PARTLY | 12df570, 92b76b8 standing push authority; CLAUDE.md still says freeze 08:30 and that develop runs the full gate; no ticket for the 15 Oct decision | — |
| UD-5 | Fewer icons, remove duplicate Phone icons; Docker declined | PARTLY | 22 `.cmd` files at the root, Phone pair still there; Docker decision not recorded | — |
| UD-6 | Home-screen web app manifest | NOT ADDRESSED | No manifest in the client | — |
| UD-7a | Ignore `.env*` at the root; secret scan in the release gate | NOT ADDRESSED | Neither in `.gitignore` nor in `release-gate.sh` | — |
| UD-7b, 15 | Cleanup batch 1, removed-code register | PARTLY | You chose an archive folder (T-370 note); uncommitted `archive/removed-code/`; the 11 dead scripts still tracked | T-370 |
| UD-8 | Board reset and acceptance pass | PARTLY | Archive and acceptance done; three epics and the `board_summary.py --check` WIP warning not built | — |
| UD-9 | `docs/RUN-AND-DEBUG.md` plus a gate test | NOT ADDRESSED | File does not exist | — |
| UD-10 | Trust page, source tag on every number, daily "shown = Kite" check | NOT ADDRESSED | Nothing found (prerequisites T-363 and T-365 are DONE) | — |
| UD-11 | Learning / Experienced explanation levels with one reviewed content file | PARTLY | One plain-language layer only (1e24f63, 42b4489); no level switch, no sourced content file | — |
| UD-12 | Safe UI development on the live laptop | PARTLY | `next dev` on :3017 against the live servers (0556dc5) with **no write block** | — |
| UD-13 | Specialist-review rule in CLAUDE.md, Review column, gate check on config commits | NOT ADDRESSED | Rule exists only in memory | — |
| UD-14 | Release train (tagged, soaked, blocked while acceptance queue > 5) | PARTLY / SUPERSEDED | 2d4a276 promote rule; no tag, soak or queue check | — |
| NSP 0 | First live-session steps | ADDRESSED | Sessions of 6-8 Oct ran; studies for 7 and 8 Oct exist | — |
| NSP 1 | Calibrate nothing from one day; rule changes via the advisor and replay | ADDRESSED | Process followed (expert panels) | T-347 |
| NSP 1 | Refresh costs and rebuild the backtest cache | ADDRESSED | T-295 (c2a4309, d955241) | — |
| NSP 2.1 | VIX recorder; a different entry hypothesis | PARTLY | VIX recorder a0aed88; hypothesis waits on data | T-294 |
| NSP 2.2 | T-336 leftovers | ADDRESSED | Scanner and holiday timers fixed (a0aed88); UI committee overtaken by the v2 pages | — |
| NSP 2.3 | 1R from Kite funds | ADDRESSED | T-400 | — |
| NSP 2.4 | `event_calendar.yaml` filled with real dates | NOT ADDRESSED | `events: []` (ships empty) | — |
| NSP 2.5-2.6 | Backfill; liquidity-ranked universe; filters off | ADDRESSED | T-302, T-306, T-303 | — |
| NSP 2.7 | UI leftovers (light theme, Desk rebuild) | PARTLY | Light-theme tokens still open; Desk rebuild overtaken by desk v2 | T-416 |
| NSP 2.8 | Turn the host guard on | NOT ADDRESSED | `web_guard.py` defaults to off | T-367, T-388 |
| NSP 2.9 | Disk guard in the drill; engine database in the export | ADDRESSED | `coldstart_drill.sh:120`; `session_transfer.py:131` | — |
| NSP 2.10 | Acceptance pass; archive Tier B | ADDRESSED | cc0855f, 6bb9323 | — |
| NSP 3 | Fixed limits Rs 1,500 / 2,500 / 5 trades; old release flow | SUPERSEDED | T-400 and D-006 (8 Oct); 92b76b8 and 2372422 dev gate | — |

### Committee reviews 11a/b/c, 13 ticket reviews, 14-committee-*, 20-committee2-*, 20-content-open-questions, 2026-10-07 desk trader review

Counts: ADDRESSED 54 / PARTLY 7 / NOT ADDRESSED 28 / SUPERSEDED-DECIDED 16 (105 findings; some rows group several).

Proposal to ticket mapping: 1 loopback guard -> T-434 (IN PROGRESS); 2 freeze window -> T-454; 3 timer comments -> T-447; 4 innerHTML + 9 early-exit label -> T-455; 5 Bollinger + 8 index points -> T-456; 6 test hygiene -> T-457; 7 market_events cap -> T-450; 10 OPERATIONS notes -> T-448; 11 frame fallback -> T-469; 12 15:30 literals -> T-492; 13 tier policy + 14 early-exit underlying -> T-502; 15 exit fills -> T-433 (IN PROGRESS) + T-368; 16 replay leftovers -> T-368 (via T-505); 17 portfolio store + 18 news tagging -> T-503; 19 Numba -> T-497.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| 11a | F6-01..F6-10 (strip/VIX, TEST pill, Kite dot, tooltips, telemetry batching, apiKey) | ADDRESSED | 5142cac, f6950ee, 17a90b0; `lib/telemetry.js`, `card-guide.js`, committee-ui.test.js | |
| 11a | F6-03 Athena 5-min Kite status cache | DECIDED (won't fix) | Lag of 5 min at most; /health and the System dot are correct | |
| 11a | F6-07 / F7-13 browser checks (heatmap fit at 1366, background tab) | SUPERSEDED | Dashboard v2 T-395 and the v2 pages, accepted on the live machine 8 Oct | |
| 11a | F7-01..F7-14 (Kite message, batch page, Insight probe, Replay default, Notifier, /finance, dates) | ADDRESSED | `kite_messages.py`, 4d3b8c1, 757c173, `replay-view.js`, `ist-format.js` | |
| 11a | F7-08 manual portfolio holdings stored in localStorage | NOT ADDRESSED | `app/portfolio/page.jsx:17,540,575` still uses `athena_portfolio_holdings` | |
| 11a | F4-1 risk gate blocks every entry (R:R) | DECIDED | T-217 DONE 9 Oct; keep 1.5; measurement, user decides 15 Oct | T-347 (open) |
| 11a | F4-2/3/4/7 (personal card, duplicate label, live tab, backtest on exits) | ADDRESSED | 9afbcd4, e9b775f, f6950ee; F4-7 won't fix | |
| 11a | F4-5 optimistic exit fills (gap through stop, same-bar stop move) | NOT ADDRESSED | `lifecycle.py` step_equity / step_option exit at the stop price; no gap-open fill | |
| 11a | F4-6 per-card historical_expectancy look-ahead on replay | NOT ADDRESSED | Embargoed split not built yet | T-368 (open) |
| 11a | F4-8 daily-loss "limit" field shows the remaining amount | ADDRESSED | `ideas-view.js:1227` now "daily budget left X of Y" (T-400) | |
| 11b | Area 1 F-01-01..10, restart budgets, journald | ADDRESSED | T-216/T-223/T-255; `test_committee_status_core_ops.py`; F-01-08 won't fix | |
| 11b | Fault drills D-01..D-06 | ADDRESSED | T-275 DONE (bulk acceptance 9 Oct) | |
| 11b | Area 2 F1b..F12 (early login, unreachable ≠ expired, WS stubs, IST stamps) | ADDRESSED | `kite_auth_service`, `broker_controller.py`, `insight_data/options.py` | |
| 11b | F-6 second independent live source | DECIDED | 06862fd: T-409 NIFTY engine is a read-only context card, Kite the single source, no alert path | |
| 11b | Area 3 F-1..F-5, F-7, F-8 | ADDRESSED | `risk_gate._fo_ban`, T-220, `ban_list.ist_today`, `_kite_client` removed | |
| 11b | No-trade decisions bloat the audit trail | DECIDED (won't fix) | Bounded at about 750 rows/day; "revisit after a live week" never scheduled | |
| 11b | Area 5 F-05-1/2/4/5/6/9 | ADDRESSED | T-222, T-253, `outbox.py` | |
| 11b | F-05-3 time / session-end exits | PARTLY | PLAN_EXIT_NEAR/REACHED alerts exist (`alerts.yaml:20,25`); exit rule still a decision | D-06 (pending) |
| 11b | F-05-7 loopback write routes accept any local caller | NOT ADDRESSED | No shared token yet | T-367 (open) |
| 11b | F-05-8 risk_day counts option setups only | SUPERSEDED | D-006/T-362: counters advisory only (`risk.py:121`) | |
| 11c | S-10/11/19/23/24, F-7, F-8, F-9 | ADDRESSED | T-214, T-215, T-147, T-083; `install-suite.sh` 0640; `client.py` sanitize | |
| 11c | S-12/F-5 Host allowlist off by default; T-290 Host guard | NOT ADDRESSED | `security_guards.py` MIA_HOST_GUARD still OFF | T-367 (open) |
| 11c | F9-1/3/6/7/9/10a, 9.17 | ADDRESSED | T-219 78f1889; `backtest/lookup.py` config_version STALE | |
| 11c | F9-2 staged matcher pairs NIFTY cycles by nearest time | NOT ADDRESSED | No change; calibration-class | |
| 11c | F9-8 `POST /api/orchestrator/replay/kite` fetches at any hour | NOT ADDRESSED | `api.py:662` has no blackout or live-window check | |
| 11c | F9-5 replay ideas not stamped with config version | PARTLY | T-365 provenance `config_id` (`store.py:67`); scoreboard grouping by config not verified | T-368 (open) |
| 11c | AIAD A02..A20, P2-4/5/7 | ADDRESSED | T-221, T-155, `knowledge/store.py` one result per URL | |
| 11c | News symbol mis-tagging (MIA news ingest) | NOT ADDRESSED | No ticket or commit found | |
| 13a | F-1 boundary test fails only in the full suite | ADDRESSED | Not reproduced at d272289 (14-data); autouse fixtures in conftest | |
| 13a/b | F-2 T-307 library table missing from OPERATIONS.md | ADDRESSED | `docs/OPERATIONS.md:690` table | |
| 13a/c | F-3 scanner-ui.cjs hover-freeze e2e fails (gate blocker, T-310) | ADDRESSED | T-276 DONE; assertion `scanner-ui.cjs:96` kept; did not run it | |
| 13a | T-263 atomic approval (BEGIN IMMEDIATE) | ADDRESSED | T-263 DONE 9 Oct | |
| 13a/c | Waiting-live items (T-260/261/262/265/267/270/272/273/277) | ADDRESSED | Bulk acceptance 9 Oct; T-273 measured live; T-265 evidence still pending | T-429 (open) |
| 13b | T-305 RSI-only vs RSI+44 EMA candle variants | NOT ADDRESSED | Needs the user's confirmation | T-305 (open) |
| 13b | T-241 real reconnect; T-310/311 hand calculation; T-313/314 in-session | DECIDED | User bulk acceptance 9 Oct | |
| 13b | T-242 Numba JIT path not tested in CI | NOT ADDRESSED | Optional packages still `importorskip` | |
| 13b | T-301 cost-aware validation, T-300 outcome tracking | ADDRESSED | Both DONE (result negative) | |
| 13b | T-216 NSE User-Agent (D-07) | ADDRESSED | T-411 browser UA 0ad0325/9fe6d41 (D-07 still listed pending, stale) | |
| 13b/c | T-225 enforce blocked by D-03/D-04/D-16 | DECIDED (pending) | Gate stays shadow by decision | D-03/D-04/D-16, T-297 |
| 13b | collector.py reads Athena `.env.local` by path | PARTLY | Env override exists; secrets-out-of-checkout migration not done | T-286 (open) |
| 13b | Vitest not runnable from WSL | ADDRESSED | Board commands use `/opt/mia/athena/app/client/node_modules/.bin/vitest` | |
| 13c | T-321 five validation.yaml keys unregistered | ADDRESSED | Registered (archive T-321 note) | |
| 13c | trade-alarm.js uses innerHTML | NOT ADDRESSED | `trade-alarm.js:8,38` | |
| 13c | flood_threshold == amber_max == 10 | NOT ADDRESSED | `alerts.yaml:54-55` unchanged | D-24 (pending) |
| 13c | T-231 HTTPS / phone access | DECIDED (pending) | Kept off until the user decides | D-27 |
| 13c | D-05 / D-24 uncalibrated values | DECIDED (pending) | Pending decisions | D-05, D-24 |
| 14-data | `fetch_option_quote` missing (2 permanent failures) | ADDRESSED | Tests removed in b83a743; no grep hits | |
| 14-data | 30+ config keys unregistered | ADDRESSED | Registry has early_exit (24 hits), vwap_side, rvol entries | |
| 14-data | 3 order-dependent test failures | ADDRESSED | conftest `fresh_liquidity_state`, `fresh_early_exit_bars_source` autouse fixtures | |
| 14-data | `validation.main()` CLI not tested | NOT ADDRESSED | `test_validation.py` has 9 tests; none calls `main` | |
| 14-data | Holm applied per period, not jointly | ADDRESSED | Report states "once on development and once on held-out… m = 6" (`validation.py:519`) | |
| 14-data | Args-doubling query is fragile, no comment | NOT ADDRESSED | Now `backfill.py:171`, still no invariant comment | |
| 14-ops | Picks board not holiday-aware | ADDRESSED | `picks.py:847` `is_market_open_today` | |
| 14-ops | Batch on-boot catch-up has no freeze guard | ADDRESSED | `runner.py:184-210` in_live_window → DEFERRED | |
| 14-ops | Engine never re-warms after a late login | ADDRESSED | `service.py:308` `_maybe_rewarm`; `test_rewarm_r095.py` | |
| 14-ops | Collector retries every 60 s around the clock | ADDRESSED | `collector.py:394,500` idle retry window | |
| 14-ops | Ideas credential retry 300 s | ADDRESSED | `ideas/service.py:42` now 60 s | |
| 14-ops | Watchdog Kite advisory not holiday-aware | ADDRESSED | `watchdog.sh:144` `is_trading_day` | |
| 14-ops | Athena ticker scanner runs 24x7 | ADDRESSED | `_scanner_loop` session-aware (no weekends, holidays, overnight) | |
| 14-ops | market_events batch failed 5 Oct | ADDRESSED | T-342 DONE | |
| 14-safety | option_guide_router SSRF | PARTLY | Guard added but `startswith("http://localhost")` accepts `localhost.evil.com`; same in risk_budget_router | |
| 14-safety | Orphaned `.t293_patch.js` | ADDRESSED | File deleted | |
| 14-safety | Test `_Ctx` opens sqlite without WAL | NOT ADDRESSED | `test_t290_t289_hardening.py:59` plain `sqlite3.connect` | |
| 14-trading | Unknown score components silently count 0 | ADDRESSED | `picks.py:630` score_is_partial; `picks-panel.js:305` chip | |
| 14-trading | Wilson z 1.645 vs 1.96 | ADDRESSED | `risk_budget.yaml:50` 1.96; parity tests still open | T-348 (open) |
| 14-trading | `_lots_fit` epsilon over-counts | ADDRESSED | `option_guide.py:376` strict floor | |
| 14-trading | Picks cap and risk trade count unlinked | ADDRESSED | `picks.yaml:11` comment; count caps later removed (a932949, fbead9b) | |
| 14-trading | Debit spread shown at 1 DTE | ADDRESSED | `option_guide.py:520` DTE_TOO_LOW | |
| 14-trading | CAP_REACHED rows never show a final outcome | ADDRESSED | `picks.py` STOP/Tn set `row["outcome"]` for capped rows | |
| 14-trading | Regime UNMAPPED makes evidence unhelpful | SUPERSEDED | D-005: regime has no decision value; removal ticket open | T-371 (open) |
| 14-trading | Shadow TARGETS_R (1.0, 1.5) vs picks T1-T3 not explained | NOT ADDRESSED | Nothing in OPERATIONS.md for evening reviewers | |
| 14-trading | Expected daily alert load not documented | PARTLY | T-273 measured max 5/hour live; nothing in alerts.yaml | D-24 |
| 20-content | M1-M5 (stop/target labels, >1R loss, closed-bar trigger, no adding, enforce wording) | ADDRESSED | e30a054: `alerts-fx.js:45,49,78`; `coach-content.json:83,174,185,269`; `premarket_plan.py:196` | |
| 20-content | M6 beginner basics; N7 SEBI disclaimer | ADDRESSED | `coach-content.json:4,237` | |
| 20-content | m1-m8 (rel volume, Approve/Reject, 1 %, single lot, WATCHING, early-exit text, purpose lines) | ADDRESSED | `coach-content.json:8,13,102,178,285`; `early_exit.py:239,335,352,490`; `orchestrator/page.jsx:18` | |
| 20-content | m9 registry wording | PARTLY | Plain how_to_change, OI, ban, theta done; Bollinger "potential long" still at `indicators.yaml:92`, `settings_registry.yaml:1135` | |
| 20-content | IPFT 0.01 per crore (m9, Q2) | NOT ADDRESSED | `costs.yaml:48,113` unchanged | T-347 (open) |
| 20-content | N1/Q1 option T1 1.0R vs the 1.5 gate | NOT ADDRESSED | `ideas.yaml targets_r` unchanged | T-347 (open) |
| 20-content | N2-N6 | ADDRESSED | `coach-content.json:108,253` | |
| 20-ops | aiad-warm Persistent leaves a model loaded overnight | DECIDED | Accepted in the T-348 row | |
| 20-ops | Phone/Remote restart prompt hardcodes 09:00/15:35 | NOT ADDRESSED | `Set-PhoneAccess.ps1:415`, `Set-RemoteAccess.ps1:150` | |
| 20-ops | Intent comments for recorder and aiad-reference-daily Persistent timers | NOT ADDRESSED | Both timer files have no comment | |
| 20-ops | Update script hides checkout stderr | ADDRESSED | `Update-MarketMind.ps1:37` captures output | |
| 20-ops | Scheduled-task account binding | ADDRESSED | T-384 one owner per PC | |
| 20-security | SSRF via INSIGHT_OPTION_BASE_URL / SIGNAL_ENGINE_URL | ADDRESSED | `loopback_url.py`; liquidity, premarket_plan_router and observed_signals use it | |
| 20-security | Update switches branch with a dirty tree | ADDRESSED | `Update-MarketMind.ps1:32` porcelain check | |
| 20-security | main-backup branches accumulate | ADDRESSED | `Update-MarketMind.ps1:69-70` keeps 3 | |
| 20-security | Firewall rule Profile 'Any' | DECIDED | `Set-RemoteAccess.ps1:88` comment; bound to the Tailscale interface | |
| 20-security | Alert ack/snooze POST has no auth | NOT ADDRESSED | Local API token not built | T-367 (open) |
| 20-security | market_events has no response size cap | NOT ADDRESSED | `sources.py:166` `write_bytes(response.content)` | |
| 20-trading | Option volume/OI units vs lots mismatch | ADDRESSED | T-345 c2a4309 | |
| 20-trading | Held-out sessions overlap development | ADDRESSED | T-346 c2a4309; embargo in T-368 | |
| 20-trading | Missing daily_loss_rupees: display vs gate differ | SUPERSEDED | D-006: counters feed only the advisory meter (`risk.py:121`) | |
| 20-trading | max_trades_per_day never binds | NOT ADDRESSED | Advisor question still open | T-347 (open) |
| 20-trading | Early-exit VWAP/EMA cause uses option premium bars (49 of 54 false alarms) | NOT ADDRESSED | `early_exit.py:243` uses `ctx["bars"]` | |
| desk 7 Oct | #1 daily cap hides own-trade ACTION alerts | ADDRESSED | 69b7a0d; `alert_history.py` rule; T-273 live 0 capped | |
| desk 7 Oct | #2 "buy above (limit)" should be stop-limit | ADDRESSED | 69b7a0d `messages.py` stop-limit wording | |
| desk 7 Oct | #3 STALE banner green and shown out of hours | ADDRESSED | 69b7a0d `alerts-fx.css/js` | |
| desk 7 Oct | #4 intraday labels / horizons | SUPERSEDED | User 8 Oct allowed carry (06862fd); `lifecycle.py:16-17` gap-risk text | T-373 (open) |
| desk 7 Oct | #5 paper-idea STOP_HIT is INFO; TIME_EXIT/EXPIRY_EXIT untiered | NOT ADDRESSED | `alert_budget.py:143-150`; neither in `alerts.yaml:20` | |
| desk 7 Oct | #6 index levels printed in ₹ | NOT ADDRESSED | `messages.py:81-82,141` use `money()` | |
| desk 7 Oct | #7 "DO NOT CHASE" decided by age, not premium drift | NOT ADDRESSED | `athena/.../lib/market-display.js:19` | |
| desk 7 Oct | #8 15:30 literals in the closing-auction era | NOT ADDRESSED | `picks.yaml:24`, `ideas.yaml:155`, `dashboard.js:413` | |
| desk 7 Oct | #9 held card SKIP SIZE, header P&L | SUPERSEDED | Desk v2 T-389 is the default; v1 only at ?desk=v1; sizing now "(info)" | |
| desk 7 Oct | #10 ack icons, counts, header clip, monthly date, early-exit label, iframe fallback | PARTLY | v2 supersedes most; early-exit label (`alerts-fx.js:47`, `ideas-view.js:487`) and iframe fallback remain | |

### risk-second-opinion, T-400-risk-review, alert-flow-audit-2026-10-09, dummy-data-audit

Counts: ADDRESSED 29 / PARTLY 8 / NOT ADDRESSED 11 / SUPERSEDED-DECIDED 10 (58 findings; some rows group several).

Proposal to ticket mapping: 1 T-400 docs -> T-449; 2 hidden counts + 3 sound note + 6 demo-banner mirror -> T-459; 4 latency evidence -> T-485; 5 charges in R -> T-461; 7 demo-check + 8 collateral -> T-486 (User); 9-12 -> T-501; 13 IN REVIEW rows -> T-505; guardrails.enabled and 6 % of base -> D-32.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| RiskOpinion | Keep 1R at 1 % (decision D1) | SUPERSEDED/DECIDED | User chose 2 % on 8 Oct ~23:15, against both reviews (`6ef5b33`, DECISION-LEDGER); `risk_budget.yaml` `risk_pct: 2.0` | — |
| RiskOpinion | Replace the always-red DOES_NOT_FIT with "1 lot = x R" on cards and positions; premium-to-zero in R | ADDRESSED | `desk-model.js heldSizing` "1 lot = x R"; `desk-format.js` `loss_per_lot_all_in_r`; `risk_budget.py:347` `worst_case_r` | — |
| RiskOpinion | When a lot does not fit, show the researched order: lower delta, farther expiry, debit spread, skip | PARTLY | `risk_budget.py:375` only says "skip it, or pick a contract whose technical stop fits"; no ordered alternatives | — |
| RiskOpinion | Let the user record their real stop | ADDRESSED | `SetStopForm.jsx` (v1 `OpenPositionCard`, v2 `TradeFile`) posts to `/personal/positions/{id}/plan` | — |
| RiskOpinion | The 4 % capital cap blocks one lot every time (D2) | SUPERSEDED/DECIDED | Raised to 15 % (`6ef5b33`, DECISION-LEDGER 8 Oct 23:15) | — |
| RiskOpinion | Show daily 3R in ₹, R and % of base; do not let it become 6 % | SUPERSEDED/DECIDED (implicit) | `daily_budget.py:154` shows % of base. At 2 %, 3R is now 6 % of base; the user never confirmed that explicitly | — |
| RiskOpinion | "Given back from today's peak" as a fact | ADDRESSED | `021933b`: `personal_trades.peak_give_back`, KpiStrip, Personal trades v2; `test_day_give_back.py` | — |
| RiskOpinion | Trade-count chip at 10 | ADDRESSED | `guardrails.yaml trades_per_day: 10` (`6ef5b33`); flag from the 10th entry is computed even with guardrails off (`021933b`) | — |
| RiskOpinion | Turn `guardrails.enabled` on and keep the 30-min cooldown note | NOT ADDRESSED | `guardrails.yaml enabled: false`, so no cooldown warning is shown | D-20 (open decision) |
| RiskOpinion | Charges are about 2.9R a day at 20 trades; show them in R | PARTLY | Day summary has the ₹ breakdown (`fills_basis.py:370`); no R figure | — |
| RiskOpinion | Revisit `risk_pct` after ≥100 fills-based trades with a positive lower bound | NOT ADDRESSED | No ticket, reminder or report anywhere on the board, docs or config | — |
| T-400 review | M1: daily budget measured from average entry, incl. partial exits | ADDRESSED | `daily_budget.py:1-30,158-193`; fixture 4,053.54 / 4,946.46 in `personal-blotter.test.jsx:178` | — |
| T-400 review | M2: units, timeframe, path (a)/(b), index frozen after 15:15 | ADDRESSED | `stop_check.py:5-14,35,87`; `setup_timeframe` never defaulted | — |
| T-400 review | M3: lots-that-fit fails closed; no "+0" costs | ADDRESSED | `risk_budget.py:13,329,370-388`; `option_guide.round_trip_costs` returns None | — |
| T-400 review | M4: trading-time clock, larger-of reprice, theta label | ADDRESSED | `option_guide.py:223-254,350,478` | — |
| T-400 review | M5: missing removal sites, risk_gate import, `max_drawdown_rupees` 7500 | ADDRESSED | Helpers gone; import test `test_t400_no_test_limits.py:52`; `risk.yaml:119 max_drawdown_daily_budgets: 3` | — |
| T-400 review | M6: margins route minimised and refused from the LAN | ADDRESSED | `margins_service.py FIELDS` (3 keys); `web-access.mjs:136` LAN deny; error codes only | — |
| T-400 review | M7: H4 alert fires on realised net loss only | ADDRESSED | `alerts-fx.js:56` DAILY_BUDGET_USED label "realised net loss today" | — |
| T-400 review | M8: whether `opening_balance` includes collateral is unverified | PARTLY | Conservative base `opening_balance − collateral` built (`capital_snapshot.py:26`); the live check and the RULES-VERIFICATION row are not done | — |
| T-400 review | Should-fix 1: every R divides by 1R | ADDRESSED | `test_t400_sizing.py:112` | — |
| T-400 review | Should-fix 2: break-even target follows `rr_basis` | ADDRESSED | `risk_budget.basis_target` | — |
| T-400 review | Should-fix 3: store one planned risk per lot (max of premium and modelled) | PARTLY | R comes from the stop recorded at entry (`personal_trades.py:1854`); no `planned_risk_per_lot`. "IV held at entry" label is present | — |
| T-400 review | Should-fix 4: STOP_HIT also fires on the invalidation | ADDRESSED | `personal_trades.py:1065-1097` STOP_HIT INVALIDATION | — |
| T-400 review | Should-fix 5: square-off line only for MIS; NRML carry text | ADDRESSED | `personal_trades.py:1269`, `option_guide.py:619`, `desk-model.js:628` | — |
| T-400 review | Should-fix 6: daily budget as % of base, cite L13's 1 % | ADDRESSED | `daily_budget_pct_of_base`; `risk_budget.yaml` recommended block | — |
| T-400 review | Should-fix 7: 1×ATR labelled a convention | ADDRESSED | `stop_check.py:26` CONVENTION | — |
| T-400 review | Should-fix 8: grep by key name | ADDRESSED | `test_t400_no_test_limits.py:15` KEY_NAMES | — |
| T-400 review | Should-fix 9 and 10: theta label; expiry at 15:30 | ADDRESSED (code) | `option_guide.py:151,173,252` `option_expiry_at` | — |
| T-400 review | Should-fix 11: Kelly after costs | ADDRESSED | `risk_budget.py:428` b = win_net / all_in | — |
| T-400 review | Should-fix 12: alert when positions become unreadable while holding | ADDRESSED | T-408 (archive DONE): WATCH_LOST after 30 s and 2 failed reads | — |
| T-400 review | Should-fix 13: base edge cases | PARTLY | Base ≤0 gives UNAVAILABLE; read time shown via `first_read_at`; the `intraday_payin` note is missing (field dropped under M6) | — |
| T-400 review | Should-fix 14 and stale design examples | NOT ADDRESSED | `T-400-risk-and-sizing-tickets.md:206` still "R-8"; design §7 P4 and §9.2 still show the old figures 1,724.28 / 4,123.93 | — |
| T-400 review | §6 missing removal sites (coach.js, effective_per_trade, OpenPositionCard and others) | ADDRESSED | Grep finds none left in coach.js, desk-model, OpenPositionCard, `settings_overview.py`, `personal-trades.test.js` | — |
| AlertFlow | F1–F10 code fixes | ADDRESSED (no acceptance) | `2048dfd` plus tests; no board row, so no user acceptance on the live machine | — |
| AlertFlow | Live latency: equity NEW_IDEA 2 h late, staged p90 17–19 min; target p50 ≤90 s | PARTLY | Fix F9 and T-267 work (T-412 DONE); nobody has recorded live p50/p90 since | — |
| AlertFlow | `staged.earliest` 09:30? | SUPERSEDED/DECIDED | Stays 09:45 (user 9 Oct, `fbead9b`) | — |
| AlertFlow | Equity cap / minimum score | SUPERSEDED/DECIDED | `equity_count_limits: false`, score 60 kept (`fbead9b`) | — |
| AlertFlow | Approve lane `queue.visible_max` 7 | SUPERSEDED/DECIDED | Now 15 (`fbead9b`) | — |
| AlertFlow | `new_idea_sound: all` for the demo | SUPERSEDED/DECIDED | Kept `top_ranked` (user 8 Oct, `06862fd`; `alerts.yaml:73`) | — |
| AlertFlow | Approval lapse counted from detection, not bar time | ADDRESSED | `fbead9b` `monitor.py _detected`; `test_user_decisions_2026_10_09.py` | — |
| AlertFlow | Keep: watch_hold, opening window, flood, backtest shadow, last entry, feed size | SUPERSEDED/DECIDED | No change proposed; backtest gate stays shadow (standing decision) | — |
| AlertFlow | D10: segment chip hides waiting/closed rows without a count | NOT ADDRESSED | No commit after the audit touches it | — |
| AlertFlow | D11: Done lane drops rows beyond 200 without a count | NOT ADDRESSED | Same | — |
| AlertFlow | Sound note says "top-ranked" even when the chime was dropped | NOT ADDRESSED | `alerts-fx.js:306 ideaSoundNote` unchanged | — |
| AlertFlow | Ban gate keeps no per-symbol record of blocked setups | NOT ADDRESSED | `service.py:798` `ban_blocked` is only a set; not in `idea_notify_log` | — |
| AlertFlow | Budget recomputed across passes can take a slot | SUPERSEDED | Moot: F&O caps off (`a932949`) and equity caps off (`fbead9b`) | — |
| AlertFlow | Replay script (`replay_0810.py`) only in an agent's scratchpad | PARTLY | Not in the repo; the reproducible day replay is open ticket T-368 | T-368 (open) |
| DummyData | Items 1–7, 9–11: TEST gates, replay 403/409, `/test-mode` `available` | ADDRESSED | `e80c71f` (T-419 DONE); `test_mode.py:46`, `router.py:87,138`, `aiad/api/test_gate.py` | — |
| DummyData | Item 8: Athena `/fno` mock-provider | ADDRESSED | `fno_controller.py:116` returns 503 in session | — |
| DummyData | Item 12: `/demo` gated; items 13, 21: no issue | ADDRESSED | Covered by `sample_availability` and its test | — |
| DummyData | Item 14: dead `isDemo` branch in `dashboard.js` | NOT ADDRESSED | HEAD has 5 `isDemo` refs; the removal is uncommitted T-370 work | T-426 (open) |
| DummyData | Item 15: `desk-v2.js` mirror of the demo banner (never visible) | NOT ADDRESSED | `desk-v2.js:533`; T-426 deliberately keeps `#demo-banner` | — |
| DummyData | Item 16: Backtesting symbol prefilled with RELIANCE | NOT ADDRESSED | — | T-427 (open) |
| DummyData | Item 18: candles-integrity returns 0 counts offline | NOT ADDRESSED | — | T-425 (open) |
| DummyData | Items 17, 19, 20 left as they are | SUPERSEDED/DECIDED | Format hints, example prompts, real past-session data | — |
| DummyData | Repeat the checks during a live session after deploy | PARTLY | `scripts/demo-readiness.sh` exists (`be0eb4a`); T-419 accepted at 02:20, before any session; no recorded run | — |

### mia-aiad-data-review, ai-resource-panel, ai-gpu-and-trading-value, ai-content-labels, aiad-advice-guard-review

Counts: ADDRESSED 22 / PARTLY 10 / NOT ADDRESSED 21 / SUPERSEDED-DECIDED 1 (54 findings; some rows group several).

Proposal to ticket mapping: 1 Morning Check AI lines -> T-444; 2 trade desk glossary -> T-472; 3 intake/connector + 5 docstrings -> T-473; 4 GET decision -> T-442; 6 CPU guard -> T-447; 7 ops rules -> T-448; 8 KV estimate -> T-474; 9 add-only guard hits -> T-475; 10 guard redesign -> T-499; 11 freshness + 13 desk priority + 14 GPU protection -> T-500; 12 least privilege -> T-490; 15 value proposals + 16 35B experiment + D5/D6 -> D-33.

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| DR | S1a: every MIA→AIAD call got HTTP 401 (token mismatch) | ADDRESSED | 448adce: Update re-issues the token when Athena `/ai/status` shows 401. 327e35e: a revoked `mia` client can be re-created. The live fix is not recorded on the board | — |
| DR | S1b: `mia` client has all capabilities; should be least privilege | NOT ADDRESSED | `install-suite.sh:347` still runs `client add mia` with no capability list | — |
| DR | S1c: health/Morning Check must name "AIAD HTTP 401" | PARTLY | demo-check (be0eb4a) fails on it. `go_no_go.py` §10 only checks that a model is loaded. `marketmind health` never reads `/ai/status` | — |
| DR | S1d: add the 401 case to OPERATIONS.md and a rotation checklist | NOT ADDRESSED | No 401/token entry in `docs/OPERATIONS.md`. T-113 is the Kite secret, not this token | — |
| DR | S2a: NIFTY CONTEXT cycles shown as decisions on the trade desk | ADDRESSED | 448adce `NOT_A_TRADE`. e5a9227 adds a separate `context_summary`. Test `test_trade_desk_context.py` | — |
| DR | S2b: CONTEXT/INFORMATIONAL missing from GLOSSARY; `nifty_context` dropped | NOT ADDRESSED | Neither key is in `trade_desk.GLOSSARY`. `compact_decision` has no `nifty_context` | — |
| DR | S2c: `aiad_validation.ACTIONABLE` (M1) is now dead code; say so or remove | NOT ADDRESSED | `aiad_validation.py:30` unchanged, no docstring | — |
| DR | S3: evidence is a silent fraction of the day with wrong totals | ADDRESSED | e5a9227: `session_totals`, `sample_sizes.truncated`, paged `session_decisions`/`session_ideas` with completeness flags | — |
| DR | S4: trailed stop, STOP_TRAILED price and option units are misleading | ADDRESSED | e5a9227: `initial_stop`/`current_stop`, `new_stop` vs `bar_close`, `price_basis`, `realised_legs`, plus a stop-grounding check | — |
| DR | S5: replay answers not labelled | ADDRESSED | e5a9227 `data_mode = REPLAY_LABEL`. e80c71f returns 409 for replay during the session | — |
| DR | S6: "nothing is traded" is false; personal trades invisible | ADDRESSED | e5a9227: wording removed; `personal_summary_router.py` sends named fields only | — |
| DR | S7a: idea validations are STALE by construction (bar time vs 120 s limit) | NOT ADDRESSED | `idea_context` still sets `observed_at = event.at`. `build_request` sends no `freshness_seconds` | — |
| DR | S7b: evidence `side: "BUY"` makes the guard withhold | NOT ADDRESSED | `aiad_validation.py:323` and `trade_desk.py:155` still send `side` | — |
| DR | S8a: provider label hard-coded "AIAD/local" | ADDRESSED | e5a9227: `aiad_text.provider()` reads `model_path`; used in `api.py:1572` and `ideas/router.py:280` | — |
| DR | S8b: `runner.py` docstring "Local only…" wrong when cloud is opted in | NOT ADDRESSED | `runner.py:3` unchanged | — |
| DR | S9a: UTC and IST times mixed in one evidence | PARTLY | Day matching fixed (`ist_day`). `compact_decision` still sends raw UTC `created_at` | — |
| DR | S9b: GLOSSARY lacks OPTION_STOP/TARGET_UNAVAILABLE | ADDRESSED | `trade_desk.py:36-37` | — |
| DR | S9c: `analyse_holding` turns missing indicators into 0.0 | NOT ADDRESSED | `ai_gateway.py:150` `num()` still returns 0.0 | T-299 (open, may remove) |
| DR | S9d: `MiaConnector.raw_items` skips `check_context` | NOT ADDRESSED | `mia.py:242-252` has no check | — |
| DR | S9e: `GET /api/orchestrator/decision` creates a decision on an empty store | NOT ADDRESSED | `api.py:1437` still calls `engine.create_decision` | — |
| DR | S9f: intake `NOT_LIVE` omits REPLAY/TEST | NOT ADDRESSED | `intake.py:26` still `{SIMULATED, DEMO, MOCK}` | — |
| CL | "AI" chip on all 6 AI-text screens, model badges removed; any new AI screen uses the chip | ADDRESSED | c28a72b plus tests. Desk AI chip added later (T-420, DONE 9 Oct). c28a72b has no board row of its own | — |
| RP | F1/D3: `num_thread` reload ping-pong; CPU guard | ADDRESSED | 1bafde2: `CPUWeight=20`/`Nice=10` drop-ins, fixed `AIAD_NUM_THREAD=6` with a PINNED override | — |
| RP | F2/D4: `num_ctx` ping-pong; 8192 everywhere | ADDRESSED | 1bafde2 `SESSION_CTX=8192` (router, thinking retry, warm load) | — |
| RP | F3: KV estimate about 5× too high | ADDRESSED | `planner.py:41` `KV_BYTES_BY_PREFIX` (qwen3.5:9b = 32 KiB/token) | — |
| RP | F4/D1/D2: `.wslconfig` 16 GB / 16 CPUs | SUPERSEDED/DECIDED | User decision 8 Oct ~21:35; lead wrote `.wslconfig` (machine file, not in repo) | — |
| RP | F5: installer would not change `AIAD_NUM_THREAD` | ADDRESSED | 1bafde2: written on every install unless PINNED | — |
| RP | F6: context overflow at 4096 | ADDRESSED | 8192 context; `EVIDENCE_CHARS` 9500 under the 12000 prompt cap | — |
| RP | Ollama: `MAX_LOADED_MODELS=1`, `NUM_PARALLEL=1`, `CONTEXT_LENGTH=8192` | ADDRESSED | `install-suite.sh:223-226` `zz-resources.conf` | — |
| RP | Optional `OLLAMA_GPU_OVERHEAD=1GiB`; Vulkan watchdog timeout to investigate | NOT ADDRESSED | Neither appears in the installer | — |
| RP | D5: greedy decoding vs the model card's sampling for free text | NOT ADDRESSED | No decision recorded. Status quo is temp 0 (`ollama_provider.py:94`), which is the panel's recommendation | — |
| RP | D6: browser on the integrated GPU, AC power + Best performance | PARTLY | `go_no_go.py:34` power reminder. The iGPU setting is not recorded | — |
| RP | §6.3: no manual `ollama run`/benchmarks/pulls 08:15–15:45 | PARTLY | `ollama-upgrade.sh` refuses in the freeze (1bafde2). The rule is missing from PROCESS.md | — |
| RP | D7: optional evening Qwen3.5-35B-A3B experiment | NOT ADDRESSED | Not on the board | — |
| RP | Follow-up: KV figure from GGUF metadata instead of a prefix table | NOT ADDRESSED | Still the prefix table | — |
| RP | Follow-up: CPU guard on `aiad-knowledge-intake` / `aiad-reference-daily` | NOT ADDRESSED | `install-suite.sh:135` covers only aiad-api and aiad-web | — |
| GV | Q1 safe rule: ≥1 GiB VRAM free, no GPU apps in session | PARTLY | Written only in the review; not in PROCESS/OPERATIONS | — |
| GV | Q1 gap: planner is not a hard stop (`reuse_resident` without re-check); no GPU-memory alarm | NOT ADDRESSED | `planner.py` unchanged on this point | — |
| GV / RP | GPU health line in Morning Check/doctor (VRAM free, `ollama ps` split, PSI) | PARTLY | demo-check checks "100% GPU" only. `go_no_go.py` has no GPU line | — |
| GV | P1: one-click post-market debrief, saved | PARTLY | bfc0498 / T-420 "Debrief my day" after 15:30. Not saved as a dated journal entry | — |
| GV | P2: "my trade vs the system" review | PARTLY | e5a9227 read-only summary with `rules_broken_advisory`. No code-computed per-trade checks; no privacy review recorded | — |
| GV | P3: desk questions before background validations | NOT ADDRESSED | `/v1/market/ask` bypasses the jobs priority queue; MIA validations send `priority: high` | — |
| GV | P5: usefulness scorecard (withheld %, CONTRADICTED rate, thumbs) | NOT ADDRESSED | Nothing found | — |
| AG | First pass: 45 regressions. Second pass: 36 new bypasses (fail-open design) | ADDRESSED | Loosened guard not shipped. 57c2b39 restores HEAD rules (lead decision 8 Oct); extra rules only add hits | — |
| AG | Must-fix 5: pin with a no-regression gate | PARTLY | Superset tests vs HEAD and corpus exist (`test_intelligence_safety.py:136-151`). Real-answer sample not built | — |
| AG | Second-pass must-fix 1–4: redesign (invert default, exceptions first, label rule, `short`) | NOT ADDRESSED | Only in `docs/backlog/2026-10-08-aiad-guard-redesign.md`; no board row | — |
| AG | SF1: descriptive answers withheld (false positives) | PARTLY | Kept fail-closed by lead decision; the prompt/repair note tells the model to avoid the words (57c2b39) | — |
| AG | SF2a: obfuscation (full-width, zero-width, spaced letters) | ADDRESSED | `safety._variants`; checked `Ｂｕｙ` and `b u y` are flagged | — |
| AG | SF2b: misses that also existed on HEAD | NOT ADDRESSED | Still pass: Hinglish, Cyrillic look-alikes, gerunds, "Book profits", "Squareoff", predictions ("may reach", "will likely rise"), accumulate, hedge, "Long NIFTY", "Write calls" | — |
| AG | SF3: withheld reason on `market/explain_decision` | ADDRESSED | `runner.py:117` `_mark_withheld` | — |
| AG | SF4: prompt wording | ADDRESSED | `safety.repair_instruction` and `text.RULES` (57c2b39) | — |
| AG | SF5: Requests tab shows attempts | ADDRESSED | `Requests.tsx:174` | — |
| AG | SF6: phrase corpus checked in | ADDRESSED | `aiad/tests/data/advice_corpus.json` | — |
| AG | Leak and provider-labelling checks | ADDRESSED | Passed in the review; withheld text never stored | — |

### docs/audit/2026-10 FINAL-VERDICT, MASTER-LEDGER, DECISION-LEDGER, RULES-VERIFICATION

Counts: ADDRESSED 41 / PARTLY 27 / NOT ADDRESSED 23 / SUPERSEDED-DECIDED 8 (99 findings; some rows group several).

Proposal to ticket mapping: C1 + C2 + C3 -> T-431 (IN PROGRESS); C4 -> T-458; C5 -> T-441; C6 + C7 -> T-432 (IN PROGRESS); C8 -> DECISIONS.md part fixed in e6bc1a0, RULES-VERIFICATION part T-449; C9 -> T-485; K1 + K2 -> T-492; K3 -> T-493; K4 -> T-433 (IN PROGRESS, gap-through-stop) + T-501 (equity quote check); K5 + K7 -> T-498; K6 -> T-499; K8 -> T-497. R-010 loopback -> T-434 (IN PROGRESS). W5-1/W5-2 are done (bc562e9): T-367 can drop them (T-505).

| Source | Finding | Status | Evidence | Ticket |
|---|---|---|---|---|
| FV§3.1 / ML E-001, F-004, RV-001 | Session timing 15:30/375 hard-coded | PARTLY | session_schedule.yaml + market_schedule.py used by every service (bc562e9). Literals remain: ideas.yaml:155, picks.yaml:24, selection.yaml:62, backtest.yaml:65, equity.py:172, backtest engine.py:52 | new K1 |
| ML E-003, S-06 | Previous close taken from the last 1m bar | ADDRESSED | bars.py:342 uses the official tick close; simulate.py waits for official_close_known_at | — |
| ML E-005 | Volume decrease treated as a reset (spike) | NOT ADDRESSED | bars.py:193-198 still returns the whole cumulative value; it only emits a volume_reset event | new C1 |
| ML E-008 | Kite history error returns [] that looks like "no bars" | NOT ADDRESSED | candles.py:286-289 returns []; ideas/service.py:301-304 merges it as success | new C2 |
| ML E-OTHER / RV R-73 | 164 unadjusted corporate-action jumps; Kite flat bars | NOT ADDRESSED | No adjustment check in replay_lab; only a value<=0 guard (engine.py:154); bars.py doc still says no-tick minute = no bar | new K7 |
| ML E-014 | Recorder misses 15:30-15:40 | ADDRESSED | insight_data/archive.py:114 uses the schedule's F&O close | — |
| FV§3.2 / ML F-002, H-001 | Live staged ideas read the forming 5m bar | ADDRESSED | staged.py:71 complete buckets only; test_t361_closed_bar_staged.py (bc562e9) | — |
| ML H-002, H-004 | False entry never cancelled; approvable past invalidation | ADDRESSED | WITHDRAWN/IDEA_CANCELLED (service.py:434,896; messages.py:172) | — |
| ML H-003 | Equity entry priced at the trigger level | ADDRESSED | equity.py:184: entry = close of the bar where the trigger shows | — |
| FV§3.3 / ML F-013, K-011 | Staged replay not point-in-time | PARTLY | Code fixed (staged.py:247 causal first stage; test_temporal_invariance.py). Replay tables, gate cells and scoreboard not rebuilt | T-368 (open) |
| FV§3.5 / ML J-001, J-002, J-005, F-003, F-009/S-04, K-001/2, K-010 | Stale in-sample stats, misleading "0 eligible" line, catalogue not point-in-time, no embargo, Day replay | NOT ADDRESSED | Clean split done (T-346); embargo, rebuild and point-in-time catalogue parked in stash bb166d72 | T-368 (open) |
| FV§3.4 / ML K-003, K-004 | Live store holds replayed past-dated items | ADDRESSED | REPLAYED_INTO_LIVE quarantine (store.py, router.py), live-pass date guard, test_t365_provenance.py | — |
| FV§3.6 / ML A-001, C-002, H-005 | Index VWAP from zero volume | ADDRESSED | pipeline.py:49-58 strips index VWAP; staged.py:217; direction.py:72 shows UNAVAILABLE | — |
| FV§3.7 / ML C-001 | Live EMA200 re-seeded every bar | PARTLY | 5m now continuous (candles.py:58, pipeline.py:122); 15m still `latest_closed("15m",300)` at pipeline.py:248 | new C3 |
| ML C-003 | Athena RSI/ATR/ADX not Wilder | ADDRESSED | wilder_indicators.py; market_data_service.py:86 | — |
| ML C-MED | Seeding, volume curve, many indicator copies | PARTLY | minimum_candles enforced (indicators.py:10); equity.py:172-177 volume curve (375 min, ^0.7) unchanged | new K1; T-348 (copies) |
| FV§3.8 / ML I-001, Q-001/3/11, X-risk malformed contract | Approval fails open | ADDRESSED | router.py:424-466: UNAVAILABLE needs a written override; unreadable risk.yaml, no quote or GATE_ERROR are refused | — |
| ML Q-002 | Live quote fetched but never compared with the card | ADDRESSED | quote_vs_levels is non-overridable (risk.yaml:71); router.py:507 | — |
| ML B-004, I-004 | Premium chase enforced nowhere; event time vs approval time | ADDRESSED | risk_gate.py:381 _premium_chase; risk_gate.py:197 uses approval time | — |
| ML I-002, Q-004, S-11 | Rs 2,500 daily limit reads the wrong table | SUPERSEDED/DECIDED | D-006: risk_gate.REMOVED_CHECKS (risk_gate.py:36, bc562e9 + 0e28ac2); guardrails advisory only | — |
| ML I-OTHER | Approve on APPROACHING, any 10 chars override, unread limits, fuzz fail-opens | ADDRESSED | 2048dfd (no Approve on APPROACHING), 04d951e (F1-F12), non_overridable_checks; 10-char override kept by design | — |
| FV§3.9 / ML P-001, P-002 | No code/config stamp on decisions | PARTLY | provenance.py stamps ideas, engine, signal_router and personal trades; picks_rows/picks_events (picks.py:47-55) have none | new C4 |
| ML P-003..005, P-006/7/10 | Level inputs not stored, INSERT OR REPLACE, Insight/Athena outputs not persisted | PARTLY | detected_at/bar_time written (T-266/T-365); ATR/IV/buffer inputs not stored; store.py:505 INSERT OR REPLACE | new K5 |
| FV§3.10 / ML S-001..004, 013, 014 | 'Enter the trade now', 'Potential returns', coach green-passes a losing backtest | ADDRESSED | Strings absent outside tests; coach.js:22-37 names negative expectancy | — |
| ML S-030..032 | Unenforced limits shown as protections | ADDRESSED | settings_registry enforcement on 225 rows (ENFORCED/ADVISORY/NOT_ENFORCED), validated in settings_overview.py:396 | — |
| ML S-036..041 / DL D-008 | Win rates, half-Kelly, STRONG BUY, certainty | ADDRESSED | recommendation_service.py:10; indicator-tally.js; leftover Kelly docstring in position_sizing.py:4 | T-371 (leftovers) |
| X-red2 C11 | 'AI TOP PICK', Telegram 'Confidence', coach | ADDRESSED | telegram_bot/api.py:47; the strings live only in the mia/insight-reference reference copies | — |
| FV§3.11 / ML D-001, D-002, D-005/6, D-007, D-011, FOLKLORE, UNITS | Circular confluence, certainty, swapped max pain, PCR window, OI units | ADDRESSED | insight_data/tests/test_t372_definitions.py; max_pain.py D-011; OI-in-units captions | — |
| FV§3.12 / ML G-003, G-005, G-OTHER | Regime layer has no decision value | NOT ADDRESSED | risk.py:226,286 regime still decides; strategies.yaml eligible_regimes feed the backtest gate | T-371 (open), D-005 |
| ML G-004 | Regime alignment inverted | SUPERSEDED/DECIDED | X-quant: not robust | — |
| ML B-001 | Intraday vs carry | SUPERSEDED/DECIDED | User 8 Oct 17:45: carry allowed; 06862fd shows gap/weekend risk | — |
| ML B-002 | Theta 2-13x the model | SUPERSEDED/DECIDED | Refuted by X-deriv (0.9-1.9x) | — |
| ML B-003, X-deriv premium stop | Minimum move, underlying-close exit, break-even on card | NOT ADDRESSED | Not built | T-373 (open) |
| ML A-011, A-006, S-01 | Option families T5-negative | PARTLY | Honest UNPROVEN labels; index 10y test done (W6: loss is gross); certification standard not built | T-297 (open) |
| ML A-013, S-03 | 1.5 R:R gate vs T1 labelling | NOT ADDRESSED | User 9 Oct: keep 1.5, decide 15 Oct | T-347 (open) |
| ML A-015 | Families labelled PROVEN | NOT ADDRESSED | strategies.yaml:31-174 `status: PROVEN` | T-297 (open) |
| ML A-017, S-08 | Picks/equity scores uncalibrated | PARTLY | D-009 no conviction score; picks keep an UNCALIBRATED-labelled score; outcome evidence cards not built | T-297 (open) |
| ML H-007, L-002 | No conflict detection or arbitration across engines | NOT ADDRESSED | No cross-pathway CE/PE conflict check in ideas/service.py or signal_router.py | new K3 |
| ML H-008, L-001 | NIFTY ALERT path unreachable | SUPERSEDED/DECIDED | U1 8 Oct: NIFTY engine is a read-only context card (T-409, 06862fd); removal is in T-370 | T-370 (open) |
| ML L-004 | risk.yaml keys read by no code | ADDRESSED | Keys removed from risk.yaml; literal 1.003 stays in forecast.py:226 (context-only engine) | T-370 |
| ML L-MED | Calendar parsers, notifier unit, outcomes not scheduled, limiter | PARTLY | Limiter shared (T-413); 16 modules still read market_calendar.json; no notifier unit; outcomes job missing from batches.yaml | new C5 |
| ML O-001 | AI advice filter is three regexes | PARTLY | 57c2b39 adds rules; "guard redesign in the backlog after two DO-NOT-SHIP reviews"; bfc0498 desk guard | new K6 |
| ML O-002 | Cloud CLI path | ADDRESSED | cli_agents.py:42 defaults to local; test_provider_chain.py | — |
| ML O-003 | 'SUPPORTED' label overstates | NOT ADDRESSED | aiad intelligence/assessment.py:55 unchanged | new K6 |
| ML O-004..O-010 | No prompt hash/model digest, unbounded provider errors, dead skills | NOT ADDRESSED | Not found | new K6 |
| ML R-004 | MCP URL credential exfiltration | ADDRESSED | 7c7b224 + bc562e9; test_mcp_credential_allowlist.py | — |
| ML R-001/R-002, X-001, X-risk DNS rebinding, notifier route | Unauthenticated local mutating routes; AIAD edit-apply | NOT ADDRESSED | No token check found; aiad core/apply.py has no protected paths (the :3100 approval origin is gone) | T-367 (open) |
| ML R-010 | Env service URLs without loopback check | PARTLY | require_loopback in liquidity/observed/premarket; missing at picks.py:740, market_context.py:348, card_risk.py:31 | T-367 (open) |
| ML W5-1, W5-2 | MCP tool allowlist; REST token sent to MCP host | ADDRESSED | mcp_sse_client.py READ_ONLY_TOOLS refused before network, no token (bc562e9); test covers place_order | T-367 lists it: can close |
| ML W5-3 | Dead MCP fallback | NOT ADDRESSED | Still present | T-370 (open) |
| ML N-001..003, 005, N-WHY | 68 mutants survive | PARTLY | test_temporal_invariance.py, 04d951e; mutation floor informational only (release-gate.sh:114) | new K8 |
| ML N-OTHER | Perfect-quote stub, no notifier tests | PARTLY | autouse stub at orchestrator/tests/conftest.py:29-38 remains | new K8 |
| ML M-001 | NaN wedges the telemetry queue | ADDRESSED | market_observability/client.py:28,114; test_t374_reliability.py | — |
| ML M-002, M-013, Q-009, X-red2 freshness | Early exit only from the browser; old alerts; stale quotes | PARTLY | On-tick stops (T-421 df4b0e1), banner (T-394.3), picks tick_age None = STALE (picks.py:354); server-side early exit missing | T-366 (open) |
| ML M-003/4, M-005, M-006/7/8 | Loop blocking, quote polling, limiter, batch, health | ADDRESSED | test_t374_reliability.py; T-413 075985b | — |
| ML M-CRASH | Two live crashes unexplained | PARTLY | T-350 DONE (mitigations adedb9e, crash report tool); root cause still unknown | — |
| ML Q-008 | Gap through stop booked at the stop | PARTLY | Personal trades from fills (personal_trades.py:937); idea lifecycle books idea.stop (lifecycle.py:143,259) | new K4 |
| ML Q-005..14 | Gateway accepts wrong-side invalidation, ignores engine checks; equity cards approvable with no live price | PARTLY | signal_router.py:113 checks only positive prices; options.py:181 min() masks wrong side; EQUITY checks have no quote check | new C7, K4 |
| X-red2 x5 | Athena alert gate passes BUY with missing inputs | NOT ADDRESSED | ticker_intelligence_service.py:997-1022 defaults volumeRatio 1.0, empty trend = aligned | new C6 |
| X-data C1 | Closing-auction eligibility varies per symbol per day | NOT ADDRESSED | session_schedule.yaml treats every F&O stock as CM_CAS | new K2 |
| ML S-02, S-05, S-07, S-09, S-12 | Seed items | ADDRESSED | T-345 archived; MAZDOCK guard; option_guide.py:346-365 Black-Scholes repricing; early exit display-only; S-12 refuted (F-CLEAN) | — |
| ML S-OTHER | SEBI Research Analyst applicability | NOT ADDRESSED | User arranges a professional review | T-298 (blocked), D-29 |
| FV§1 (c) | Positive out-of-sample after-cost expectancy for one family | NOT ADDRESSED | No family positive (W3-J, W6) | T-297, T-211 |
| FV§5 | Personal trade tracking not audited | PARTLY | fills_basis, T-400, T-405..407 built; Console comparison pending | T-376 (open) |
| FV§5 | Live machine never examined | PARTLY | Daily read-only evidence assigned | T-429, T-430 (open) |
| FV§5 / §6 P2 | No real bid/ask history | PARTLY | Recorder stores NIFTY/BANKNIFTY chain bid/ask since 5 Oct (T-164); none for stock options | new K7 |
| FV§5 | Dependency CVEs unchecked | NOT ADDRESSED | No pip-audit/npm audit record found | new C9 |
| FV§6 P2 | Index options 10-year test | ADDRESSED | W6-index-options-10y.md (bc562e9): negative, loss is gross | — |
| FV§6 P2 | Futures-VWAP proxy | SUPERSEDED/DECIDED | User 8 Oct ~22:05: "NIFTY futures volume later if needed" | — |
| DL D-001 | Carry | SUPERSEDED/DECIDED | User 8 Oct: carry allowed; DECISIONS.md:19 still says intraday-only (stale) | new C8 (doc) |
| DL D-002 | No index volume/VWAP | ADDRESSED | T-364, approved 8 Oct | — |
| DL D-003 | Real exchange schedule | PARTLY | See the first row (leftover literals) | new K1 |
| DL D-004 | Primary-source rule | ADDRESSED | PROCESS.md:131; CLAUDE.md | — |
| DL D-005 | Remove regime layer | NOT ADDRESSED | Ledger status OPEN; regime still gates (risk.py:286) | T-371 (open) |
| DL D-006 | Personal limits not gates | ADDRESSED | REMOVED_CHECKS; advisory (0e28ac2) | — |
| DL D-007 | Remove dead code/config | NOT ADDRESSED | Work in progress, uncommitted (archive/, T-370-dead-code-candidates.md) | T-370 (open) |
| DL D-008 | No win rates/Kelly/STRONG BUY | ADDRESSED | bc562e9 | T-371 (leftovers) |
| DL D-009 | No conviction score; evidence from outcomes | PARTLY | Score labels removed; measured hit-rate cards need the outcome record | T-297 |
| DL D-010 | Personal analytics from read-only Kite | ADDRESSED | Performance.jsx equity curve/drawdown, TradebookImport.jsx; accuracy check open | T-376 |
| DL NOTES 8-9 Oct | Positional follow-up, 9 Oct alert-flow decisions | ADDRESSED | test_flash_positional_followup.py; fbead9b + test_user_decisions_2026_10_09.py | — |
| RV R-12 / RV-006 | Holiday-shifted expiries | ADDRESSED | T-377, 04d951e | — |
| RV R-14 / RV-007 | Expiry instant 15:40 | SUPERSEDED/DECIDED | X-deriv XD-007: keep 15:30; session_schedule.yaml:72 | — |
| RV R-15 / RV-008 | Stock options American | ADDRESSED | option_guide.yaml:6 says European | — |
| RV R-18 / RV-010 | Risk-free rate 6.5% | ADDRESSED | market_rates.yaml 0.052; all four yamls match | — |
| RV R-49 / RV-009 | Delivery NSE charge 0.00297 | ADDRESSED | costs.yaml:96 0.00307 | — |
| RV R-70 / RV-002 | NIFTY 50 constituents outdated | ADDRESSED | nifty50_constituents.json (50 rows, fetched 2026-10-06); legacy list instruments.yaml:100-135 remains | T-370 |
| RV R-71 / RV-004 | Sector labels | ADDRESSED | Official NSE industry from the same file | — |
| RV R-20, R-24, R-25, R-28 | Engine, phases, Insight session, batch close | ADDRESSED | bars.py:32, session.py:25, chain.py, jobs.py:61 all read the schedule | — |
| RV R-21, R-22, R-23 | 375 minutes; ideas/picks 15:30 | PARTLY | Literals in ideas.yaml:155, picks.yaml:24, selection.yaml:62, backtest.yaml:65 | new K1 |
| RV R-26 / RV-011 | Athena market state ignores holidays | ADDRESSED | market_state_service.py:64-104 | — |
| RV R-27 / RV-005 | Tracker rejects 15:30-15:40 F&O fills | ADDRESSED | manual_trades.py:27-62; personal_trades.py:155 | — |
| RV R-39 / RV-003 | Index frozen 15:15-15:35 | PARTLY | chain.py:64 index_frozen; UI pill; stop_check.py:87; spot-derived IV/delta only flagged, not marked unavailable | new K2 |
| RV R-33, R-34 / RV-012 | 2027 holidays; Muhurat times | ADDRESSED | Schedule returns UNVERIFIED, so no new alerts | — |
| RV R-31 | Freeze ends 15:45 vs F&O modification to 16:15 | NOT ADDRESSED | backtest.yaml:37 blackout ends 15:45 | D-02 (pending) |
| RV R-83 | SENSEX lot 25 from Jan 2027 | PARTLY | Comment only (instruments.yaml:74); live lot from Kite; SENSEX disabled | new K2 |
| RV R-86 | BSE F&O hours unverified | NOT ADDRESSED | No BSE/BFO era in session_schedule.yaml, yet T-415 makes SENSEX a staged index | new K2 |
| RV R-52 | Slippage uncalibrated | PARTLY | T-295 verified rates only; slippage not measured | T-294 |
| RV R-17, R-35, R-36, R-50 DP, R-60, R-64 | Unverified policy/model rows | NOT ADDRESSED | Labelled UNVALIDATED/UNCALIBRATED; no action proposed | — |
| T-377 acceptance | RULES-VERIFICATION.md has no WRONG/OUTDATED rows | PARTLY | 15 WRONG/OUTDATED cells remain (R-14, R-20..R-28, R-39 never updated after T-360) | new C8 |
