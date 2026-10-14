# MarketMind reliability program: evidence reports

14 Oct 2026. Initial development increment T-740, `develop`, audit base `2b633255`.
This report is preliminary. The full request inventory is in
`marketmind-reliability-implementation.md`; source pointers there are inspection
targets unless explicitly verified. No production or broker service was accessed.

## Architecture and data flow review

Inspected `ideas/service.py`, `ideas/equity.py`, `session.py`, Signal Engine retention
code, the current collaboration policy, service responsibility matrix and Windows
market-data architecture notes. Some service responsibility prose is historical
(direct broker access, Fyers and unbuilt Tracker references); it cannot establish
current behavior. A full source-level boundary review remains pending.

Current inspection targets: Athena owns authentication; Signal Engine owns its
WebSocket queue/spool and 1m bars; Insight serves read-only market-data APIs;
Orchestrator owns setup decisions and gates; Tracker owns personal fills and
lifecycles; Replay Lab evaluates historical strategy evidence. These boundaries
must be verified across all active call sites before marking them authoritative.

## Reliability test report

Confirmed defect: `_load_prev()` filtered daily contexts with `session < today`
and returned the last ATR-ready row. Missing Monday history could use Friday
levels on Tuesday. Calendar verification was absent. `_warm_prev()` used
`setdefault`, retaining a cached missing reference even after backfill.

Implemented: require the immediately preceding session from the existing verified
calendar; fail closed on unavailable calendar coverage or missing ATR-ready data;
retry cached missing references during the worker-thread warmup. No new broker
call, storage migration or strategy threshold is introduced.

New deterministic tests cover weekdays, Monday, holiday, missing prior history,
unverified calendar, insufficient ATR history and recovery after backfill. On
the original code: **3 failed, 4 passed**. After the fix: all seven passed in the
combined run. Adjacent event-loop suite: **3 failed, 18 passed** combined, 42.30s.
Failures: `test_link_routes_never_freeze_the_loop`,
`test_reject_never_freezes_the_loop`, and
`test_no_sqlite_on_the_event_loop_during_inbox_monitor_and_decide_requests`.
Their fixtures fail at approval with `Already HELD_BACKTEST`; investigate gate
fixture evidence separately rather than disabling enforcement.

Focused regression plus directly affected event-loop check: **8 passed in 4.53s**.

Broader Orchestrator, Signal Engine, Tracker and T-297 certification baseline:
started, showed multiple failures by approximately 15% progress and was interrupted.
No full-suite totals or passing baseline are claimed. Uncompleted suites remain pending. Tests use synthetic fixtures, not market-session
evidence. Five consecutive actual clean sessions remain PENDING.

Residual reference limitations: special-session calendar completeness, corrected
already-valid cache invalidation, malformed OHLC/ATR validation and completeness
of historical daily rows still require audit. Exact session matching alone does
not prove every daily row is complete or economically correct.

## Strategy certification report

## 14 Oct follow-up baseline and per-instrument health

Bounded Orchestrator baseline: **649 passed, 12 failed**, 102.46s, stopped at the
declared 12-failure limit. Failures include legacy non-blocking backtest assertions,
approval/monitor fixtures lacking eligible evidence, and risk-check fixtures
lacking historical expectancy. This does not establish the remaining tests pass.
Data/Tracker/replay baseline: **1,005 passed, 8 skipped**, 58.41s. Skips remain
unverified, not successes. All runs were fixture-only.

T-741: collector previously used one received-batch timestamp and lifetime seen
counts; health could report READY when BBB never ticked while AAA remained active.
Unknown and malformed packets refreshed that timestamp. Four regressions failed
before implementation. Valid durably-spooled packets now populate per-instrument
receive/exchange ages and source; spool replay cannot establish live freshness.
The existing configured stale threshold applies independently to each instrument,
including required futures-volume tokens. Health names missing/stale instruments
and distinguishes session-invalid, reconnecting, partial, stale, unavailable,
recovering-gap, session-closed and live-data states from the process status.
Collector/watch/new regressions: **26 passed**, 2.97s. Affected collector/service/restart/watch validation: **43 passed**, 7.39s.
The silence watchdog drains queued valid receipts before evaluating age, avoiding
a false reconnect while a fresh batch is queued. No UI or deployment was changed; historical/live five-session evidence
remains pending. UI consumption of the new instrument map requires a scoped ticket.

## Strategy certification status (continued)

NOT CERTIFIED by this increment. Gate code already contains explicit missing,
stale, unmapped and unproven evidence reasons. Its existence does not verify all
metrics. Reconcile 200 trades / 40 sessions, 20 labelled-session research minimum,
25% holdout and five-session operational requirements without weakening them.
Actual option quotes, tradability, costs, holdout independence and after-cost edge
remain unverified. No claim of profitable CE/PE eligibility is made.

## Trade reconciliation report

Durable idea influence, idempotent broker-fill imports, partial fills, multi-day
holdings and gross/net charge separation remain pending source and fixture audit.
The historical examples in the request are not treated as verified broker data.
Contract/timing matches alone must never establish causal attribution.

## Performance and security report

Source confirms defaults: spool 3 days; Parquet ticks 30 days; 1m bars 400 days.
Runtime values and the archive policy require verification before changing any
retention or deleting data. No data or credentials were read, moved or removed.
Compose resource limits, single-writer enforcement, AIAD isolation, authenticated
internal communication, backup/restore and load behavior remain unverified.

## Release readiness report

No deployment or release approval. The first defect fix is implemented with
regressions; broader baseline was interrupted with failures and is not green. Read-only operational
readiness is not established by this work. Live feed/authentication, five sessions,
restart/recovery drills, backup validation, security/performance evidence and
strategy certification remain PENDING. The owner retains review and deployment
authority. No live broker access, order mutation, main push or deployment occurred.

## T-742 candle correctness evidence

Five of six new regressions failed on the original code. Same-minute open/close
now follow exchange timestamp order; closed minutes remain immutable. Higher
buckets require all expected closed minute slots. Explicit partial requests carry
`complete=False`; streaming flush records `incomplete_bucket` telemetry and does
not release partial buckets into completed series. The minute archive rejects
partial/higher-timeframe inputs rather than dropping their classification.
Underlying closed 1m data is preserved; no synthetic missing minutes are created.
Existing flush-test expectations changed because the old expectation incorrectly
called a four-minute bucket complete. 96 candle/store/scanner/service checks
passed in 3.78s. Broker packets without an exchange sequence cannot establish
ordering within an equal timestamp; that ambiguity remains. Volume reordering,
special-session schedule accuracy and live reconciliation still require audit.

## T-743 enforcement-era fixture repairs

Current committed policy makes historical expectancy blocking, unlike earlier
advisory tests. Tests now require BLOCK for adverse expectancy and UNAVAILABLE
for missing/insufficient history. Lifecycle fixtures explicitly supply labelled
synthetic eligible evidence to test approval/monitor mechanics; they do not
patch production configuration or certify strategies. The enforced no-override
gate tests run alongside these mechanics tests. Focused policy/lifecycle/event-
loop validation: **100 passed**, 92.48s. Full Orchestrator baseline rerun pending.

## T-745 durable personal attribution

Five new tests failed on the old code. Automatic and manual contract associations
now expose UNCONFIRMED influence. The explicit live-only classification endpoint
records CONFIRMED_IDEA / INDEPENDENT / UNCONFIRMED user decisions in existing link
history, bound to the expected position. BEGIN IMMEDIATE serializes classification
with other writers; repeats are idempotent. Relinking resets attribution, including
reusing a prior position ID. No original signal/event evidence changes. Temporary-
DB restart and API validation regressions pass: **19 attribution/monitor tests**,
18.65s. UI controls, classification of unmatched positions and per-fill adherence
analytics remain pending; this is not completion of all Tracker requirements.

Data/Tracker/replay rerun after candle changes: **1,014 passed, 8 skipped, 1 failed**,
59.57s. Remaining failure is the old session-close fixture's 60m assertion: it
supplies only 15:00–15:14, yet expected a complete 14:15–15:14 candle. Scope revised
to correct that assertion while retaining complete 5m/15m and final-1m checks.

## T-746 option evidence archive

The existing recorder saves bounded minute chain snapshots (not every full-chain
tick), and checksum-verifies archives before pruning; it already has restore
coverage. Audit found individual row contract identity/timestamp missing and
computed IV lacking a modelled label. Four metadata columns are added without
rebuilding existing data: tradingsymbol, instrument token, per-quote UTC time and
IV provenance. Existing legacy values remain NULL/unknown. Archive export and
restore carry new fields; old archives without them still restore as unknown.
Catalogue identity flows into option legs; IV inversion is explicitly labelled
MODELLED_FROM_QUOTE, never broker-observed IV. Three regressions failed on old
code; full Insight suite **129 passed**, 10.72s (includes legacy restore test).
Only temporary test databases were migrated; no live state was changed.

Broker reference checked 14 Oct 2026: historical continuous data documents NFO/MCX
futures day candles, not reconstruction of executable expired option quotes:
https://kite.trade/docs/connect/v3/historical/ . Stream depth and OI are documented
at https://kite.trade/docs/connect/v3/websocket/ . NIFTY candles cannot establish
actual historical option spread/fills. Missing option evidence remains a
certification blocker, not a reason to use modelled quotes as observed execution.

Full Orchestrator rerun: **3,034 passed, 25 skipped, 12 failed**, 589.70s. Remaining
failures and diagnostics retained in the fixture log; lifecycle fixtures still
missing eligible inputs and the rate-limiter timing test remain unresolved.

## T-744 research retention and deletion integrity

Three regressions failed originally. NIFTY minute candles are now protected by
default from ordinary retention; the engine protects every configured underlying
index. Tick retention remains 30 days and ordinary candles retain their current
400-day policy. Symlink/escaped targets are rejected before deletion. Delete
errors propagate; failed deletion cannot be reported as success. No deletion was
run on runtime data. **23 storage/service/restart checks passed**, 5.10s.
This preserves collected history; it does not manufacture ten years of data or
prove historical coverage. Storage capacity and backup drills remain pending.

## T-748 approval-boundary eligibility

Two new regressions proved raw/legacy PENDING_APPROVAL rows could be approved
with a written risk override despite absent eligibility or obsolete configuration.
The live enforced no-override path now refuses missing/non-ELIGIBLE records and
records whose configuration does not match the live gate configuration. Missing
or unreadable configuration fails closed. Work runs in worker threads and original
eligibility evidence is retained. **43 enforcement/lifecycle/attribution checks
passed**, 40.10s; remaining monitor fixture repaired, **11 monitor/guard checks
passed**, 27.00s. Further full regression and independent review remain required.
No statistical threshold, committed gate mode or order functionality changed.

## T-747 actual request pacing

A deterministic virtual-clock regression reproduces the shared-limiter failure:
reserved timestamps remained spaced, but a late wakeup let the next call proceed
immediately. Actual grants now update the next slot under the shared process lock;
async callers wait in a worker, not on the event loop. Endpoint-family intervals
are unchanged. **34 limiter/reliability checks passed**, 14.68s; after the final
single-clock delay-loop correction, **10 limiter checks passed**, 2.05s. This does
not prove broker/network latency or cross-container writer exclusivity. Shared
lock-directory deployment and measured API volume remain operational acceptance.

T-748 unreadable-version regression: **3 passed**, 9.29s. Missing eligibility,
obsolete configuration and unreadable live configuration all refuse a written
risk override without approving or altering the original inbox state.

## T-750 shared staged planner completeness

The Orchestrator's own staged premium helper (also used by replay) independently
called missing-minute buckets completed. Three regressions failed on old code.
It now deduplicates minute identities and requires five consecutive closed slots;
passing time and repeated rows cannot supply missing evidence. **57 staged/live-
replay regression checks passed**, 33.97s. No parameter or profitability claim changed.

## T-751 implementation-bound strategy evidence

The previous gate fingerprint covered configuration only: changing staged rules,
indicators, outcome logic or certification code could reuse an old cache version.
The fingerprint now includes named executable economic rules and authoritative
session/calendar/instrument reference inputs, using exact bytes and relative names.
Missing required source fails closed; identical relocated inputs produce the same
version. Certification reports include a separate implementation digest. Cached
config-only evidence is intentionally obsolete and must be regenerated; this does
not authorize another look at a spent holdout. Routing-only configuration remains
version-neutral. **88 fingerprint/certification/gate/approval tests passed**, 29.70s.
The source list must be maintained when new economic dependencies are introduced.
Full release verification and actual statistical certification are still pending.

14 Oct release preparation: T-749 fixed-clock mocked UI checks passed at all three viewports with unchanged new baselines (3 passed). T-752 immutable signal/fill comparisons and attribution UTC timestamp implemented; execution comparison, attribution and monitor regression checks: 25 passed. Full release validation and owner review pending. Owner requests all new feature changes included with urgent Desk/trade/chart fixes and authorizes main publication and Docker update. Local read-only feed reports connected ticks but UNVALIDATED_STRATEGY_DISABLED; no gate is relaxed.

T-753 root causes verified via sanitized local responses: idea scan IDLE with Kite credentials unavailable; two open personal positions have Orchestrator levels unreachable (ConnectError). Compose omitted Orchestrator shared-session mount and outbound network, and supplied ORCHESTRATOR_URL instead of PersonalTracker's ORCHESTRATOR_API_BASE_URL. Fix supplies read-only session, broker-read egress, correct internal API address and one host-backed limiter directory across four readers. Offline Compose suite: 21 passed. Broker GTT is currently not imported; do not interpret a missing MIA stop as proof no broker GTT exists. Kite age is quote age, not login age. Strategy remains UNPROVEN and disabled. No secrets or broker order writes used.

T-754: verified Kite GTT schema against https://kite.trade/docs/connect/v3/gtt/ on 14 Oct 2026. Added GET-only sanitized broker snapshot and exact exit-side/product/contract matching, active-state filtering, partial-quantity flag and separate trigger/limit prices. Display is separate from MIA rule stops and risk; no historical entry stop or financial metric overwritten. Broker/tracker focused suites: 41 passed; Desk mocked browser test: 3 passed at all three viewports with unchanged baselines. Trades render regression and full release checks pending. Local Windows-installed Vitest dependencies lacked the Linux Rollup module; complete precheck uses the established Linux dependency cache.

T-755 release regressions: enforced strategy eligibility correctly refused a legacy risk-override fixture with no eligibility; added labelled synthetic current-version evidence without changing override assertions (23 checks passed). New attribution POST and read-only GTT GET increase declared API inventory by two, from 386 to 388; updated ledger and exact count assertions. Board parser requires existing Task and Scope / acceptance headers; corrected reliability table and row placement (10 checks passed). Earlier complete precheck is RED, not release evidence.

T-756 live release closure: e035c49b published after PRECHECK PASSED (all) and RELEASE GATE PASSED; Docker source and client bundle verified. Actual feed: MARKET_DATA_LIVE, 217 LIVE instruments; two open positions each have two matching active broker GTT triggers. Further runtime checks exposed unconfigured INSIGHT_DATA_BASE_URL for Orchestrator catalogue/candles/quotes and Signal Engine warmup; Athena live prices also read ORCHESTRATOR_API_BASE_URL, and Tracker event delivery requires APPROVAL_INBOX_URL. PersonalTracker's Docker-origin guard omitted Orchestrator despite it owning levels/budget/events. Extended only exact orchestrator:8001 under Docker mode, preserving denial of credentials, other ports/hosts and URL suffixes. Audited reader-to-Compose mappings, added offline regressions: old code 2 failed/30 passed; corrected code 32 passed. No secrets or broker mutations used. Live closure pending updated release.
