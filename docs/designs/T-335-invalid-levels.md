# T-335 - "stop >= entry" on option ideas (6 Oct committee finding)

## Finding
`GET /api/orchestrator/ideas` showed 20 of 100 ideas with `stop >= entry` (VBL 14.1/14.1, ITC 5.6/6.3, UPL 13.3/15.0 ...)
and WATCH_ONLY rows with entry 0.0 / stop 0.0 (IEX, VMM).

## Cause (verified on the deployed rows, read-only)
- Creation is not at fault. `staged_levels` and `premium_levels` already return no levels unless `stop < entry < T1`; every
  one of the 18 priced rows has `exit_state.initial_stop` < entry (e.g. VBL 12.0, BHARTIARTL 19.0) and a recorded entry-event stop below entry.
- The idea's top-level `stop` is the CURRENT stop. `lifecycle.step_option` moves it to cost (== entry) at target 1 and to
  the previous target at target 2 (> entry), and the trailing rule raises it further. That is the designed exit management
  (all 18 rows have `targets_hit >= 1`), but the field name made a protected, trailed position look like "no risk protection".
- WATCH_ONLY rows with 0.0/0.0 are watches that never received priced levels (`staged.py`: entry/stop 0.0 until a plan exists).
  Not an error, but not coherent levels either.
- Outcomes and the replay scoreboard already read the INITIAL stop (`initial_stop` / entry-event stop), so R and rupees
  were not distorted for these rows. Remaining real risks: any path falling back to the trailed `stop`, and a genuinely
  incoherent entry (none exists in stored data) becoming approvable.

## Fix (no trading rule or threshold changed; stored rows untouched)
- `ideas/level_check.py` (new): `levels_issue(side, entry, stop, targets)` (BUY: stop < entry < T1; SELL mirrored; entry/stop > 0)
  and `annotate_levels` (read time: `levels_valid`, `levels_issue`, `initial_stop`, `stop_trailed`). Validity is judged on the
  stop in force at entry, so a trailed stop at/above entry is valid and shown as `stop_trailed`. Unpriced watches get
  `levels_valid:false`, `levels_issue:LEVELS_NOT_PRICED`.
- `/ideas` annotates every item (router.py). Inbox entry cards (IDEA / ACTIVATED / NEW_IDEA) with incoherent levels get
  `blocked_by: ["INVALID_LEVELS"]` + `levels_issue`, and `approve` refuses with 409 (no override).
- `IdeaStore.save_ideas`: an entry event with incoherent levels is still stored as evidence but is not routed to the inbox (warning logged `idea_levels_invalid`).
- `session_outcomes`: rows with invalid initial levels get `levels_valid:false`, `r_multiple` and rupees are null, summary `levels_invalid` counts them.
- Replay scoreboard: an entered trade with no stop/entry recorded is NO_DATA (the labeller already rejects `entry <= stop`).

## Contamination (6 Oct, deployed stores read through the API, `annotate_levels` applied; stored rows untouched)
| Store | Ideas | Entered | levels_valid=false | of which entered (real incoherent entries) |
|---|---|---|---|---|
| live | 640 | 609 | 2 (WATCH_ONLY, not priced, 5 Oct STAGED_BREAKDOWN) | 0 |
| replay | 680 | 600 | 15 (all WATCH_ONLY, not priced: 30 Sep 8, 1 Oct 7; STAGED_BREAKDOWN 12, STAGED_BREAKOUT 3) | 0 |

No entered idea has incoherent initial levels, so excluding invalid rows changes no headline rate (before = after). The
top-level `stop` alone would have wrongly marked 89/609 (14.6%) live and 228/600 (38.0%) replay entered BUY ideas as
"stop at/above entry" - those are trailed stops; that is the misreading to avoid.
Consumers: replay scoreboard, backtest gate cells (`stats.py`, `certify.py`, `selection/dataset.py`) and session outcomes
read the initial/entry-event stop, and everything funnels through `label_option_trade`, which returns NO_DATA for `entry <= stop`
or entry 0; only T1_BEFORE_STOP / STOP_FIRST / NEITHER count toward `t1_rate` / `n`, so invalid rows were never counted
(no stats.json rebuild needed). Real defect found: the T-331 study (`early_exit_study.py`) used the simulated idea's FINAL
(trailed) `idea.stop` for risk and for the "above the stop" gate, which made risk 0 for trades that reached a target; it now
uses `initial_stop(idea)` and skips invalid-level ideas (counted in its report meta). Its earlier numbers should be re-run.
A double-lifecycle idea (UPL 5 Oct) pairs its LAST entry event with `exit_state.initial_stop`.

## Not done
Existing PENDING ideas are not demoted to WATCH_ONLY (would conflict with append-only event history). UI should show `levels_valid`/`stop_trailed`
and label the field "current stop"; ideas-view.js belongs to another agent. Tests: `orchestrator/tests/test_t335_invalid_levels.py`.
