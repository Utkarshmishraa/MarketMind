# T-361: closed bars only, causal path choice, withdrawal and cancellation (6 Oct 2026)

Findings: F-002/H-001, F-013/K-011, H-002, H-003, H-004 (docs/audit/2026-10).

## Rules implemented
1. **Closed 5-minute buckets only** (`ideas/staged.py find_breakout_at`). A bucket is decided once its last minute
   (start + 4) has closed, or, when that minute has no bar, once the first later bar has closed. The event time is that
   moment, so an event is never stamped after the bars it was decided on. `now` (live clock) drops any bar not closed
   by then. `simulate_staged(now=...)` also filters underlying and premium bars by `now`.
2. **Causal first stage** (`staged.first_stage`, shared by `simulate_staged` and the live contract pre-pick in
   `service.staged_pass`). The immediate ("at") path wins when its bucket closed before any watchlist formed; a
   watchlist that forms later the same day no longer erases it in replay (old: `find_watch(whole day)` first). Index
   underlyings have no immediate path.
3. **Pending IDEA cancelled** (H-004): before activation, the first 1-minute underlying close beyond the idea's own
   `underlying_invalidation` (and before `idea_expiry`) emits `IDEA_CANCELLED` (status `CANCELLED`, terminal). If
   the premium trades through the entry in an earlier minute, activation wins (the cancel bar must be strictly earlier).
   The store lapses the idea's pending inbox rows; the cancellation notice is `ALERT_ONLY` (shown, never approvable).
4. **Withdrawal** (H-002), staged families only. (a) `save_ideas`: a stored non-terminal idea whose history the pass no
   longer derives (CONFLICT) gets an appended `IDEA_WITHDRAWN` event with the reason, status `WITHDRAWN` (terminal),
   its pending inbox rows LAPSED, and an `ALERT_ONLY` notice. The pass's own derivation is saved under
   `successor_id(idea_id)` (event ids re-derived exactly as `Idea.emit` does), so the genuine setup is never blocked.
   (b) `service.staged_pass`: a stored PENDING/ACTIVE staged idea of a processed underlying whose side has NO first
   stage at all on today's closed bars is withdrawn (`IdeasService._vanished_triggers`). Only the trigger is
   re-checked, so a missing option series or catalogue can never withdraw an idea. `_commit` re-keys fresh ideas of a
   withdrawn id and does not count withdrawn ideas for budgets or duplicate silencing.
5. **Equity entry = price at alert time** (H-003, `equity.find_trigger`): the bar close of the 15-minute bar on which
   the trigger first becomes visible, also when that bar crossed the level from inside; the max-gap / EXTENDED check
   applies to both branches; a close back through the level waits. `EquityTrigger.level` carries the trigger level;
   NEW_IDEA detail has `trigger_level` and `moved_since_trigger`, the reasons and the card show the distance.

## Temporal-invariance property (tests/test_t361_closed_bar_staged.py)
For 18 sessions (8 random walks, 8 random walks with a high-volume push, the H/h1 and F-013 fixtures) and cuts every
1-3 minutes: `simulate_staged(bars[:t], now=t)` emits no event after t, and its events with `at <= t` equal the
full-day replay's events with `at <= t`; equity `find_trigger` is prefix-stable. Same for a zero-volume index session.
Against the old code 12 of 18 sessions fail the property.

## Not done / for the lead
- Session times: literals unchanged (`idea_expiry`, 09:45, 14:30 come from config; no session module touched).
- `messages.py` (another agent's wording work in progress): two additive edits (IDEA_CANCELLED card, equity trigger
  line). Dashboard JS does not know the new statuses `CANCELLED` / `WITHDRAWN` / events `IDEA_CANCELLED`,
  `IDEA_WITHDRAWN` (they render via stored messages; filters may need the names).
- Historic LIVE store rows are not migrated (K-003/K-004 quarantine is a separate ticket).
- The h4 fixture in the tests uses flat volume: with the causal path choice its 5x burst is itself an immediate entry
  at 09:50 (which the old live pass also took).
