# T-597: index-option expiry floor counted in trading sessions (decision D-22), with the paired replay

Claude (quant review), 9 Oct 2026, after the close. Decision D-22 (user, 9 Oct ~18:00) on the expert panel's recommendation
(`expert-D19-D22.md` in this folder). REPLAY ONLY: no number here is a validated edge. The system stays in SHADOW mode and
never places orders.

## 1. What changed

| Item | Before | After |
|---|---|---|
| Index floor (`staged.choose_staged_contract`) | `(expiry - session).days >= index_min_days_to_expiry` (2 **calendar** days) | `market_schedule.trading_sessions_to_expiry(session, expiry) >= index_min_sessions_to_expiry` (3 **trading sessions**) |
| Config | `ideas.yaml` `staged.index_min_days_to_expiry: 2` | `staged.index_min_sessions_to_expiry: 3`, mirrored in `settings_registry.yaml` (`rules.staged_levels`) |
| Per-run override | none | the run's params dict (`staged.index_min_sessions_to_expiry`), e.g. `replay_lab.tools.dte_floor_study --floors 2 3 5` |
| Applies to | NIFTY (weekly) | every index target: NIFTY weekly and BANKNIFTY monthly (T-591) |
| Stock options | `min_days_to_expiry: 6` calendar days | unchanged (the E-4 rule is T-598) |
| Desk "rule's contract" (`desk_watch_router`) | read `index_min_days_to_expiry` | reads the new key; its EXPIRY_VALID truth check is still in calendar days, which a contract with at least N sessions always passes (N sessions need at least N calendar days) |

**Counting convention** (`mia/market_schedule.py`, `trading_sessions_to_expiry`): the entry day is NOT counted and the
expiry day IS counted, i.e. the trading days d with `session < d <= expiry`. Weekends and the NSE holidays in
`config/market_calendar.json` are excluded. For a Tuesday weekly: Wed 4, Thu 3, Fri 2, Mon 1, Tue 0. It is the same as
the expert note's table, `option_guide.trading_days_between` and the stock E-n notation (E-4 = 4 here), so T-598 can use
the helper for ">= 5 sessions". Years without a verified holiday list (only 2026 is verified) are counted by weekday
only, the same documented approximation as `engine.previous_trading_day`. A live alert never reaches that case, because
an unverified day stops new alerts.

With the default of 3, a **Friday** entry on a Tuesday weekly (Mon + Tue = 2 sessions) moves to the next weekly. In the
20 Oct 2026 holiday week the NIFTY expiry is Monday 19 Oct, so Thursday 15 Oct (Fri + Mon = 2) moves to 27 Oct as well.

Replay note: in a REAL_OPTION cache without the newly chosen next weekly, the contract has no premium bar at the watch
minute. The committed `Idea.emit` then crashes on `round(None)`. The uncommitted T-574 change in `lifecycle.py` (another
agent's work) keeps that WATCHLIST price as None. This replay ran with a temporary local guard instead, which skipped
that side. That only touches the REAL_OPTION layer, where such a side cannot activate anyway. No guard is committed.

## 2. Paired replay

Tool: `python -m replay_lab.tools.dte_floor_study --floors 2 3 5` (new file; it runs `replay_lab.backtest.engine`
`modelled_trades` / `real_option_trades` itself, staged families only, with the floor overridden per arm). Data: the
deployed backtest cache (`MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data`), run on 9 Oct 2026. Labels: the
repo's own (`validation.yaml` horizon 2 sessions, stop_first; costs from `costs.yaml`, 1 lot). Hold-out: the latest 25 %
of sessions (`splits.chronological_split`). **Control:** the UNDERLYING outcome of each arm's trades (entry = spot at
activation, stop / T1 = 0.44 / 0.28 ATR, gross). Its no-skill rate is 61.1 % (= 1 / (1 + 0.28/0.44)).

**Bug found and worked around (needs its own ticket):** `engine.modelled_contracts` names a modelled contract
`{root}{expiry:%y%b}{strike}{side}~MODEL`, so every weekly of one month shares a name. The engine looks the contract up
by name (first match = the nearest expiry) and memoises premiums by name. So in the MODELLED layer, an idea on a later
weekly of the same month is labelled on the nearer one. Before the workaround, every arm, floor 5 included, had trades
labelled at 0-1 sessions to expiry. The study adds the expiry day to the name, in its own worker only. After that, no
pair with the same expiry differs and no arm has a trade below its floor. The engine itself is unchanged, so **the
current MODELLED index backtest (and the W6 audit's DTE split) is affected**.

### 2.1 Per floor (both indices; the per-symbol rows are in the tool's markdown output)

| Layer (period) | Part | Floor | n | T1 rate (95 % CI) | Break-even after costs | Net Rs per lot (95 % CI) | Net R | Underlying T1 rate (no-skill 61.1 %) | Underlying gross R |
|---|---|---|---|---|---|---|---|---|---|
| MODELLED 5-minute (Oct 2016 - Oct 2026, 1,836 sessions) | all | 2 | 2,849 | 56.6 % (54.8-58.4) | 61.3 % | -398 (-543 to -260) | -0.112 | 60.8 % | -0.007 |
| | all | 3 | 2,817 | 56.9 % (55.1-58.8) | 61.9 % | -416 (-555 to -273) | -0.112 | 61.2 % | 0.001 |
| | all | 5 | 2,749 | 57.3 % (55.4-59.1) | 62.9 % | -438 (-578 to -297) | -0.117 | 60.4 % | -0.014 |
| | hold-out | 2 | 710 | 55.4 % (51.7-59.0) | 61.7 % | -631 (-957 to -306) | -0.126 | 59.7 % | -0.013 |
| | hold-out | 3 | 706 | 55.4 % (51.7-59.0) | 62.2 % | -643 (-984 to -319) | -0.124 | 59.5 % | -0.016 |
| | hold-out | 5 | 689 | 55.3 % (51.6-59.0) | 63.2 % | -669 (-999 to -360) | -0.133 | 58.5 % | -0.028 |
| MODELLED 1-minute (Oct 2024 - Oct 2026, 365 sessions) | all | 2 | 564 | 57.3 % (53.1-61.3) | 61.9 % | -566 (-933 to -190) | -0.110 | 59.2 % | -0.030 |
| | all | 3 | 554 | 56.9 % (52.7-60.9) | 62.4 % | -627 (-1,013 to -251) | -0.117 | 58.5 % | -0.041 |
| | all | 5 | 530 | 56.2 % (52.0-60.4) | 63.4 % | -739 (-1,136 to -366) | -0.140 | 57.9 % | -0.049 |
| | hold-out | 2 | 126 | 50.8 % (42.2-59.4) | 62.0 % | -1,199 (-2,042 to -373) | -0.251 | 53.2 % | -0.122 |
| | hold-out | 3 | 124 | 50.0 % (41.3-58.7) | 62.4 % | -1,134 (-1,989 to -335) | -0.245 | 52.4 % | -0.134 |
| | hold-out | 5 | 116 | 49.1 % (40.2-58.1) | 63.3 % | -1,203 (-1,963 to -416) | -0.252 | 52.6 % | -0.127 |
| REAL_OPTION 1-minute (6-8 Oct 2026, 2 sessions) | all | 2 | 2 | 2 of 2 | 62.4 % | 2,051 | 0.644 | 2 of 2 | 0.636 |
| | all | 3 | 2 | 2 of 2 | 62.4 % | 2,051 | 0.644 | 2 of 2 | 0.636 |
| | all | 5 | 1 | 1 of 1 | 62.8 % | 2,154 | 0.637 | 1 of 1 | 0.636 |

### 2.2 Paired: only the trades whose expiry the floor changed (against floor 2)

| Layer | Part | Floor | Paired signals | Moved | Net Rs per lot on moved: arm / floor 2 | Difference per lot (95 % CI, session bootstrap) |
|---|---|---|---|---|---|---|
| MODELLED 5-minute | all | 3 | 2,793 | 420 | -574 / -512 | -61 (-273 to 153) |
| | all | 5 | 2,677 | 1,338 | -299 / -282 | -17 (-127 to 87) |
| | hold-out | 3 | 698 | 96 | -1,008 / -1,130 | 121 (-386 to 648) |
| | hold-out | 5 | 671 | 296 | -387 / -443 | 56 (-213 to 351) |
| MODELLED 1-minute | all | 3 | 548 | 66 | -1,008 / -376 | -632 (-1,918 to 285) |
| | all | 5 | 519 | 205 | -537 / -4 | -533 (-1,035 to -122) |
| | hold-out | 3 | 121 | 12 | -1,791 / -2,141 | 350 (-72 to 824) |
| | hold-out | 5 | 113 | 42 | -740 / -737 | -3 (-659 to 537) |
| REAL_OPTION | all | 3 / 5 | 2 / 1 | 0 | - | - |

## 3. Verdict

1. **The replay cannot decide between 2, 3 and 5 sessions, as the panel expected.** The panel's own test for
   overturning the default needs the REAL_OPTION layer on the hold-out with n >= 30 per arm, and that layer has n = 2
   (6-8 Oct 2026). Expired contracts have no Kite candles. In the MODELLED layer every paired difference on the
   hold-out includes zero. The only interval that excludes zero (1-minute, all sessions, floor 5: -533) is development
   data and is not repeated on the hold-out (-3). It is noise until a hold-out says otherwise.
2. **Every arm loses net of costs in every layer with a usable n.** The loss is the same at every floor (about -400 to
   -700 Rs per lot, net R about -0.11 to -0.25). The underlying control explains why: the signal's underlying T1 rate
   (58-61 %) sits at or below its 61.1 % no-skill rate, with gross R about 0. **The DTE floor cannot rescue a signal
   that has no underlying edge.** This is the D-19 gate order (judge the underlying first), and it agrees with the W6
   audit finding (staged index ideas negative before costs).
3. **The underlying rows match across arms**, so the arms are the same signals. Any premium difference would come from
   the vehicle, and that difference is within noise.
4. **The MODELLED layer understates the case for longer floors and cannot settle it.** It uses constant IV and
   calendar-time Black-Scholes, which over-decays weekends. It adds no expiry-week IV or spread dynamics, and the
   holidays before 2026 are not in the calendar.
5. **The default stays 3 sessions** (the user's decision; the panel's "until measured"). Re-run this replay when the
   REAL_OPTION layer has at least 30 index trades per arm on the hold-out:
   `MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data python -m replay_lab.tools.dte_floor_study --floors 2 3 5 --markdown out.md`.

## 4. Follow-ups (new tickets for the lead; not built here)

- **Engine fix:** make modelled contract names unique per expiry (`replay_lab/backtest/engine.py` `modelled_contracts`)
  and re-run the MODELLED index backtest and the gate statistics. Today's stored MODELLED index trades label some ideas
  on the wrong (nearer) weekly.
- `desk_watch.truth_checks` EXPIRY_VALID: count trading sessions with the same helper, so the desk check and the rule
  use the same unit.
- T-598 (Codex): the stock E-4 rule can call `market_schedule.trading_sessions_to_expiry(session, expiry) >= 5`.
