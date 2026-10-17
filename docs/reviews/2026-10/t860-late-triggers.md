# T-860: late triggers with little session left (REPORT ONLY, no rule change)

Run 17 Oct 2026 (Saturday, outside the change freeze) by Claude, offline. Live numbers come from
`orchestrator/session_outcomes.py` (the new `trigger_lag` and `minutes_to_plan_exit` fields) run in WSL against a
COPY of the live orchestrator database in `/dev/shm` (the live file was never opened for writing). Replay numbers come
from `replay_lab/tools/target_exit_study.py extract` (real Kite 1-minute premiums from the backtest cache, MODELLED
Black-Scholes premiums from underlying bars) and `replay_lab/tools/late_trigger_study.py`. Kite was never contacted.
No live rule, idea or database changed.

## What the fields measure

- `trigger_lag`: underlying level cross -> IDEA -> ACTIVATED, in minutes. The cross is the hold start the staged engine
  writes in its reason ("above previous-day high 846.05 since 13:25 IST", `staged.find_watch`). An immediate 5-minute
  breakout entry has no WATCHLIST hold, so its cross is UNAVAILABLE, with that reason.
- `minutes_to_plan_exit`: ACTIVATED -> the session's plan exit, resolved per session by `plan_exit_time` through
  `market_schedule` (`config/early_exit.yaml` `INDEX.close`, 15:15 on these sessions), never a literal.
- Cross -> IDEA is at least 15 minutes by rule: `staged.watch_hold_minutes: 15` (and `earliest 09:45`).

## Live sessions (session outcomes, live data copy)

| Session | Staged ideas | Activated | Lag measured | Cross -> IDEA (median / max) | IDEA -> ACTIVATED | Cross -> ACTIVATED |
|---|---|---|---|---|---|---|
| 15 Oct | 89 | 52 | 42 | 26.5 / 132 min | 13 / 199 min | 41.5 / 238 min |
| 16 Oct | 87 | 59 | 47 | 21 / 55 min | 3 / 176 min | 31 / 205 min |

The rest are UNAVAILABLE with their reason (16 Oct: 28 not activated, 12 immediate entries with no hold time).

By time left at activation (decided = T1 first, stop first or expired; R = the actual result):

| Session | >= 180 min | 90-180 min | < 90 min |
|---|---|---|---|
| 15 Oct | 47 (41 decided: 24 T1, 17 stop; +5.74 R) | 4 (3 decided: 2 T1, 1 stop; -1.0 R) | 1 (BHEL 435 PE, 28 min, open) |
| 16 Oct | 45 (33 decided: 17 T1, 16 stop; -7.82 R) | 12 (6 decided: 3 T1, 3 stop; +1.14 R) | 2 (CGPOWER 850 CE stop; BDL 1100 PE, 15 min, open) |

**CGPOWER 850 CE, 16 Oct:** level 846.05 (previous-day high) crossed at 13:25 (hold start), IDEA 13:50 (+25 min),
ACTIVATED 14:00 (+10 min; 35 min after the cross), 75 minutes to the 15:15 plan exit. It stopped at 22.00 at 14:58
(-1.0 R). The trigger is late because of the rules, not a fault: the 15-minute hold, then a wait for a 6 % premium
pullback (`pullback_pct`) before the IDEA, then the premium had to trade back above the IDEA price.

## Re-score of the pre-registered T-557 cut-offs on the new sessions

Same candidates and exit simulation as T-557 / T-858 (`target_exit_study.evaluate`, live staged config, 1 lot, net of
`config/costs.yaml`). E1 / E2 were fixed on 9 Oct, before these sessions. A cut-off only removes trades; "dropped"
is what the removed trades earned under the live rules (B0).

REAL_OPTION (105 activated ideas; 15 and 16 Oct, the sessions with archived option minutes):

| Variant | n | T1 before stop | Net R per idea | Total net Rs | Dropped trades (n, net Rs under B0) |
|---|---|---|---|---|---|
| B0 live rules | 105 | 43.8 % | -0.173 | -53,110 | - |
| E1 no activation after 14:45 | 104 | 44.2 % | -0.179 | -55,761 | 1, +2,651 |
| E2 no activation after 12:30 | 91 | 45.1 % | -0.194 | -44,652 | 14, -8,458 |

MODELLED (270 activated ideas; 14, 15 and 16 Oct; constant-IV premiums, so it cannot show the late-day IV and theta
effect the owner saw):

| Variant | n | T1 before stop | Net R per idea | Total net Rs | Dropped trades (n, net Rs under B0) |
|---|---|---|---|---|---|
| B0 live rules | 270 | 37.8 % | -0.157 | -151,411 | - |
| E1 no activation after 14:45 | 266 | 38.3 % | -0.153 | -145,526 | 4, -5,885 |
| E2 no activation after 12:30 | 209 | 43.5 % | -0.145 | -115,967 | 61, -35,444 |

B0 split by the minutes left at activation (plan exit from `market_schedule`):

| Layer | >= 180 min | 90-180 min | < 90 min |
|---|---|---|---|
| REAL_OPTION | 89: T1 46.1 %, -0.178 R | 12: T1 41.7 %, -0.052 R | 4: T1 0 %, -0.427 R |
| MODELLED | 199: T1 44.2 %, -0.141 R | 41: T1 26.8 %, -0.172 R | 30: T1 10.0 %, -0.247 R |

Per-session results and every count are in the tool's JSON output (`late_trigger_study --json`).

## Reading (Claude, report only)

1. Late activations reach T1 less often: under 90 minutes left, 0 of 4 (REAL) and 3 of 30 (MODELLED) reached T1
   before the plan exit. That is what the owner saw on CGPOWER. The samples are small (4 and 30 ideas, 2-3 sessions).
2. The cut-offs do not change the result enough to act on. E1 (14:45) removes 1-4 trades and moves net R per idea by
   under 0.01 R either way. E2 (12:30) loses less money in total because it removes losing trades (14 and 61 dropped,
   both net negative), but net R per idea is worse on REAL (-0.194 vs -0.173) and only a little better on MODELLED
   (-0.145 vs -0.157). Every variant still loses money. This matches T-858: the entries show no edge, and a time cut-off
   cannot add one.
3. No live rule change. The existing limits stay as they are (`staged.latest_watch 14:30`, `idea_expiry 15:00`). The
   new fields put the trigger lag and the time left on every staged idea of the session outcomes, so the owner can see
   when an idea triggered late. A rule needs the owner's decision and held-out sessions; 2-3 sessions are not enough.

Limitations: REAL covers only contracts the engine chose and only sessions with archived option minutes (14 Oct has
none). The engine replay finds 105 REAL candidates where T-858 found 120 on the same sessions. The likely cause is the
staged engine changes between the two runs (T-875 tick rounding, T-876 time-of-day volume), but this was not checked. The study's own exit window still uses
`target_exit_study.SESSION_EXIT` (15:15, equal to the resolved `INDEX.close` on these sessions). Cross times are the
start of a 1-minute bar.
