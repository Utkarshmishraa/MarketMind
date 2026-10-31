# Approve = "I am acting on this, track it for me" (design, 18 Oct 2026)

Owner question (18 Oct 2026): *"there was this observe mode, do we still need that? we can keep the forwarding of
alerts off. Suppose I get an alert in the live session, I should be able to approve it so the system can keep a full
life cycle check on it dedicatedly, as it would mean I am relying on the information and am willing to invest."*

Status: design only. No code, config or board change was made with it. Tickets at the end are proposals.

---

## 1. What the trader will experience (plain language)

1. **An idea arrives** on the Desk under *To approve*, with its plan: entry, stop, targets and plan exit time. It sounds
   only as it does today (top-ranked ideas only). Nothing is sent to Telegram, and nothing is ever ordered.
2. **You press "Approve · track this trade".** This means "I am relying on this and may buy it." The same quality
   checks as today run first. If one fails, approval is refused, or needs a written reason. The idea moves to
   *Approved · waiting for your buy*, with a countdown ("waiting · 42 min left").
3. **You buy it in Kite.** Within about 20 seconds the Desk sees the fill on the same contract and says "Bought: now
   tracking against your plan". If it cannot tell which idea the fill belongs to, it asks you. You can also press
   "I took this" yourself.
4. **While you hold it**, the trade gets its own plan card. It shows the plan against what is happening now: your fill
   against the plan entry, the stop, the targets, how far you are towards the target or the stop (in R, never in
   rupees on the Desk), the time left to the plan exit, and any early-exit warning.
   - Stop near and target reached are quiet notices.
   - Stop hit, plan exit time and contract expiry are loud (CRITICAL, with sound).
   - If you are still holding some minutes after the plan said "exit", it reminds you once more, loudly.
   - It always uses ONE stop: the plan you approved (or your own Kite stop if you set one). You never get two
     different stop alerts for the same trade.
5. **You exit** (at the plan, or early). The trade moves to *Ended today*, with how it ended: plan stop, plan target,
   plan time exit, or "you exited early" (and what the plan did afterwards, clearly labelled "what the plan would have
   done"). One tap records the lesson: did I follow the plan, and if not, why. The evening review lists every tracked
   trade, plan against actual. Rupee P&L stays on the Review tab, as today.
6. **If you approve but never buy**, the approval lapses at the idea's end or at the session close. It shows under
   *Ended today* as "approved, not bought", quietly.
7. **If you buy something without approving it**, it is still watched as a personal position, with MIA rule levels and
   loud stop alerts, as today. If it matches an MIA idea, the Desk offers "Track with this plan" (owner decision O-3).
8. **Ideas you do not approve** are still followed silently for evidence (hit rates, evening outcomes). They never
   sound and never claim your attention.

"Observe mode" disappears as a word on screen. What is left is simply *approved (tracked for you)* against *not
approved (followed for evidence only)*. Signal-engine signals stay **watch only · not proven yet** until their family
has evidence (owner decision O-1/O-2).

## 2. Decisions needed from the owner

| # | Decision | Recommendation | What stays protected |
|---|---|---|---|
| O-1 | Drop "observe mode / observe-only" as user-facing words; the Desk shows *approved / not approved / watch only · not proven yet*. The signal engine's `gateway.mode: observe` stays as the technical switch | Yes | The safe default "signal engine is observe-only" keeps its meaning: engine signals still create no approvable item |
| O-2 | Should signal-engine signals become approvable? | **Not now.** A family becomes approvable only when the owner switches it on, after evidence: at least 20 recorded outcomes (`observed_signals.MIN_JUDGE_N`), the measured hit rate shown with n, and a backtest verdict. When switched on, its signals enter the same fail-closed gates as any idea | Fail-closed gates, the UNPROVEN label, `max_ideas_per_session: 3`. Research strategies S01-S03 stay never-approvable |
| O-3 | "Track with this plan" for a position bought **without** approving first (approval after the fill) | Yes, labelled "adopted after entry", and kept out of the approved-alert quality statistics | This changes what "Orchestrator approval comes first" means. It still comes first for anything MIA calls *its* trade, but it may follow your fill. Hard refusals (incoherent levels, a notice, unreadable config) still block it. Nothing is ordered |
| O-4 | A stop hit on an idea you did **not** approve drops from a visible ACTION notice to quiet INFO | Yes (approved ideas keep ACTION; held ones keep CRITICAL) | This changes the T-502 tier you accepted on 9 Oct. CRITICAL for held positions is unchanged |

Lead decisions (technical, owner informed): a tracked trade's stop and targets are the **approved plan's**. Your own
Kite stop wins when one exists. The Tracker's generic rule levels stay for unlinked personal trades only. Stock ideas
get the same tracking as options. The separate equity tracking engine in the Tracker is retired (one engine per job,
R-110).

Unchanged and not up for decision: no order is ever placed, modified or cancelled; Telegram forwarding stays OFF;
trading mode stays SHADOW; AI never approves, sizes or executes; alert-quality gates fail closed; personal limits are
advisory (D-006); demo and replay data are labelled.

---

## 3. How it works today (evidence)

**The three "observe / shadow" ideas are different things:**
- **Signal engine observe** (`core/config/signal_engine.yaml` `gateway.mode: observe`). `signal_engine/gateway.py`
  `signal_to_payload` stamps `gateway_mode`. `orchestrator/signal_router.py` `handle` records the signal as `observed`
  in `engine_signals` and creates no idea or inbox item. In `submit` it saves an UNPROVEN idea that goes through the
  normal inbox and gates. Research families (`RESEARCH_FAMILIES`) are always observe.
  - `orchestrator/observed_signals.py` (T-333 / R-098) tracks each observed signal live from LTP samples and records
    bar outcomes after the time exit (`observed_signal_outcomes`, T-560/T-953). Labelled "UNPROVEN · observe-only ·
    not approvable".
  - On the Desk they are `kind: 'observed'` rows in the *Watching* lane (`desk-model.js` watchRows ~502; copy
    ~1852).
- **Trading mode SHADOW** (`config/risk.yaml` `mode`, effective value from env `ORCHESTRATOR_TRADING_MODE`):
  "calculate everything, send no Telegram trade alerts". `inbox.forwarding_enabled()` / `pending_forward` keep
  approved rows `NOT_FORWARDED`.
- **Research SHADOW** (`config/research_strategies.yaml` `stage: SHADOW`): strategy_lab, never approvable.

**Approval** (`orchestrator/ideas/router.py`):
- `approve`: it lapses a stale item first (`monitor.check_before_approval`), refuses `INFO_ONLY`, gates
  `HELD_BACKTEST` behind an override, then re-annotates fresh (`annotate_gate`).
- `approval_decision` (T-362, fail closed) returns REFUSED (a notice, `INVALID_LEVELS`, no live option quote, a hard
  risk-gate FAIL, unreadable risk.yaml) or OVERRIDE (BLOCK or UNAVAILABLE needs a written reason of at least
  `min_override_chars`).
- `decision_snapshot` stores what you saw (levels, gate verdicts, quote and its age, config and code versions) in the
  approval row.
- `Inbox.decide` (`orchestrator/inbox.py`) is a compare-and-swap PENDING_APPROVAL → APPROVED/REJECTED with
  `history_json`.
- Stock ideas also write an `equity_handoffs` outbox row in the same transaction.

**After approval: two different paths.**
- **Options:** `monitor.create_link_on_approval` creates an `idea_position_links` row `WAITING_ENTRY`, live only, for
  `config/ideas.yaml monitoring.link.categories: [OPTION_IDEA]`.
  - `_lapse_waiting` moves it to LAPSED at session close, when the idea stops being actionable, or when the contract
    is gone.
  - `_auto_link` makes it ENTERED on an OPEN BUY Kite position on the exact tradingsymbol in the same session (or one
    opened up to 30 min before approval). An ambiguous fill goes to a chooser. A lapsed link is revived for a buy made
    while it was waiting.
  - `_close_links` makes it CLOSED when the position closes.
  - Routes: `/links/{id}/enter` ("I took this"), `/skip`, `/unlink`, `/attribution`.
- **Stocks:** no link. `api.py deliver_equity_handoffs` posts to the Tracker's `/api/equity-ideas`, and
  `trade_tracker/monitor.py poll_equity_once` runs its own price lifecycle (target, stop, expiry) on
  `tracked_equity_setups`. **No Desk view reads it.** The Desk's waiting row hard-codes `exchange: 'NFO'`
  (`desk-model.js waitingRow`).

**Lifecycle tracking today:**

| | Unapproved idea | Approved, waiting | Approved and entered (linked) | Bought without approval (personal) |
|---|---|---|---|---|
| Idea lifecycle events (target / stop / trail / time exit, `ideas/lifecycle.py`) | yes, every idea (evidence) | yes | yes | n/a (a match hint only) |
| Alert tier (`alert_budget.tier_of`) | INFO; **ACTION for an activated idea's STOP_HIT** (`is_activated_idea_alert`, no approval check) | same as unapproved | **CRITICAL** stop / time / expiry exit (`mark_held_ideas`, `held_link_id`) | CRITICAL STOP_HIT / PLAN_EXIT_REACHED; ACTION STOP_NEAR / targets (`trade_tracker/personal_trades.py ALERT_CLASS`) |
| Position levels | none | none | **Tracker's generic rule levels from the fill** (`POST /api/orchestrator/levels` → `ideas/levels.py levels_for`), not the approved plan | Tracker's rule levels; an approved idea's stop on the same contract is shown as "idea stop (not yours)" (`monitor.inherited_idea_stop`) |
| Early-exit warnings (`ideas/early_exit.py`) | no | no | yes (active rows) | yes |
| Desk lane | To approve → Ended today | Approved · waiting (options only) | Active ("MIA idea · linked") | Active ("personal") |
| End of day | session outcomes (`session_outcomes.py`) | link state in the journal | `execution_comparison` (fill vs signal), journal | Review · closed trades |

**The Desk P&L rule:** owner Q3, 9 Oct (T-612.7). The Desk face shows no P&L figure: rows show the Tracker's
`r_multiple_now` (`desk-model.js positionRow`), and the strip has no P&L pill (`desk-v2.js` ~257, ~776). Closed legs
are never Desk rows; their gross P&L is on Review (`closedRows`). The case file does show a rupee *risk* figure ("At
current stop"), which is risk, not P&L. This design keeps that rule.

**The lesson journal:** `ideas/journal.py add_process_entry` and the table `idea_process_journal` exist, and
`session_outcomes` reads them. **No API route or UI writes them.**

### Gaps this design closes
1. **G1 Two stops, two alerts for one trade.** A linked trade is alerted on the Tracker's own rule stop (recomputed from
   the fill) *and* on the idea's stop (CRITICAL via `held_link_id`). This is T-1005, and against R-109.
2. **G2 Stock approvals are invisible.** They have no link, no waiting row, and are tracked by a second engine in the
   Tracker (R-110).
3. **G3 Two link records.** The Orchestrator's `idea_position_links` and the Tracker's `personal_idea_link_events`
   (annotation only).
4. **G4 Unapproved ideas are treated alike.** A stop hit is ACTION whether or not you approved the idea, so approving
   does not change what you hear before entry.
5. **G5 No end-of-trade discipline.** A close records only "position closed": not whether you followed the plan, and
   no lesson entry.

---

## 4. Design

### 4.1 States (one record: the existing `idea_position_links` row; no new table)

```
 idea card (PENDING_APPROVAL) ──reject──> REJECTED ─────────────────────────────┐
     │ approve (fail-closed gates, snapshot)                                     │
     v                                                                           v
 WAITING_ENTRY ──lapse (idea ended / session close / contract gone)──> LAPSED  Ended today
     │   └──skip──> SKIPPED                                                      ^
     │ fill seen in Kite (auto, exact contract) or "I took this"                 │
     v                                                                           │
 ENTERED  (managed: plan stop / targets / plan exit / early-exit / reminders)    │
     │ position closed in Kite                                                   │
     v                                                                           │
 CLOSED + close_kind (PLAN_STOP | PLAN_TARGET | PLAN_TIME | EARLY_EXIT | AFTER_PLAN_END) + lesson ─┘
 personal fill (no approval) ──"Track with this plan" (O-3)──> ENTERED (basis MANUAL, history "adopted after entry")
```
- *Managed* is ENTERED; it needs no new state.
- The revival of a lapsed link for a buy made while waiting stays.
- An unlink goes back to WAITING_ENTRY, as today.

### 4.2 What is shown and heard

| Moment | Desk shows | Sound / tier |
|---|---|---|
| New idea | To approve row, plan levels, gate result | as today (`new_idea_sound: top_ranked`) |
| Approved | Waiting row: plan, "waiting · N min left", buttons *I took this* / *Skip*; options **and stocks** | none; toast "Tracking: waiting for your buy" |
| Plan fails before you buy (stop / invalidation while waiting) | the waiting row turns "plan failed, do not enter"; the link lapses | ACTION (only for approved ideas, O-4) |
| Fill detected | Active row "MIA trade · tracked", plan card in the case file | ACTION, quiet: `ENTRY_DETECTED` (new kind) |
| Managed | R now, distance to the plan stop and T1, time to plan exit, early-exit causes, quote age / STALE | STOP_NEAR, targets, early exit = ACTION; stop hit, plan exit, expiry = CRITICAL (as today, **one alert per trade**) |
| Still holding after the plan said exit | banner "plan exit passed N min ago" | CRITICAL re-fire once (alert service ESCALATE; minutes UNCALIBRATED, in `config/alerts.yaml`) |
| Closed | Ended today: "closed · plan target / early exit …", R achieved against the plan, the counterfactual plan result labelled COUNTERFACTUAL | INFO, plus a one-tap lesson prompt |
| Lapsed / skipped | Ended today "approved, not bought" | INFO |

### 4.3 What dedicated tracking adds beyond today
- **One plan per trade.** For a position with an ENTERED link, `levels_for` returns the idea's current levels (stop
  after trails, targets, plan exit) with `basis: APPROVED_PLAN`. The Tracker's own `stop_source` precedence is kept,
  so your own Kite stop still wins. The Tracker's other code is unchanged; it still asks the same endpoint. This
  closes G1 and gives one STOP_NEAR / STOP_HIT for the trade, keyed on the link (the subject key of T-1005).
- **A plan card** in the case file *My trade* step: the plan (from the stored `decision_snapshot.levels`, so it is
  what you approved) beside now (fill, current plan stop, R now, time left). No rupee P&L on the Desk.
- **Exit discipline:** the plan-exit reminder re-fire, and the close classification `close_kind`, computed when the
  link closes from the idea's events against the position's `closed_at`.
- **Lesson:** `POST /api/orchestrator/ideas/{idea_id}/journal` → `journal.add_process_entry`. It records "followed
  plan" yes or no and a reason code from the fixed `FAILURE_CODES` list; it is live only and refused for remote
  (read-only) clients like approve. The evening review lists the tracked trades with plan against actual.
- **Quieter unapproved ideas** (O-4). Approval becomes the thing that turns attention on.

### 4.4 Which alerts can be approved
- **Ideas** (OPTION_IDEA, STOCK_IDEA entry events): yes, as today, through the fail-closed gates. STOCK_IDEA now
  also gets a link (`config/ideas.yaml monitoring.link.categories: [OPTION_IDEA, STOCK_IDEA]`, exchange NSE, BUY only;
  the SELL path is already refused).
- **Signal-engine signals:** not now (O-2).
  - For: they are the owner's own rules, and making them approvable gives dedicated tracking.
  - Against: the family is UNPROVEN and uncalibrated, and the evidence is still thin (T-560 found the early observed
    outcomes were empty). Approving says "I rely on this", and the system should not invite that before it can show
    a measured hit rate.
  - The path exists: per-family `submit` after evidence. Today `gateway.mode` is global, so a per-family switch is
    the "Later" ticket in section 5.
  - Meanwhile, a fill that matches an observed signal is watched as a personal position. The hint "matches observed
    signal (unproven)" shows the signal's levels as reference only.
- **Notices, the index plan, picks and watchlists:** never approvable, as today.

### 4.5 Data model and API (minimal, reuse)
- `idea_position_links`: one numbered migration (`ideas/persistence_migrations.py`) adds `close_kind TEXT`, nullable.
  No CHECK change: adoption uses basis MANUAL plus a history note.
- `ideas/levels.py levels_for`: an ENTERED-link lookup by position (tradingsymbol + position id), returning the plan
  levels with their basis.
- `alerts/`: subject key = `link:<link_id>` for idea and Tracker facts about a linked position (T-1005). New kinds:
  `ENTRY_DETECTED` (ACTION, no sound) and `PLAN_EXIT_OVERDUE` (CRITICAL). Both are registered in
  `config/alerts.yaml`, `settings_registry.yaml` and `alerts-fx.js` (the `test_t905_alert_types.js` guard).
- `alert_budget.is_activated_idea_alert`: ACTION only when the idea has a WAITING_ENTRY or ENTERED link (O-4).
- New routes: `POST /ideas/{idea_id}/journal`, and `POST /links/adopt` (O-3: runs `approval_decision` on the matching
  inbox item; REFUSED blocks it; the stored snapshot says "after entry").
- Retire after stock links are live: `equity_handoffs` delivery and the Tracker's `/api/equity-ideas` and
  `poll_equity_once` (history kept, nothing deleted from the database). Retire `personal_idea_link_events` as a second
  link record: the Tracker reads the Orchestrator link instead.

### 4.6 UI touch points (desk v2, Claude lane until its rebuild)
- `desk-v2.js` / `desk-model.js`:
  - the Approve label and confirm text;
  - `waitingRow` (any exchange, countdown);
  - `positionRow` (the "MIA trade · tracked" sub-line);
  - the case file *My trade* plan card;
  - *Ended today* rows with `close_kind` and the lesson tap;
  - the "Track with this plan" action on a personal row that has a `hint`;
  - the wording "watch only · not proven yet" for observed rows.
- The Next.js Trades page (Codex lane) may later show a "tracked" badge; it is not needed for phase 1.

### 4.7 Risks
- **Wrong auto-link.** The exact-contract match and the ambiguity chooser exist; stocks add a CNC/MIS product check.
  `unlink` undoes a wrong link.
- **Fill latency** is about 3 s (Tracker) plus 15 s (Desk poll), and Kite outages give WATCH_LOST. The waiting row
  says "not seen yet", never "not bought".
- **Plan stop against your own stop.** Precedence is explicit and shown: your Kite stop, then the plan, then the rule.
  A change in the levels basis is a recorded `USER_STOP_MOVED`-style event, so a silent switch cannot hide.
- **Adoption used to dodge the gates (O-3).** Adoption never rewrites a verdict. Adopted trades are labelled and
  excluded from approved-alert statistics, and REFUSED stays refused.
- **Alert noise.** One alert per trade, quieter unapproved ideas, and one re-fire only. CRITICAL is never suppressed.
- **Testing.** The dev machine never logs in to Kite, so everything is tested on Tracker fixtures with a fixed clock.
  Deploys respect the 08:15-15:45 freeze, and one full gate runs per release.

---

## 5. Proposed tickets (small; each: files, acceptance, test)

Test commands follow `docs/COMMANDS.md`: pytest under WSL with
`cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider <file>`;
the Desk browser suites are `node tests/e2e/<suite>-ui.cjs`.

**Phase 0: owner.** O-1 to O-4 (section 2).

**Phase 1: server (Claude)**

| # | What | Files | Acceptance | Test |
|---|---|---|---|---|
| AT-1 | A linked trade is tracked on the approved plan's levels | `orchestrator/ideas/levels.py`, `ideas/monitor.py` (lookup helper) | An ENTERED-link position gets `basis: APPROVED_PLAN` stop / targets equal to the idea's current levels; an unlinked position is unchanged; your own stop still wins | new `orchestrator/tests/test_at1_plan_levels.py` (fails on old code) |
| AT-2 | One alert per tracked trade (= T-1005) | `orchestrator/alerts/service.py`, `alerts/model.py` | A linked idea STOP_NEAR and a Tracker STOP_NEAR give one `alert_id` | `orchestrator/tests/test_t911_alert_service.py` + a new case |
| AT-3 | Stock ideas get a waiting / entered link | `config/ideas.yaml` (link.categories), `ideas/monitor.py _auto_link` (exchange NSE, product), `settings_registry.yaml` | Approving a STOCK_IDEA creates WAITING_ENTRY; a NSE BUY fill links it | `test_t229_inbox.py` + a new stock case |
| AT-4 | The close records how the trade ended | `ideas/persistence_migrations.py` (close_kind), `ideas/monitor.py _close_links`, `ideas/store.py` | The five close kinds are derived from idea events against `closed_at`; UNKNOWN when data is missing, never guessed | new `test_at4_close_kind.py` |
| AT-5 | A lesson entry can be written | `ideas/router.py` (POST journal), `ideas/journal.py` | Live only; remote clients refused; reason codes only from `FAILURE_CODES`; shows in session outcomes | `test_t494_persistence.py` + a route test |
| AT-6 | Plan-exit overdue reminder | `alerts/service.py`, `config/alerts.yaml`, `settings_registry.yaml`, `dashboard/alerts-fx.js` | A position still open N min after the plan stop or exit re-fires CRITICAL once; it never fires for an unlinked position | `test_t911_alert_service.py`, `core/tests/test_t905_alert_types.js` |
| AT-7 | Entry detected notice | `ideas/monitor.py _auto_link` reports a fact, `config/alerts.yaml` | ENTRY_DETECTED ACTION alert without sound on auto or manual enter | `test_t502_alert_policy.py` + a case |
| AT-8 (O-4) | Unapproved idea STOP_HIT goes to INFO | `orchestrator/alert_budget.py`, `config/alerts.yaml` comment | ACTION only with a WAITING_ENTRY/ENTERED link; held stays CRITICAL | `test_t502_alert_policy.py` |
| AT-9 (O-3) | Adopt the plan after a fill | `ideas/router.py` (`/links/adopt`), `ideas/store.py` | Runs `approval_decision`; REFUSED → 409; the snapshot says "after entry"; excluded from approved statistics | new `test_at9_adopt.py` |
| AT-10 | Retire the Tracker equity engine and the second link record (after AT-3 has been live for a week) | `orchestrator/api.py`, `trade_tracker/api.py`, `trade_tracker/monitor.py`, `trade_tracker/personal_trades.py` | No caller of `/api/equity-ideas`; history readable; a guard test | `tests/ops` guard + Tracker tests |

**Phase 2: Desk (Claude lane, desk v2)**

| # | What | Files | Acceptance (FUNCTIONAL + UX) | Test |
|---|---|---|---|---|
| AT-11 | Approve label, waiting row for any exchange with countdown, "MIA trade · tracked" | `dashboard/desk-model.js`, `desk-v2.js` | Stock and option waiting rows; the countdown follows the fixed clock; a trader sees "waiting · N min left" at 1366x768 | `tests/e2e/desk-v2-c-ui.cjs` + a model unit test |
| AT-12 | Plan card in *My trade* | `desk-model.js caseSteps`, `desk-v2.js` | Plan against now; R, no rupee P&L on the face; stale quote marked | new `tests/e2e/approve-track-ui.cjs` + baseline with reason |
| AT-13 | Ended today close kind + one-tap lesson | `desk-model.js`, `desk-v2.js`, `desk-review.js` | A lesson is posted once and shown; fails on old code | `approve-track-ui.cjs` |
| AT-14 (O-1/O-3) | Wording "watch only · not proven yet"; "Track with this plan" on matching personal rows | `desk-model.js` (observed copy, hint), `observed-panel.js` | No "observe mode" string on the Desk; the adopt button only where a hint exists | `test_t333_observed_ui.py`, `approve-track-ui.cjs` |

**Later (O-2):** a per-family gateway switch (`signal_engine/config.py`, `gateway.py`, `signal_router.py`), allowed only
with an owner approval reference in the config, as `research_strategies.yaml` requires today.
