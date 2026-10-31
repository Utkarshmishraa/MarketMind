# 09 — Replay, backtest & Liquide benchmark (T-097, committee agent 9)

Run: Mon 5 Oct 2026, 06:24–06:35 IST, against the running WSL install (`/opt/marketmind`, deployed commit
`2ffc434`; develop checkout `D:\Projects\MarketMind` at `de28275`). Read-only on the code and the data: no code edits,
no restarts, **no Kite requests**, no replay written to the replay store. Recomputations ran on a copy of
`replay.sqlite3` and wrote only to the session scratchpad / WSL `/tmp`.

## Results

| ID | Check | Expected | Observed | Result | Evidence |
|---|---|---|---|---|---|
| 9.1 | `GET /api/orchestrator/replay/ideas/report` | 200, labelled TEST/REPLAY, current config | 200, 95 KB, `mode REPLAY`, label `TEST / HISTORICAL REPLAY`, sessions 29 Sep–1 Oct (+5 warm-up), `config_version 63b0f7026114` = sha of the deployed `config/ideas.yaml`; generated 05:05 IST today | PASS | curl from WSL; `sha256sum config/ideas.yaml` |
| 9.2 | Report reproduces the stored ideas/events | event counts and outcomes = replay store | Latest run wrote 360 ideas (`updated_at 2026-10-04T23:35`): all **45/45** (session, kind, event) counts identical; outcomes CLOSED 246 / OPEN 114 = report (118+42+21+65 / 76+21+17); `notify=True` 56 = `ideas_notified` 56; duplicates 0, ordering problems 0 | PASS | `ideas` / `idea_events` read with `mode=ro` |
| 9.3 | Replay store holds one coherent run | report and store describe the same idea set | Store holds **680** ideas: the 360 above plus **320 STAGED_* ideas from the 2 Oct staged replay** (ideas config `bc5b36aeaa83`, not the current `63b0f7026114`); `clear_replay` deliberately keeps STAGED families. The ideas report excludes them; the scoreboard includes them. Inbox 172 TEST items (64 from 2 Oct + 108), all PENDING_APPROVAL, **0 forwarded** | FAIL (P2) | grouped by `updated_at`; staged report `config_version` |
| 9.4 | Staged reference reproduction ("16/17 to the minute", LIQUIDE_PLAN) | matched events within a few minutes | `staged_replay_2026-09-30_2026-10-01.json`: 16/17 `matched`, but only **7** have a timing error ≤ 15 min (−4…+13). Others: NIFTY activated-1 **+137 min**, NIFTY idea-2 **−125 min** (cycles paired out of order), NIFTY exit −1219 min, SHRIRAMFIN watch −52, APLAPOLLO PE idea −65; 4 untimed; contract differs on 3 (TMPV ×2, APLAPOLLO PE); only 6/16 would pass the notification budget. AXISBANK idea not reproduced | FAIL (P1, claim overstated) | comparison rows printed from the staged report |
| 9.5 | Scoreboard (replay) reproduces LIQUIDE_PLAN figures | 55.6 % T1, −Rs 10,557 (27); reference 33 %, −Rs 8,611 (6) | Recomputed on a DB copy: **identical** (MIA notified 27 / 15 T1 / −10,557.37; reference 6 / 2 / −8,610.67); coverage 14/15, median timing −2 min over 11 pairs | PASS (reproducible) | scratch `scoreboard_2026-09-29_2026-10-01_replay.md` |
| 9.6 | "MIA notified" means notified as a trade | entry event (ACTIVATED / NEW_IDEA) was notified | **Bug**: `mia_trades` marks a trade notified if *any* signal event (incl. WATCHLIST) was not silent. 9/27 "notified" trades had a **silent entry** (budget-suppressed), e.g. INDHOTEL / UNOMINDA 30 Sep: WATCHLIST notified, IDEA+ACTIVATED+STOP silent, yet counted −3,136 / −3,660. Entry-notified only: **18 trades, 50.0 % T1, −Rs 11,461**. 30 Sep shows 9 staged "notified" trades vs budget `staged_ideas_per_session: 4` | FAIL (P1) | recomputation from scoreboard JSON + store silent_events |
| 9.7 | Live scoreboard output `scoreboard_*` | written by batch, sane | `scoreboard_2026-10-01_2026-10-01_live.{json,md}` (03:11): MIA 0 ideas (no live session recorded before 5 Oct), reference 3 trades 66.7 % +Rs 874; coverage 0/4. Correct but reads as "MIA missed everything" — no "no live data" marker | PASS with note (P2) | file |
| 9.8 | Liquide outcome labelling (target/stop) | T1-before-stop from minute bars, costs, stop-first on ambiguous | Reference: AXISBANK CE STOP −4,131; SHRIRAMFIN PE T1 +2,145; APLAPOLLO PE T1 +2,860; NIFTY 22700 CE ×2 STOP; TMPV CE STOP; APLAPOLLO CE not triggered. Ambiguous 0. MIA intraday trades on 29/30 Sep labelled on **5-minute** bars, staged on 1-minute | PASS with note (P2) | scoreboard trade tables |
| 9.9 | Backtest `stats.json` layers separated | REAL_OPTION and MODELLED never mixed | 3 layers (`MODELLED|5minute` 7,997, `MODELLED|minute` 7,976, `REAL_OPTION|minute` 284 = 16,257 trades = BACKTEST.md). All 16,257 trades in `trades.jsonl` carry `layer`; 0 contract/label mismatches (`~MODEL` only in MODELLED) | PASS | scratch `bt.py` |
| 9.10 | Holdout separate | dev / holdout reported apart, holdout untouched | Per layer dev/holdout split, no overlap (MODELLED dev 1 Jul–7 Sep 49 s, holdout 8 Sep–1 Oct 17 s; REAL_OPTION dev 28–30 Sep, holdout 1 Oct). Numbers match BACKTEST.md. **But** 29 Sep–1 Oct (staged calibration 2 Oct, replay tuning, regime hint) lies inside the MODELLED holdout, and the REAL_OPTION *development* sessions (28–30 Sep) are MODELLED *holdout* sessions — the holdout is not untouched (T-052) | FAIL (P1) | stats.json `from/to` per layer |
| 9.11 | Backtest stats current with config | stats config = committed config | stats `config_version fd1ec691f0f9`; deployed `config/backtest.yaml` = `c8e32ff604fd` (committed 03:25, after the 03:22 run). costs/ideas versions match. `lookup` marks STALE by age only | FAIL (P2) | sha256sum |
| 9.12 | `marketmind data status` | lists data present | (as root) catalogue 3, universe/day 740, universe/15minute 740, minute_history/minute 235 (newest 2 Oct), backtest 2 (5 Oct). Does not list `universe/options*`, `history/` (real option candles). As non-root: "Run as root" | PASS with note (P2) | output |
| 9.13 | Replay 409 when data missing — code | 409 with build instructions, never 500 | `router.py:411` maps `FileNotFoundError` → 409. Exercised in-process against an empty scratch dir: **409** `Replay data is not installed on this machine (nifty_total_market.json). Build it with …` | PASS | scratch `t409.py` |
| 9.14 | Replay 409 — partial data | 409 if universe bars are missing | With the catalogue present but no universe bars: **200**, 0 symbols, 0 ideas, report overwritten; in production `clear_replay` would also wipe the stored non-staged replay ideas | FAIL (P2) | scratch `t409b.py` |
| 9.15 | Replay 409 — test | automated test asserts the message | No test covers `POST /replay/ideas` → 409 (grep of `orchestrator/tests`, `replay_lab`) | FAIL (P2) | grep |
| 9.16 | Area tests | pass | `test_backtest, test_batch_scheduler, test_day_replay, test_outcomes_scoreboard, test_selection_pipeline, test_staged_alerts`: **72 passed** (develop checkout, deployed venv); deployed data mtimes unchanged afterwards | PASS | pytest |
| 9.17 | Batch scheduler: replay/backtest jobs | jobs configured, state healthy | `mia-batches.service` **failed** (03:11, exit 1) because `market_events` 1 Oct FAILED ×3 (NSE ReadTimeout: F&O ban list, board meetings, event calendar). minute_history 28 Sep–1 Oct, insight_archive, scoreboard SUCCESS. `backtest_fetch`, `backtest_run`, `replay_catalogue`, `replay_universe` **never ran via the scheduler** (added to batches.yaml 05:11 after the run; stats came from a manual run). Next timer 16:00/16:20/17:05/20:00 → backtest_fetch due 16:30, backtest_run 17:05 | FAIL (P1 for ban list, cross-area) | `systemctl status`, `journalctl`, `batch_scheduler.cli status` |
| 9.18 | Replay cannot run / fetch during the session | replay refused in session; no Kite in blackout | `POST /replay/ideas` refused for PRE_MARKET…CLOSING (`allow_during_market_hours: false`) → OK 09:00–15:30. But `run()` defaults to `fetch_missing=True` (Kite historical) with no 08:45–09:00 / 15:30–15:45 blackout, and `POST /api/orchestrator/replay/kite` fetches Kite with no test-mode or blackout gate at any time | FAIL (P2) | code read only — not exercised |

**Counts: 18 checks — 9 PASS (3 with notes), 9 FAIL (0 P0, 4 P1, 5 P2), 0 BLOCKED.**

## Findings

### P0 — none
Nothing in this area blocks the SHADOW session at 09:15: replay is refused in session, TEST items are never
forwarded (0/172), backtest numbers are advisory only.

### P1 — fix this week

1. **F9-1 Scoreboard "MIA notified" counts budget-suppressed trades** (`mia/replay_lab/tools/scoreboard.py:119`,
   `mia_trades`). `notified` is true when any WATCHLIST/IDEA/NEW_IDEA/ACTIVATED event was not silent, so an idea whose
   watchlist was notified but whose IDEA/ACTIVATED were suppressed by the budget is scored as a notified trade.
   Repro: scoreboard `--sessions 2026-09-29 2026-09-30 2026-10-01 --mode replay` on a copy of `replay.sqlite3`; INDHOTEL
   26OCT740CE / UNOMINDA 26OCT1200CE (30 Sep) appear under "MIA notified trades" although their entry events are in
   `silent_events`. Correct figure (entry event notified): **18 trades, 50 % T1, −Rs 11,461** instead of 27 / 55.6 % /
   −Rs 10,557. LIQUIDE_PLAN "Progress" table quotes the inflated numbers. Fix: base `notified` on the entry event
   (ACTIVATED for staged, NEW_IDEA for intraday); keep watchlist notice as coverage only. Owner: Claude (T-182).
2. **F9-2 "Reproduced to the minute (16/17)" overstates the Liquide match** (`docs/LIQUIDE_PLAN.md`, source
   `replay_lab/reports/staged_replay_2026-09-30_2026-10-01.json`). Only 7/16 matches are within 15 min; NIFTY cycles are
   paired out of order (+137 / −125 min), SHRIRAMFIN −52, APLAPOLLO PE −65 with a different strike, exit −1219 min.
   Report median and distribution of timing error plus contract-match rate; pair cycles in order. Owner: Claude (T-182/T-185).
3. **F9-3 Holdout is not untouched** (`replay_lab/splits`, `backtest/stats.py`, T-052/T-187). The split is per layer, so
   the MODELLED holdout (8 Sep–1 Oct) contains the 29 Sep–1 Oct sessions used for staged calibration, the replay
   benchmark and the regime hint, and the REAL_OPTION development numbers the card shows (28–30 Sep) are MODELLED holdout
   sessions. Use one global calendar split (sessions used for calibration excluded or marked as development) and
   record which sessions have been "looked at". Owner: Claude (T-187).
4. **F9-4 After-close batch failed; F&O ban list not refreshed** (`market_events.cli download`, NSE ReadTimeout ×3;
   `mia-batches.service` failed 03:11). `GET /api/orchestrator/ban-list` returns `{"entries": []}` with no as-of time, so
   an empty list cannot be told apart from a failed download. Before 09:15 check whether any F&O ban applies today;
   longer term the ban list needs an `as_of`/`source_status` and the risk gate should show UNKNOWN when stale. Cross-area:
   agent 3 (ban list) / agent 1 (batch failure). Owner: Claude (T-012).

### P2 — later

5. **F9-5 Replay store mixes runs and configs**: 320 STAGED ideas from 2 Oct (ideas config `bc5b36aeaa83`) sit beside
   the 5 Oct intraday/equity run (`63b0f7026114`); the scoreboard header prints only the current version and stored
   ideas carry no `config_version` (LIQUIDE_PLAN principle 2). Stamp config/algorithm version on every replay idea; let
   the scoreboard group or refuse mixed versions. (`replay_lab/replay_ideas.py:217`, `staged_replay.py`, `scoreboard.py`.)
6. **F9-6 Replay with partial data silently succeeds**: catalogue present + no universe bars → 200 with 0 symbols,
   report overwritten, and `clear_replay` wipes the stored replay ideas. Return 409 when `symbols_with_data == 0` (or
   below a threshold) before clearing. (`replay_lab/replay_ideas.py:141-220`.)
7. **F9-7 No test for the 409 path** of `POST /api/orchestrator/replay/ideas` (catalogue missing / partial data). The
   scratch harness `t409.py` (FastAPI TestClient + monkeypatched `DATA`/`REPORTS`/`test_mode.status`) is a ready template.
8. **F9-8 Kite calls outside the blackout rule**: `replay_ideas.run(fetch_missing=True)` can fetch option history
   08:45–09:00 and 15:30–15:45 (test mode is active then), and `POST /api/orchestrator/replay/kite` (Orchestrator replay
   chart, `orchestrator/api.py:487`) fetches Kite historical at any time, including in session. Apply
   `backtest.yaml fetch.blackout_ist` to both (cached data only during the blackout).
9. **F9-9 Backtest stats older than the committed config** (`fd1ec691f0f9` vs `c8e32ff604fd`); `lookup` flags STALE by
   age only. Add a config-version mismatch status. Resolves itself after tonight's `backtest_run` (17:05) if the batch runs.
10. **F9-10 Reporting clarity**: live scoreboard with no recorded live session shows "MIA 0 / coverage 0" without a
    "no live data" marker; replay report `ideas_in_window` (360) counts warm-up-opened ideas (window-opened = 261);
    `marketmind data status` omits `universe/options*` and `history/` (the real-option candles) and needs root;
    intraday MIA trades on 29–30 Sep labelled on 5-minute bars (ambiguity cannot be resolved).
11. **Note for agent 10**: `replay.sqlite3`, `reports/` and most `replay_lab/data` folders are mode 777 (world-writable);
    `GET /replay/ideas/report` calls `IdeaStore.initialize()` (a GET opens the store for writing).

## What tonight must show
- `mia-batches` 16:00–17:05 runs: `market_events` SUCCESS (or a recorded NSE outage), `backtest_fetch` (Kite session
  must be valid; stops itself in the blackout), `backtest_run` writes stats with config `c8e32ff604fd`, `scoreboard`
  for 2026-10-05 `--mode live` with real MIA ideas from the first SHADOW session.
