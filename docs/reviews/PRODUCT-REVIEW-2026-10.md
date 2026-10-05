# Product review 2026-10 — summary and decisions (T-232, R-076 … R-087)

Written by the PMO scribe on 5 Oct 2026 (night), branch `product-review-2026-10`. This page sits on top of seven
read-only reports in `docs/reviews/2026-10/` (01 architecture, 02 functional and acceptance, 03 performance,
04 UI/UX, 05 trading domain, 06 trade analysis, 07 product/PMO). Every finding is a ticket on `docs/BOARD.md`
(section "Product review 2026-10 — findings", T-260 onward; the workstream tickets are T-250 … T-256 and the Market
Minds engine T-240 … T-247). Decisions that only the user can take are D-01 … D-29 (section 6 and the board).

Status words used here are the board's: **IN REVIEW** means built in the working tree and waiting for an independent
review, the release gate and **your acceptance on the live machine**. Nothing in this release is DONE until then.
The review is decision support about the system's rules; it is not investment advice.

---

## 1. Executive summary (plain language)

**What is wrong**

1. **The system does not yet have an edge, and it said so itself.** On 5 Oct the risk gate blocked every idea (the
   engine's own targets are about 0.7 times its stop, the gate wants 1.5). All four option families lose after
   costs in MIA's own backtest. MIA's 67 traded legs on the day reached the first target before the stop 31 percent
   of the time, and about 59 percent is needed to break even. A random walk with these levels would do about 61
   percent, so the levels themselves are the problem, not luck. Today MIA is a **session monitor plus an evidence
   recorder**, not an alert service (reports 05, 06, 07).
2. **The core was not robust.** The NIFTY decision cycle only ran while a browser tab was open; log messages were
   thrown away (only a class name was kept); the journal and Operations events were deleted after 14 to 30 days with
   no archive; background workers died silently while `/health` said healthy; one Orchestrator dashboard tab
   downloaded about 18 MB a minute and froze the service for seconds at a time (reports 01, 03).
3. **The evidence loop was broken**, so nothing could be learned. After the first live session 0 of 67 entered ideas
   could be labelled; the nightly batch was stuck on 1 Oct. The Kite subscription ends about 4 Nov, so every evening
   lost is a session lost for good (reports 06, 07).
4. **Several screens told you wrong things:** the Personal trades page listed 18 closed trades as open and showed
   closed P&L at 3.3 times the true figure because it used Kite's day average; three pages gave three different
   day results; alerts were late (median 15 minutes) and 3 of 9 EXIT alerts were false; the index plan card said
   "rerun replay" and offered Approve on a watch; the page reopened in TEST mode; charts zoomed when you scrolled
   (reports 02, 04, 06).
5. **It was a process failure as much as a code failure:** 279 commits in 45 hours, 74 of them on the session
   morning, the feature that flooded your queue was committed three hours before the open, and nothing was ever
   accepted by you before it went live (report 07).

**What will be fixed now (one release, one pull request, branch `product-review-2026-10`)**

- Orchestrator core: server-side scheduler, supervised workers, real readiness, no event-loop stalls, gzip, SSE not
  polling, forwarding safety, atomic approval with stored verdicts (T-250, T-260 … T-263).
- Logs kept with message and traceback, journald sized for 120 days, archive-before-prune, nightly session bundle
  mirrored off the VM (T-251, T-264, T-265).
- Idea lifecycle and timeliness: one lifecycle per idea, alerts within about 90 seconds, outcome fields, a batch
  chain that fails loudly, index plan as an information card (T-252, T-266 … T-269).
- Your own trades built from fills, one server verdict, and **no stop is ever tightened to fit the budget**; the
  budget decides size (R-083; T-253, T-270, T-271).
- The existing Orchestrator page fixed for your complaints: wheel never zooms, large docked chart, newest on top,
  queue of ideas not events, Live by default, alert tiers, phone cards (T-254, T-272, T-273).
- Operations: freeze enforced in the tools, morning go/no-go, role guard, watchdog on readiness, a Windows-side WSL
  watchdog, fault drills, a browser test in the release gate, `docs/PROCESS.md` (T-255, T-274 … T-276).
- Athena page fixes (open-only trades, one set of totals, Portfolio broker state) (T-256, T-277) and the Market
  Minds signal engine in observe mode (T-240 … T-247).

**What needs your decision** (29 items, recommendations in section 6). Needed first: D-28 (engine gateway: observe
or submit, before the first live session), D-01 (Kite subscription after 4 Nov, before 20 Oct), D-07 (ban-list
source), D-02 (freeze and release rule), D-05 (confirm the T-229 values after one live session). Strategy items
(D-18 the 0.28/0.44 ATR levels, D-19 option buying as default, D-20 limits and capital, D-21 event days) wait for
about 20 labelled sessions; changing them now would mean tuning on one session.

**What is deliberately not in this release:** the Next.js Desk rebuild (needs your wireframe sign-off, D-25), the
backtest gate in enforce mode, any change to levels, targets, stops or limits (apart from R-083), time exits, new
strategies, AIAD features, and switching phone access on (your action, D-27).

---

## 2. Verdict per track

| Track | Verdict | Top findings | Where |
|---|---|---|---|
| 01 Architecture | Rules are careful and fail closed; deploy, rollback and export tooling is good. The **platform under the rules is not robust, self-healing or self-logging yet** (R-077). 16 ADRs, P0/P1/P2 work list | Browser drives the decision cycle (ADR-1); app log text discarded (ADR-3); no archive, 14 to 30 day deletion (ADR-4); unsupervised workers and a constant `/health` (ADR-2); runtime DB and token inside the checkout (ADR-5); four Kite clients (ADR-6); forwarding would send every old approval (D5); approval not atomic (ADR-9) | 01 sections 2-8 |
| 02 Functional and acceptance | **0 P0, 13 P1, 26 P2, 13 P3** (52 defects), 3 blocked areas. Stable layout and cross-site guards pass. R-071, R-075, R-080, R-081, R-082 not accepted | FT-01 P&L disagrees with verdict; FT-02 three day totals; FT-03 closed shown open; FT-05 TEST sticky; FT-06 index plan; FT-08 two lifecycles per idea; FT-10 false ban-list incident; FT-11 board drops rows; FT-13 LIVE after close; FT-14 portfolio | 02 sections A-D |
| 03 Performance | 14 budgets, 18 violations; **3 P0** | V1 `/history` every 2 s = 18 MB/min per tab; V2 sync SQLite inside async handlers (loop stalled 3.5 s); V3 `decision_evidence` grows with open tabs (180 MB on 5 Oct); no gzip (V5); journald 500 MB too small (V8); batch unit timeout 3 h versus 5.9 h backfill (V9) | 03 section 8 |
| 04 UI/UX | Four applications, 13 nav entries, one position drawn in five places; recommends one **Desk** in the Next.js shell. Existing page fixed first (step 0) | O-1 wheel hijack; O-2 chart small; O-3 queue lists events not ideas; O-4 index plan; O-5 phone table shows one column; alert tiers and budget; Session outcomes view | 04 sections 2-9 |
| 05 Trading domain | 16 rule changes, none applied in this release. 93 and 91 percent of retail F&O traders lose (SEBI); 52 percent hit rate is below the 61 percent baseline of the levels; break-even 64 to 69 percent; the limit stop is the wrong repair for oversize | Change 1 baseline beside every T1 rate (reporting, adopt); 2 stop tightening removed (R-083, done); 3 underlying-first; 4 live-quote liquidity blocking; 7 event gate; 8 certification minimums; 12 costs refresh; legal checks | 05 section 13 |
| 06 Trade analysis | MIA ideas lost in every family; alerts median 15 minutes late; exit management gave back about 27,000 rupees across 67 one-lot legs; the personal view is wrong for every re-entered contract; a correctly computed limit exit would have helped, as delivered it would not | F1 latency; F2 fills not day average; F5 stops moved away on adds; F6 rewritten ideas; F8 alert noise; F9 outcomes not computable at close; panel spec section 6 | 06 sections 1-7 |
| 07 Product / PMO | **No proven edge; evidence loop broken; process failure.** One PR only with a cut line; 31-item go/no-go; 14 decisions; freeze, WIP limits, Definition of Ready and Done | Cut and freeze list (AIAD, selector, portfolio pages, second Insight copy); roadmap R1 robust core, R2 one application, R3 evidence-based signals | 07 sections 0-8 |

---

## 3. Accepted ADRs (lead architect, final)

ADRs of report 01 are accepted as written, except that ADR-5, ADR-6 and ADR-7 are accepted as **direction** and
scheduled for the next release. In this release the existing Orchestrator page is fixed instead (WS-E).

| ADR | Decision | Status in this release | Ticket |
|---|---|---|---|
| 1 | Orchestrator owns its clock: supervised single-flight decision scheduler | Accepted, built | T-260 |
| 2 | One supervisor for every loop; `/health/live` and `/health/ready`; watchdog on ready | Accepted, built | T-261 |
| 3 | journald is the lossless log: JSON lines with message and traceback; Operations is an index | Accepted, in progress | T-264 |
| 4 | Nightly session bundle is the permanent record, mirrored off the VM; prune only after verify | Accepted, in progress | T-265 |
| 5 | Runtime state and secrets leave the checkout | **Direction, next release** | T-286 |
| 6 | One Kite market-data client (`mia-marketdata`) | **Direction, next release** | T-287 |
| 7 | One application: Next.js is the only shell, static dashboard retired panel by panel | **Direction, next release** (Desk needs D-25) | T-288 |
| 8 | Three backend processes for the trading core; boundary test in the gate | Accepted; test next release | T-289 |
| 9 | Approval is one transaction that records what the user saw | Accepted, being built | T-263 |
| 10 | Ideas keep state; incremental passes with `bar_time` and `detected_at` | Accepted; lifecycle part built | T-266 |
| 11 | Config versioned per session | Accepted, next release | T-289 |
| 12 | Machine role `live` or `dev` explicit | Accepted, in progress | T-274 |
| 13 | The user is told: system strip, audible alarm, Windows-side watchdog | Accepted; watchdog in progress, alarm tiers built | T-275, T-273 |
| 14 | T-225 gate design accepted, enforce stays off; index plan information-only decoupled from gate mode | Accepted, built | T-269 |
| 15 | T-229 `/monitor` is the single read model; verdicts computed on the server | Accepted, built | T-270, T-271 |
| 16 | One SQLite layer and numbered migrations | Accepted, next release | T-289 |

Other binding decisions: backtest gate stays `shadow`; no trading-value change except R-083; lists are newest first
(this supersedes the oldest-first choice in the T-229 design); Redis is declined for the engine (hot state in
process, SQLite and Parquet on disk); the RTX 5070 Ti is the single live and test machine; Telegram stays off.

---

## 4. Single-release scope → workstream → findings → tickets

All workstreams are built on this branch and are **IN REVIEW or IN PROGRESS**; none is DONE.

| WS | Scope | Finding ids | Tickets | State |
|---|---|---|---|---|
| A | Server-side scheduler, supervisor, readiness, event loop, gzip, SSE, forwarding guard, atomic approval | ADR-1 2 9, D3-D8, F12 F13 F15 F17, V1-V7 V10 V12 V16, FT-26 FT-27, P0-3 P0-4 P0-7 P1-4 P1-6 P1-14 | T-250, T-260 … T-263 | Built; ADR-9 in progress |
| B | Logs with message and traceback, journald sizing, archive-before-prune, nightly bundle, coverage tool | ADR-3 4, P0-1 P0-2 P0-5 P0-6, P1-3, V8 V10, R-077 | T-251, T-264, T-265 | In progress |
| C | One lifecycle per idea, timeliness about 90 s, outcome fields, batch chain and resumable backfill, index plan, `/ideas` payload | ADR-10 14, D1 D2, FT-06 FT-07 FT-08 FT-09 FT-10 FT-23 FT-27 FT-47 FT-48 FT-50 FT-52, V9, trade analysis F1 F6 F9, P1-9 | T-252, T-266 … T-269 | Built |
| D | Personal trades from fills, one server verdict, R-083 (no tightening) | FT-01 … FT-04 FT-37, trade analysis F2-F5, trading domain 3-5, change 2 and 5 | T-253, T-237, T-270, T-271 | Built |
| E | Existing Orchestrator page: chart dock, wheel, newest first, queue = ideas, watch card, tiers, phone cards, Live default | O-1 … O-20, FT-05 FT-16 … FT-22 FT-25 FT-26 FT-30, trade analysis F8 | T-254, T-233, T-234, T-272, T-273 | Built |
| G | Freeze in tools, go/no-go, role guard, watchdog on readiness, WSL watchdog, drills, browser gate, PROCESS.md | PMO 3.3, ADR-12 13, F6 F18 F19, P1-2 P1-5 P2-7, FT-45, T-224 | T-255, T-274 … T-276 | In progress |
| F (wave 2) | Athena page fixes | FT-02 FT-03 FT-04 FT-11 FT-12 FT-13 FT-14 FT-43 FT-49, A-1 … A-10 | T-256, T-277 | Built; sync_holdings fix done |
| H (wave 2) | Session outcomes panel (R-082) | trade analysis section 6 | T-236 | Planned, builds on T-267 |
| Engine | Market Minds signal engine, observe mode, family INTRADAY_44EMA_PULLBACK UNPROVEN | R-084 | T-240 … T-247 | Built; replay report in progress |

Known leftovers, each with a ticket: live liquidity quote at approval not wired (T-278); regime source for idea
evidence (T-279); strategies.yaml family block for the engine family (T-280); engine reconcile sample, lifecycle for
engine ideas, mid-bar restart can drop an undelivered signal (T-281); server-side LIVE labels after close (T-282);
keyboard navigation, server-side acknowledge/snooze, calendar pre-open mode (T-283); Athena chart wheel (T-284);
Windows-drive disk guard (T-285).

---

## 5. The cut line, and why

The user asked for everything in one pull request. That works as a **delivery container**, not as "all three
roadmap releases at once": R3 (evidence-based signals) is impossible by arithmetic (0 of 20 labelled sessions) and
R2 in full on an unstable core would repeat 5 Oct.

| Above the line (this release) | Below the line (ticket, next release or blocked) | Reason |
|---|---|---|
| Robustness, logs, evidence loop, lifecycle correctness, fills-based trades, R-083 | ADR-5 state out of the checkout (T-286), ADR-6 single Kite client (T-287) | Migrations that move the only copy of the record need rehearsal and a calm evening |
| Fixes to the existing Orchestrator page and Athena pages | Next.js Desk rebuild (T-288) | Needs your wireframe sign-off (D-25) and five clean sessions first |
| Observe-mode signal engine | Gateway submit mode, engine ideas lifecycle (T-281, D-28) | Approval-first and no unproven family in your inbox until you decide |
| Index plan information-only, gate in shadow | Gate enforce, new strategies, selection model, time exits (T-211, T-294) | Needs at least 20 labelled sessions and your decision |
| R-083 only | Any change to levels, targets, stops, limits, costs (T-294 … T-297) | One session is a tiny sample; changes go through T-187 with evidence |
| Process tooling and PROCESS.md | Phone access on (T-290, D-27), AIAD features (T-291, D-12) | New network surface or frozen areas during stabilisation |

Release conditions: independent review of every ticket, full release gate and browser test green, replay soak,
evening deploy only, previous known-good tag kept, rollback first. If the core items (WS-A, WS-B, WS-C) are not
green, the UI items are held back rather than the release slipping into a morning.

---

## 6. User decisions (merged and de-duplicated)

Sources: PMO D1-D14, T-225 D1-D8, T-229 D1-D5, UI/UX open questions, trading-domain changes, T-216 ban list,
T-228 operator group, Market Minds engine. Overlaps are merged (PMO D4 with T-225 D1; PMO D5 with T-225 D2-D4; PMO
D6 is T-229 D1-D5; T-225 D8 with trading-domain certification minimums). "Before" gives the release or event that
needs the answer.

| # | Question | Options | Recommendation | If not decided | Before |
|---|---|---|---|---|---|
| D-01 | Kite Connect after about 4 Nov (PMO D1) | renew monthly while validation runs; let it lapse and switch source; decide late October | Renew now | Evidence stops at about 20 sessions with none labelled; the live system loses its only source; selector work stays speculative | 20 Oct |
| D-02 | Change freeze and release rule (PMO D2, `docs/PROCESS.md`) | no deploy 08:30-15:45, one evening release, rollback first; lighter freeze; today's rule | As proposed | The next session can be changed under you again | Next release |
| D-03 | Approval queue may be empty until a family is proven (PMO D4, T-225 D1) | accept empty; show UNPROVEN ideas in a separate list; show all as today | UNPROVEN list in shadow, empty queue after enforce | You keep seeing dozens of ideas the system believes lose | Gate enforce |
| D-04 | Gate design (PMO D5, T-225 D2-D4) | staged families as ORB-class that must pass; no override on HELD; index plan information-only | Accept all three | Enforce path undefined (information-only already built) | Gate enforce |
| D-05 | T-229 values built without a decision: 30-minute actionable window, stock lapse after one session, 30-minute auto-link, closed rows linger, old pending rows lapsed, approved-waiting F&O only | confirm; change values; roll back | Confirm for one trial session | Lapse behaviour rests on values nobody approved | After first live session |
| D-06 | Time or session-end exit (PMO D7, T-222) | A keep; B Orchestrator `exit_by`; C horizon in Tracker; D max holding time | B in principle, cut-off from replay via T-187 | Intraday results include overnight gaps; not comparable with Liquide | R3 |
| D-07 | F&O ban-list source (PMO D8, T-216 User-Agent) | NSE archive file; browser-style agent; manual morning load | Archive file, else manual; gate stays fail-closed | List depends on someone noticing at 07:00 | Next batch window |
| D-08 | Independence of review (PMO D9) | same-family fresh reviewer plus gate plus your acceptance; add another model family for safety paths; you read safety diffs | Other family for safety and risk paths | "Reviewed" means a sibling agreed within the hour | Next release |
| D-09 | What "keep all logs" means (PMO D10) | indefinite session archive plus monthly second-disk copy; keep all in live DBs; fixed period | Archive plus mirror (`/mnt/d/MarketMind-archive`) | Hot DBs grow without bound or evidence is pruned | First bundle prune |
| D-10 | Stock (cash) ideas (PMO D11) | paper record only; keep in queue; stop | Paper record only | 229 stock rows, none approved: queue noise | Next release |
| D-11 | Operator access to runtime data (T-228; PMO D12 versus architecture P2-11) | `sudo -u mia`; operator in group `mia`, setgid dirs | Group `mia` (architect final; PMO accepts either) | Study commands need root | Next release |
| D-12 | AIAD freeze (PMO D13) | advisory, crash fix only; continue in parallel | Freeze until the core exits | Capacity leaks into the part with 32 failures and no session use | Next release |
| D-13 | Success metrics L1-L12, G1-G6 and role holders per release (PMO D14) | accept; change values | Accept | "Robust" stays a feeling | Next release |
| D-14 | Holdout recency (T-225 D6) | live statistics may include the 25 percent holdout without tuning; not | Yes | Live go/no-go uses data over 2.5 years old | Gate enforce |
| D-15 | Backtest data volume (T-225 D7) | 5-minute all symbols, 1-minute 2 years; less | As proposed, check disk | Backfill incomplete when the subscription ends | 4 Nov |
| D-16 | Certification thresholds (T-225 D8; trading domain section 10) | 30 trades start; 200 trades, 40 sessions, t of 3, trial ledger, rename PROVEN | Stricter minimums | A 30-trade interval is plus or minus 18 points | Gate enforce |
| D-17 | S6 intraday momentum (T-225 D5) | listed but disabled; enable | Disabled | None; stays off | R3 |
| D-18 | T-217 revisit: levels 0.28/0.44 ATR hit below the 61 percent random-walk rate | keep; replay candidate designs on at least 20 labelled sessions; change now | Replay first, change only via T-187 | Every idea stays BLOCKED or held | 20 labelled sessions |
| D-19 | Option buying as default vehicle (trading domain 1) | keep; underlying-first and choose vehicle by cost; cash vehicle | Measure the signal on the underlying first, SHADOW unchanged | Vehicle drag stays unmeasured | 20 labelled sessions |
| D-20 | Limits: capital, weekly and monthly brakes, limits for personal trades as information, per-trade limit versus per-lot risk (domain 2, change 10) | add as information; leave | Add capital and brakes as information | No account-relative limit; 20 entries against a limit of 2 | R3 |
| D-21 | Event-day filter values (domain 7) | fail-closed event gate; context only | Gate, you choose values | IV crush days enter as normal | R3 |
| D-22 | Index minimum days to expiry; stock E-4 (domain 8, change 13) | test 2/3/5; keep 2 | Default 3 until measured | Two-day options lose about a quarter of premium a day | 20 labelled sessions |
| D-23 | costs.yaml refresh (domain 9) | equity 0.00307 percent, futures block, measured slippage; leave | Accept | Small cost error stays | Next release |
| D-24 | Alert budget and tiers (UI 6.3, domain 11) | at most 6 interrupts an hour, dedupe 300 s; other | Accept | Alert fatigue returns | After first live session |
| D-25 | Desk rebuild sign-off (UI sections 4-9): wireframes, lanes, product name, server-side acknowledge/snooze | sign; change; keep current page | Sign after five clean sessions | T-288 stays blocked | T-288 |
| D-26 | To-approve cap or top-only rule; index plan contracts named in advance or at the break | cap 8 display only, naming at the break stated honestly; other | As stated | Queue length stays unbounded | Next release |
| D-27 | Phone access (R-075, T-231) | enable now; after TLS and read-only sessions; never | Keep off until the core exit criteria hold | Plain HTTP on Wi-Fi could approve | Enabling |
| D-28 | Market Minds engine gateway | observe (record and show only); submit (signals become UNPROVEN ideas in the inbox) | Observe for the first live session, submit after acceptance | Default stays observe | First live session |
| D-29 | Legal and terms checks (domain 12, T-298) | professional consult; ignore | Short consult | Sharing output or Liquide benchmark could breach terms | Any sharing |

Parked, no decision now: T-016 medium-term stops, T-119 option selling, T-199 activation wording, T-116 paid-AI
questions, T-118 knowledge question set. Dropped as written: T-229 batch 3 (replaced by T-288).

---

## 7. Acceptance: how you test this release on the live machine

Do the steps in order. Anything that fails: say so, and the previous known-good tag is one command away.

Evening of release (after 15:45, user present):
1. Click **Update MarketMind**. It must finish and print PASS from `marketmind verify`. If you try it before 15:45 it
   must refuse (T-274).
2. Run **Morning Check** (go/no-go screen). Expect: Kite state, services on one commit, SHADOW, forwarding OFF,
   recorder and snapshot timers armed, batch status, disk. Any red means run on the previous tag.
3. Open `http://127.0.0.1:3000` and the Orchestrator page. It opens in **Live**, not TEST.
4. Chart: scroll the page with the pointer over a chart; the page scrolls and the chart does not zoom. Ctrl plus
   scroll zooms. The docked chart is large enough to read at your screen size.
5. Open positions: the Orchestrator and Athena Personal trades show the same open count (no closed trade under
   Open); the same day result with its basis; newest on top.
6. Index plan card: names the CE and PE or states why not; no Approve or Reject.
7. Kill drill (once, after 15:45): `wsl -u root -- systemctl kill mia-orchestrator`; it must be back within 90
   seconds and leave an incident. Then stop WSL from Windows and confirm everything returns within 5 minutes.
8. Check the Engine strip: it reports READY or DISABLED with a reason (D-28: observe mode).

Next session (09:00-15:30, no changes in this window):
9. Leave **no** Orchestrator browser tab open for 30 minutes, then open one; the decision history has rows for the gap
   (the scheduler runs without you).
10. Entry alerts: note the time of two idea alerts against the chart; they should appear within about 2 minutes of the
    trigger candle.
11. Buy or sell as you normally would. The position appears within about a minute with levels; no TIGHTEN and no
    limit-stop alert appears; an over-budget position says how many lots fit or to skip, never a closer stop.
12. Alerts: no more than about 6 interrupting alerts an hour; repeats show as one line with a count.

After the close (16:15-17:30):
13. Evening study is published automatically; the session bundle exists and its checksums verify
    (`marketmind session verify`); the scoreboard is labelled for the day (not "0 labelled").
14. Open the board: T-250 … T-256 and T-260 … T-277 move from IN REVIEW to DONE only when you say each passed.

Record failures with the time and a screenshot in `evidence/daily_trades/<date>/`.

---

## 8. Process rules going forward (details in `docs/PROCESS.md`, written by another agent)

Proposed rules, binding once you confirm D-02 (requirements R-085, R-086, R-087):

- **No ticket without an R-id and a recorded reason**; PMO go-ahead before building; the architect decides how,
  final among agents; you alone decide trading rules, modes, forwarding and phone access.
- **Change freeze:** no deploy, restart, repair or config change 08:30-15:45 on trading days (the tools refuse); one
  release per day in the 15:45-20:00 window; rollback first, diagnose after.
- **Definition of Done:** tests plus the release gate on the exact commit, review by an agent that did not write the
  change, one replayed-session soak, deploy in the window, then **your acceptance on the live machine**. Until then
  the status is IN REVIEW, never DONE.
- **WIP:** at most 2 tickets IN PROGRESS and 5 awaiting you; if your queue is full, building stops and acceptance
  scripts are prepared instead.
- **Evidence rule:** no accuracy, hit-rate or rupee figure is quoted unless the evidence loop covered those sessions,
  and always with its no-skill baseline and sample size.
- **Intake:** every finding becomes one line (evidence path, severity S1 to S4, role), is triaged by the PMO twice a
  week, and gets an R-id and acceptance before it becomes a ticket.
- **Agents never:** place orders, change a trading rule, switch a mode, use the holdout, log in to Kite, deploy in the
  freeze, delete evidence, or mark your acceptance for you.
