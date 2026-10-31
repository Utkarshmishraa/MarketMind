# T-1722: should held cards lapse? (research and recommendation, no rule change)

Status: RECOMMENDATION for the owner. Nothing in the approval rules is changed by this document.
Written 24 Oct 2026 (Saturday) from the code at develop c3a29d59, a read-only copy of the live orchestrator database
(last row 23 Oct 15:03 IST) and three read-only GETs of the live `/api/orchestrator/inbox?mode=live&limit=200`.

## 1. The question in plain words

When the backtest gate holds a card (status `HELD_BACKTEST`: the family loses money after costs in the backtest), the
card is never deleted, never lapses and stays "approvable with a written reason" for ever. A normal card waiting for a
decision (`PENDING_APPROVAL`) stops being approvable 30 minutes after its entry signal or at the end of the session,
whichever comes first. Should a held card stop being approvable at the same time, and should old held cards stop
filling the Desk's inbox read?

## 2. What the history says the intent was

- **Owner, 22 Oct ~15:00** (docs/DECISIONS.md, T-1357): "families whose backtest expectancy after costs is negative
  are held from sound and To decide, shown in a visible 'Held by backtest' section with the numbers; everything else
  unchanged." The build note adds: "later events of a held idea are held too" and "a held card is approvable with a
  written reason (`allow_override: true`), consistent with the thin-contract decision".
- **Owner, 22 Oct ~11:30** (thin contracts, same file): a reason-gated card is "an entry card ... approvable only with a
  written override reason like any other overridable gate BLOCK". It is still an entry card with the entry card's
  rules; the reason only replaces the gate's yes.
- **T-1578** (24 Oct): held cards wrongly said "not approvable"; fixed so the Desk shows the reason box.
- **T-1605** (24 Oct): a held option card needs the same fresh live quote as a pending one before approval.
- **T-1580** (24 Oct, DONE): reason-gated cards are shown in "Decide now" ("Take with care"), not in a folded lane.
- **T-1588** (held paper track): every held idea is scored on paper; it finds held ideas by their entry inbox rows
  being `HELD_BACKTEST` (`orchestrator/held_track.py` `held_ideas`: an entry row in any other status marks the idea
  "released" and drops it from the track).
- **T-1594** (day review): the after-market review labels a card "held" from the same status
  (`orchestrator/day_review.py` `_STATUS_STATE`).
- **T-1703** (24 Oct) already notes the cost: "held cards never lapse, so every build decoded every held row ever
  stored"; it narrowed only the `/monitor` held lane to today.
- The ticket text named T-1543; that ticket is the F&O pre-open era (unrelated). The held-card history is T-1357,
  T-1578, T-1580, T-1588, T-1605 and T-1703.

**Reading of the intent.** Every decision describes a held card as a pending card without the sound: the same card,
with the same checks, plus one written reason. None of them asks for a held card to stay approvable after the window
a pending card has. The "never lapses" behaviour is an omission, not a decision: the lapse sweep selects only
`PENDING_APPROVAL` rows (`orchestrator/ideas/monitor.py` `_sweep`, `lapse_reason`, `check_before_approval` all return
early for any other status).

## 3. Measurements (read-only)

Database copy, all rows (2,578): `LAPSED` 1,502, `HELD_BACKTEST` 639, `ALERT_ONLY` 437, no `APPROVED` or `REJECTED`
row ever. All 639 held rows are from one session (Fri 23 Oct, the first full day of `enforce_negative`), so the store
grows by roughly 600-650 held rows per session.

Rows of 23 Oct by kind of event:

| status | entry (NEW_IDEA, IDEA, ACTIVATED, WATCHLIST) | exit / notice events | APPROACHING |
|---|---|---|---|
| HELD_BACKTEST | 354 | **285** | 0 |
| LAPSED | 50 | 93 | 44 |
| ALERT_ONLY | 0 | 102 | 0 |

The same exit and notice events of a not-held idea are lapsed at the end of the session ("lapsed: end of session",
90 rows); the held ones stay.

Live `GET /api/orchestrator/inbox?mode=live&limit=200` (the Desk's `deskInbox` dataset, polled every 60 s,
`core/web/hooks/query-core.ts`), Sat 24 Oct ~13:45 IST:

| | rows | body bytes | share |
|---|---|---|---|
| HELD_BACKTEST (all from Fri) | 144 | 1,046,185 | 93 % |
| LAPSED | 37 | 51,939 | 5 % |
| ALERT_ONLY | 19 | 30,704 | 3 % |
| whole body | 200 | 1,118,650 | |

Time: 0.89 s for the first read, 0.10 s for the next two (the unchanged body is reused). A held row carries the full
annotation (payload, backtest block, approval, risk gate, sizing, display quote, liquidity) because `HELD_BACKTEST` is
in `FULL_STATUSES` (`orchestrator/ideas/router.py`): about 7.3 KB per held row against about 1.4 KB for a lapsed row.
Every full option row also joins the one batched Kite quote request per annotate call.

What the Desk does with those rows: nothing. The React Desk and the Charts list use this read only for
`decidedEntriesToday` (`core/orchestrator/dashboard/desk-rows.js`), which keeps today's rows only; the held lane comes
from `/monitor`, which already reads today only (T-1703). On Saturday all 144 held rows are fetched, annotated, sent
and thrown away by the client.

What the approval state of those 144 rows says (the `approval` block the server sends):

| event type of the held row | rows | state on Saturday |
|---|---|---|
| TRAILING_STOP_HIT, STOP_TRAILED, IDEA_EXPIRED, STOP_HIT, TARGET_1/2/3_HIT, IDEA_CANCELLED | 115 | **OVERRIDE** (approvable with a 10-character reason) |
| ACTIVATED, IDEA, WATCHLIST, NEW_IDEA | 29 | REFUSED (market closed, no live quote) |

Two findings follow:

1. **Exit notices of a held idea are approvable (defect, separate from the lapse question).** `approval_decision` adds
   the held override line for any event type of a held row; only `APPROACHING` is in `idea_gate.not_approvable_events`.
   A not-held exit notice is never approvable (it is `ALERT_ONLY` or lapses at the close). Approving a "stop hit" or
   "target 3 hit" card records an approval of nothing. This is a correctness fix (the I-003 rule "a notice is not an
   entry; it cannot be approved" already exists), not a change of the owner's held-card decision.
2. **On Monday in session, Friday's held entry cards become approvable again.** The entry rows are refused on
   Saturday only because the market is closed (`market_session` FAIL) and there is no live quote. At Mon 09:15 the 354
   Friday held entries are 66-72 hours old; once a fresh quote arrives and the risk gate passes, each of them is
   "approvable with a reason" although its setup, levels and the idea behind it ended on Friday (a pending card of the
   same idea lapsed 30 minutes after its signal).

## 4. Options

### A. Lapse held cards exactly like pending cards (status becomes LAPSED)
The sweep and the approval check run `lapse_reason` on `HELD_BACKTEST` rows too and store `LAPSED`.
- Gain: one lapse rule for every card; old held cards are never approvable; the inbox body falls like option C.
- Cost: the status that marks "held" is lost. The held paper track (T-1588) would treat every lapsed held idea as
  "released" and drop it, the day review (T-1594) would show "Expired before you decided" instead of "held", the alert
  facts (`NOT_ALERT_STATUSES`) and the version watch read the status too. Each reader would need a second marker:
  several files, and two ways to say "held".
- Verdict: not recommended.

### B. Keep N sessions, then lapse or hide
- Gain: bounded growth.
- Cost: N is arbitrary (no primary source or measurement supports any N); a Friday card is still approvable on Monday
  for N >= 1; the same status problem as A once it lapses.
- Verdict: not recommended.

### C. Held cards keep their status but follow the pending card's window (recommended)
The status stays `HELD_BACKTEST` for ever (history, held track and day review unchanged). What changes is when a held
card can be acted on: the same cutoff a pending card has (`monitor.cutoff_for`: 30 minutes after detection for
ACTIVATED / NEW_IDEA, the idea's own expiry or invalidation, the end of session for the rest).
- Approval: after its cutoff a held card is REFUSED with "held card's window passed (<the pending card's lapse
  reason>)", computed at read and approve time (like `project_lapses`), nothing written.
- Inbox list: a held row past its window gets the light list shape, like a lapsed row, and leaves the quote batch.
- Separately, with the fix of finding 1: exit and notice events of a held idea are REFUSED as notices.
- Gain: matches the intent ("held = pending without the sound"); Friday's cards are not approvable on Monday; the Desk
  inbox read on a day like Saturday drops from about 1.12 MB to about 0.28 MB (144 held rows x ~1.4 KB light shape
  instead of ~7.3 KB; estimate from the measured row sizes) and from 144 full annotations to none; inside the session
  only the held cards still in their window (minutes old) stay full.
- Cost: an approval-rule change (owner decides). A trader who wanted to approve a held card hours later can no longer
  do so; that is the same limit every pending card has, and the after-market review and the held paper track still
  show every held card with its outcome.

### D. Leave the rule, move held rows out of the default inbox page
`/api/orchestrator/inbox` leaves `HELD_BACKTEST` out unless `status=HELD_BACKTEST` is asked for (the Desk's held lane
already comes from `/monitor`).
- Gain: no rule change; the same body saving as C on the default page.
- Cost: Friday's held entries stay approvable on Monday through the case-file read and the approve route; finding 1
  stays; a reader that wants held rows must ask for them.
- Verdict: a fallback if the owner wants no rule change at all; finding 1 should be fixed either way.

## 5. Recommendation

**Option C plus the fix of finding 1.** A held card keeps its `HELD_BACKTEST` status and every record of it, but it is
approvable (with a written reason) only inside the same window a pending card has, and an exit or notice event of a
held idea is never approvable. This is what the 22 Oct decisions describe, it closes the "Friday card approvable on
Monday" gap, and it removes about three quarters of the Desk inbox body on the day after a session without touching
the held paper track or the day review.

Trade-off in one line: the owner gives up approving a held card after its window (the same limit as every other card)
and gets old held cards that can no longer be approved by mistake plus a lighter Desk read.

If the owner prefers no approval-rule change now: ship D (page only) and the finding-1 fix, and keep C for later.

## 6. Build notes for whichever option is chosen (not built)

- One rule: reuse `monitor.cutoff_for` / `lapse_reason` with the status test widened for held rows in a read-only
  helper; no second cutoff table.
- Files: `orchestrator/ideas/monitor.py` (window helper), `orchestrator/ideas/router.py` (`approval_decision` held
  branch and finding 1, `FULL_STATUSES` use in the inbox list, the approve route's `check_before_approval` call),
  `core/config/risk.yaml` comment and the settings registry entry with the owner's quote, docs/DECISIONS.md.
- Tests (fixed clock): a held ACTIVATED card is OVERRIDE at +10 min and REFUSED at +31 min and on the next session;
  a held TRAILING_STOP_HIT card is REFUSED at any time; the held paper track and day review still list the card as
  held; the inbox list row of an out-of-window held card is the light shape; `test_t1680_list_reads.py` still passes.
