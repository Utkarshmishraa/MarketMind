# Backtest data freshness: when the newest session enters the backtest, and what to do when Kite cannot be reached

Status: DESIGN (24 Oct 2026, Sat). Read-only investigation on the live stack: copies only, no writes, no Kite call,
no login. Owner question (24 Oct): "don't we need today's current data to do backtesting? check how it should be done
technically... we can enhance our system accordingly if needed."

Short answer: yes. A backtest that feeds the morning's verdicts must include the last finished session. It should
take that session in after the close and the settle time, from the same source and with the same bar definition as
the rest of the history, and it must say exactly which date it covers. Today the backtest mostly has Fri 23 Oct,
because the evening Kite jobs fetched it before the night fetch failed. It has it only in part, and the page says
"current through Fri 23 Oct" without saying which parts are missing.

---

## 1. Coverage audit (live, read at 24 Oct ~14:00 IST)

### 1.1 What the backtest reads

`core/replay_lab/backtest/data.py` `Cache.candles(kind, symbol)` merges, by candle timestamp (later wins):

1. the existing replay caches named in `core/config/backtest.yaml` `data.existing`, which the backtest never writes:
   - day: `universe/day/{symbol}.json`, `minute_history/day/{file}.json`, `history/{file}_day.json`
   - 5minute: `universe/5minute/{symbol}.json`, `history/{file}_5minute.json`
   - minute: `minute_history/minute/{file}.json`, `universe/minute/{symbol}.json`, `history/{file}_minute.json`
   - options_minute: `universe/options_minute/{name}.json`, `history/{name}_minute.json`
2. the backtest's own Kite cache `backtest/<interval>/<FILE>/<YYYY>.json.gz` + `meta.json` (`backtest_fetch`, 01:30 IST
   for the previous session).

The data root in the jobs container is `/opt/mia/replay_lab/data` (`MIA_BACKTEST_DATA_DIR`). There is no `history/`
folder on this machine.

### 1.2 Newest session per store

| Store (writer job, time) | Source | Symbols | Newest session | 22 Oct | 23 Oct |
|---|---|---|---|---|---|
| `backtest/day` (backtest_fetch, 01:30) | Kite historical | 747 | 22 Oct (meta `to` 23 Oct 01:30) | yes | **no** (fetch failed) |
| `backtest/5minute` | Kite | 746 | 22 Oct | yes | **no** |
| `backtest/minute` | Kite | 218 | 22 Oct | yes | **no** |
| `backtest/options_minute` | Kite, live contracts | 989 (82 empty) | 22 Oct (343 files) | yes | **no** |
| `universe/day` (replay_universe, 16:25) | Kite | 741 | 23 Oct (740) | yes | yes |
| `universe/15minute` (replay_universe) | Kite | 741 | 23 Oct (740) | yes | yes, **not read by the backtest** |
| `universe/5minute` (replay_universe) | Kite | 213 | 23 Oct (212) | yes | yes |
| `universe/options_minute` (session_options + traded_contracts, 16:20) | Kite | 712 | 23 Oct (196 contracts used by 23 Oct ideas) | yes | partial (idea contracts only) |
| `minute_history/minute` (minute_history, 16:15) | Kite | 236 (incl. 22 sector indices) | 23 Oct (235) | yes | yes, but index bars **stop at 15:14** |
| `minute_history/day` | Kite | 22 indices | 23 Oct | yes | yes |
| `vix/india_vix_{day,5minute}.csv` (vix_history, 16:17) | Kite | INDIA VIX | 23 Oct | yes | yes, **not read by the backtest** |
| `market_minds/bars_1m`, `ticks` (live-signals recorder) | own ticks (Kite live feed) | 216 / 219 | 23 Oct | yes | yes (own bars, see 1.4) |
| `live_sessions/<day>/option_quotes.ndjson`, `desk_quotes.ndjson` | own quote snapshots | idea contracts | 23 Oct (60,799 + 45,716 rows) | yes | yes (snapshots, no OHLC) |
| `insight-data/snapshots.db` + insight archive | own chain / index snapshots | chains | 23 Oct (2,812 chain snapshots, 230,584 rows) | yes | yes (snapshots, no OHLC) |
| `insight-data/history_days.sqlite3` | Kite request cache (T-1520) | 5 tokens, 61 pieces | 24 Oct | - | not a store; LRU cache |
| `E:\MarketMind-archive\date=2026-10-23` (kite_archive + mirror) | copies of the above | bars_1m 84,600, bars_5m 15,264, bars_day 740, options_1m 66,206, ticks 4.5 M | 23 Oct | yes | yes (core_ok) |

The 23 Oct evening Kite jobs (minute_history, session_options, traded_contracts, replay_universe, vix_history,
kite_archive) all succeeded. Only the night `backtest_fetch` failed. Its scheduler record (`state.json`) for session
23 Oct: 3 attempts, the last at 24 Oct 02:46 IST: `exit code 1: httpx.ConnectError: [Errno -2] Name or service not
known`. That means market-data could not be reached by name. The recorded reason is therefore "market-data not
reachable", not "Kite login expired". If the login also expired early, that was hidden behind this error. See 3.2.

### 1.3 What the merged backtest view holds for 23 Oct (`Cache.candles`, every symbol the fetch would request)

| Interval | Symbols | With 23 Oct | Stuck at 22 Oct | Never any data |
|---|---|---|---|---|
| day | 763 | 743 | 4 (NIFTY MID SELECT, NIFTY NEXT 50, INDIA VIX, ICICILIFE) | 16 (dummy/REIT/InvIT/renamed rows) |
| 5minute | 762 | **212** | **534**, including NIFTY 50, NIFTY BANK, NIFTY FIN SERVICE, NIFTY MID SELECT, NIFTY NEXT 50 | 16 |
| minute | 219 | 216 | 2 (NIFTY MID SELECT, NIFTY NEXT 50) | 1 |
| options (ladder around ATM) | ~600/night | only the contracts that 23 Oct ideas used | the rest | - |

There is also a bar-definition defect in the merged view for 23 Oct. NIFTY 50 minute has **360 bars (09:15-15:14)**
on 23 Oct but 375 bars (09:15-15:29) on 21 and 22 Oct. The cause: `minute_history` stores index minutes only up to
15:14, while the backtest's own Kite fetch keeps them up to 15:29. The two caches define an index session differently.
On 23 Oct only the shorter one exists, so the night run of 24 Oct 02:00 replayed NIFTY / BANKNIFTY / FINNIFTY minute
sessions with their last 15 minutes missing. Results with an exit at the close are the ones affected. The digest in the
incremental store (`incremental.py`) recomputes those sessions once the Kite night fetch adds the missing bars, so the
data heals by itself. In the meantime nothing marks those results as partial.

Spot checks (read-only): Kite 1-minute resampled to 5-minute matches Kite 5-minute exactly for stocks (RELIANCE,
HDFCBANK, 21-23 Oct: 0 OHLC or volume differences). For indices the 1-minute file is 3 bars short per day (the
15:15-15:25 bars, for the reason above). The evening Kite day bars match the night Kite day bars for 741 stocks on
22 Oct with 1 close and 1 volume difference. INDIA VIX closed 22 Oct at 15.73 in the 16:17 fetch and at 15.76 in the
01:30 fetch, so VIX can change after the evening.

### 1.4 How good are our own session recordings? (`data_quality.reconcile_day`, `reconcile/<day>.json`)

The live engine's 1-minute bars versus Kite's 1-minute history, at 0.05 % price and 2 % volume tolerance:

| Session | Compared | Missing in engine | Mismatched | Mismatched / present |
|---|---|---|---|---|
| 15 Oct | 84,600 | 7,351 | 635 | 0.8 % |
| 16 Oct | 84,600 | 7,226 | 81 | 0.1 % |
| 19 Oct | 84,600 | 6,923 | 1,507 | 1.9 % |
| 21 Oct | 84,600 | 7,938 | 1,353 | 1.8 % |
| 22 Oct | 84,600 | 7,635 | 1,108 | 1.4 % |
| 23 Oct | 84,600 | 7,415 | 2,975 | 3.9 % (low 1,461, volume 1,492, close 645) |

About 20 symbols are never recorded by the engine: the 19-20 sector indices and ICICILIFE. Most mismatches are missed
highs and lows. For example NIFTY 50 at 10:38 on 23 Oct: engine low 22,456.50, Kite low 22,407.05. A missed low is
exactly what decides whether a stop was hit. Index volume in the engine is not Kite's (Kite reports 0). The option
quote tapes and chain snapshots are point samples, not OHLC bars. **Our own recordings are therefore not the same bar
definition as Kite history.** They are a usable last resort only under a label and outside the verdict figures (2.4).

### 1.5 What the Backtest page says today

`GET /api/orchestrator/backtest/families` -> `freshness` (live, 24 Oct 08:45 UTC):
`state CURRENT, covered_through 2026-10-23, message "Backtest results are current (through Fri 23 Oct 2026).",
night_jobs "backtest_fetch FAILED (...ConnectError...); backtest_run SUCCESS; backtest_certify SUCCESS"`.

`covered_through` (`orchestrator/ideas/backtest_gate.py`) comes from **when the run finished**, not from the data it
read. So the page says "current through 23 Oct" although 534 of 762 5-minute series (all F&O index series among them)
and the option ladder stop at 22 Oct. The `stats.json` split also runs "holdout to 2026-10-23" for every layer, the same
calendar-based claim.

---

## 2. How it should work technically

### 2.1 Primary-source facts

- Kite historical API (https://kite.trade/docs/connect/v3/historical/, retrieved 2026-10-24): it serves "archived
  data (up to date as of the time of access)" with intervals minute, 3/5/10/15/30/60minute and day. It states no
  per-request range limit. Expired contracts cannot be fetched by token unless you cached the token; `continuous=1`
  gives day candles only, for futures only. It does not say when a finished bar becomes final, and it does not
  describe corporate-action adjustment.
- Kite rate limits (https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-10-24): historical candle 3
  requests/second.
- Kite session (https://kite.trade/docs/connect/v3/user/, retrieved 2026-10-24): the access token expires "at 6 AM on
  the next day (regulatory requirement)". It can be invalidated earlier by a logout or a master logout from Kite Web.
  A 01:30 IST job therefore depends on a token that can die at any moment after the evening.
- Our schedule (`core/market_schedule.py`, from the NSE circulars it cites): `day_bar_end` is the end of the CM
  post-close session (CAS era 16:00). `bars_final_at` = quiet-since close + `BAR_SETTLE_SECONDS` (300 s, UNCALIBRATED:
  no Kite document says when a bar is final). This is the one finality rule already in the code base (merged 24 Oct).
- Reproducible research pipelines snapshot each ingestion. Zipline (https://zipline.ml4trading.io/bundles.html,
  retrieved 2026-10-24) writes every `ingest` to a folder named with the ingestion date and keeps old ingestions,
  because "running a backtest with an old ingestion makes it easier to reproduce backtest results later". It stores
  splits, mergers and dividends through a separate adjustment writer.

### 2.2 When the newest session should enter

1. **After the close plus the settle.** Intraday bars of session D are final at `bars_final_at` (F&O close + 300 s).
   Day bars are final at `day_bar_end` + 300 s (16:05 in the CAS era). Nothing fetched earlier may be recorded as
   covering session D. Today the fetch blackout ends at 15:45, before 16:05, and `meta.json` `to` is the fetch clock.
   A fetch run between 15:45 and 16:05 would therefore seal a day bar that is not final yet.
2. **On the same evening, while the login is known to be good.** The evening Kite jobs (16:15-16:56) already prove the
   token is valid then. Waiting until 01:30 adds about 9 hours in which the token can expire or the stack can restart
   (both happened on 23/24 Oct). The newest session should be fetched in the evening and checked again at night: the
   night pass catches late corrections such as the VIX close (15.73 at 16:17, 15.76 at 01:30).
3. **Whole sessions only.** A session enters a series only when its bar count matches the session schedule for that
   instrument class (stocks 09:15-15:14 in the CAS era, indices to 15:29, F&O underlyings to the F&O close, as the
   Kite cache shows). A short session (23 Oct NIFTY minute, 360 of 375) is held back or marked partial, never merged
   silently.
4. **One "as of" for the whole run.** A run states the newest session it used, per layer and source. If an important
   series (the regime benchmark NIFTY 50, the F&O index underlyings, INDIA VIX) does not have session D, the run is
   "as of D-1" for the layers that need it. A run can also go ahead with a named shortfall, but it must never be
   presented as "current through D".

### 2.3 Point-in-time correctness and survivorship (what already exists, what is open)

- Corporate actions: Kite re-adjusts history after splits and bonuses. T-820 already detects a re-adjusted file
  (`readjusted` header) and then uses the re-adjusted series instead of mixing it with older unadjusted copies. Any
  fallback below must follow the same rule: it fills only sessions after the last Kite-covered session and is replaced
  by Kite, never merged under it.
- Universe: membership is point in time (`total_market_symbols(as_of=...)`, catalogue snapshots). Only 7 snapshots
  exist (since 14 Oct). The CM-bhavcopy liquidity universe (T-1582) is not built on this machine:
  `catalogue/cm_liquidity_universe.json.gz` and `cm_bhavcopy/` are absent. So 1,417,230 symbol-sessions are
  NOT_EVALUATED (NO_POINT_IN_TIME_UNIVERSE), and the EQUITY layer has 6 sessions. This is the larger survivorship gap,
  but it is a separate, existing ticket. It is listed here because "fresh" does not help while the universe is missing.
- Options: Kite keeps no history for expired contracts. If the session of an expiry day (NIFTY weekly, Tuesday) is not
  fetched before the contract expires, our own quote tapes and ticks (mirrored to E:) are the only record that will
  ever exist. This is the one case where waiting for Kite loses data for good.
- No look-ahead: a fill for session D may use only data recorded on D and stamped at or before each bar's end. Each
  row says where it came from, so a gate cell can be traced to its sources.

### 2.4 When the Kite fetch cannot run (logged out, market-data down)

Order of preference for session D, best first:

1. **Kite data already on disk from the evening jobs** (same provider, same bar definition):
   - 5minute from Kite 1-minute (`minute_history/minute`), resampled on the 09:15 grid. This is exact for stocks
     (checked, 0 differences). For indices it is valid only once `minute_history` keeps the bars to 15:29, so the
     bar-count check in 2.2 point 3 decides.
   - The EQUITY layer's missing 5-minute sessions from Kite 15-minute (`universe/15minute`, 740 stocks with 23 Oct). The
     layer resamples to 15 minutes anyway (`engine.equity.bar_minutes: 15`).
   - INDIA VIX from `vix/india_vix_{day,5minute}.csv` (Kite, `vix_history`).
   These count as Kite data with `source: KITE_EVENING_CACHE` (or `KITE_RESAMPLED_1M`). They may enter the statistics
   and the gate. The next successful night fetch overwrites them for the same timestamps.
2. **Our own recordings** (`bars_1m_live`, ticks): `source: LIVE_RECORDED`. They may be used **only** for screens that
   label them (Day Review, Replay day). They are never written into the backtest cache, the statistics, the gate cells
   or a certification: 1.4-3.9 % of bars differ from Kite, highs and lows are missed, and 20 symbols are absent.
3. **Wait for Kite** in every other case: options outside the idea contracts, indices whose session is short,
   NIFTY MID SELECT / NIFTY NEXT 50. The run then states "as of D-1" for those parts. Exception: an expiring option
   contract is archived from our own quote tapes and ticks the same evening (labelled), because Kite will never serve it
   later.

---

## 3. Gaps in our system and the enhancement plan (priority order)

Effort: S = under half a day, M = 1-2 days, L = more. Every change ships with tests that fail on today's behaviour.
UI parts are Codex's lane (`core/web`). Tests run in WSL as `docs/COMMANDS.md` describes.

### P1. Coverage says what the data holds, not when the run finished

Gap: `covered_through` = run finish date (1.5). The page says "current through 23 Oct" when the index 5-minute series
and the option ladder stop at 22 Oct.

Build:
- `core/replay_lab/backtest/cli.py` / `engine.py`: the run writes a `data_coverage` block into `stats.json` and the gate
  run row. Per layer and interval: the newest session used, the share of symbols at that session, the source mix
  (KITE_HISTORICAL / KITE_EVENING_CACHE / KITE_RESAMPLED_1M), the symbols stuck one or more sessions behind (count and
  the important ones by name: NIFTY 50, NIFTY BANK, NIFTY FIN SERVICE, INDIA VIX), and partial sessions (bar count
  below the schedule).
- `core/orchestrator/ideas/backtest_gate.py` `covered_through` and `core/orchestrator/backtest_freshness.py`:
  `covered_through` = min(run date rule, newest session the regime benchmark and the F&O index underlyings have in
  full). New state `PARTIAL` with a plain sentence such as: "Results include Fri 23 Oct for stocks and daily bars;
  index 5-minute bars and option prices are only to Thu 22 Oct (last night's Kite fetch failed)." Gates warn and the
  owner decides (owner, 22 Oct): no verdict is blocked by this.
- `core/web/components/backtesting/backtest-screens.js` ("Results through" KPI): shows the date and the source, plus the
  PARTIAL wording (Codex ticket, Playwright spec on mocked data with a fixed clock).

Tests: `replay_lab/backtest/tests` (a fixture where the 5-minute index series is one session behind ->
`data_coverage` names it); `orchestrator/tests` (freshness PARTIAL, CURRENT only when the important series have
session D); a Playwright spec for the wording. Effort M. Risk low: read-side only, no number changes.

### P2. The night fetch recognises an expired login and an unreachable market-data, and retries after the next login

Gaps:
- `data.SessionExpired` is defined but never raised. `_historical` retries 429/5xx (the gateway answers TOKEN_EXPIRED
  as HTTP 503, T-763), then `raise_for_status()` is caught per symbol as `failed`. An expired token therefore runs
  through every symbol and can end `COMPLETE` with exit 0 and hundreds failed. `fetch_universe.py` already uses
  `replay_lab.kite_session.raise_if_session_invalid`; the backtest fetch does not.
- The 23 Oct failure was `ConnectError` from `gateway_instruments` before the per-symbol loop. It ended as exit 1
  TRANSIENT, not as DEPENDENCY_DOWN (T-1659), and "will try again next session". Session D is then retried only on the
  next trading night (Tue 27 Oct 01:30 for Fri 23 Oct), even if the owner logs in earlier.

Build:
- `core/replay_lab/backtest/data.py` `_historical`: call `raise_if_session_invalid(response)` before the retry loop
  decides, and map `KiteSessionInvalid` to `SessionExpired`. Stop the run at once (exit 77, one reason).
- The same file: wrap the catalogue call so a connection failure to market-data is reported in the T-1659
  dependency-down form.
- `core/batch_scheduler` (the runner): a `backtest_fetch` round that ended SESSION_EXPIRED or DEPENDENCY_DOWN is
  retried at the next batch slot outside the blackout once the Kite session is valid again (the same login check the
  Kite jobs use), including weekend and holiday slots for the missed session. It must never start inside the night hold
  or the change freeze.

Tests: data.py with a fake client answering 503 TOKEN_EXPIRED -> `SESSION_EXPIRED`, 1 request, no `failed` count;
ConnectError on the catalogue -> dependency-down result; scheduler test: a FAILED/SESSION_EXPIRED night is re-queued
for the next valid-login slot and not for the next session only. Effort M. Risk low-medium: scheduler change.

### P3. Take the newest session in the evening (tail fetch), check it again at night

Gap: everything the backtest's own cache needs for session D waits until 01:30 on a token that may be gone. The
evening jobs already prove the token is good at 16:15-16:56.

Build: a new `backtest_tail` job in `core/config/batches.yaml`: `replay_lab.backtest.cli fetch --session-tail`
(newest session only: day, 5minute, minute for the fetch universe, plus the option ladder). Proposed slot 20:00 (an
existing batch slot; network work at 2 requests/second, little CPU; the 22 Oct night fetch did 2,490 requests in
22 min). `kite_heavy: true`, `depends_on: [market-data]`. Inside `fetch`, the recorded coverage is clamped:
`meta.to = min(now, market_schedule.bars_final_at(now, day_bars=kind == "day"))`. A fetch before 16:05 therefore never
seals an unfinished day bar. That closes the 15:45 blackout end versus the 16:05 day-bar end. The 01:30 job keeps the
long backfill and re-reads the last session's tail once (late corrections such as VIX).

Tests: a clamp test (a fetch at 15:50 records `to` <= 16:05 and the next run re-reads the day bar); a tail mode test
(only session D's spans are requested); a scheduler config test. Effort M. Risk medium: one more Kite job in the
evening. Ask the owner about the 20:00 slot because of the "heavy jobs at night" rule of 17 Oct. A request-only job
should be acceptable, but that is the owner's call.

### P4. Fill a failed session from Kite data already on disk (labelled, replaced by Kite)

Gap: on 23 Oct the backtest could have had 5-minute bars for 528 more stocks (Kite 15-minute on disk), the three
index underlyings (once minute_history keeps 15:15-15:29) and INDIA VIX (CSV on disk), all Kite data. It used none of
them.

Build: `core/replay_lab/backtest/data.py`:
- `Cache` reads `vix/india_vix_{day,5minute}.csv` as an existing source for INDIA VIX.
- A derived source for `5minute`: resample Kite 1-minute (`minute_history/minute`) for sessions after the newest own
  5-minute session, and only when the session's 1-minute bar count matches the schedule for that instrument class.
  Each derived row carries `source` in a per-session sidecar (the candle arrays stay six columns).
- The EQUITY layer (`engine.py`) accepts Kite 15-minute bars for a session its 5-minute source lacks.
- The night fetch overwrites any derived session (Kite wins on equal timestamps, as today). The incremental digest
  then recomputes.
- A separate small ticket for `replay_lab/tools/fetch_minute_history.py`: keep index minutes to 15:29 (the window the
  backtest's own cache has), so the two Kite caches agree on what an index session is.

Tests: resample equality on stored Kite fixtures (stocks exact; index sessions with fewer bars than the schedule are
refused); VIX CSV read; EQUITY 15-minute admission; derived rows replaced by a later Kite fetch; digest change ->
recompute. Effort M-L. Risk medium: it touches the bars every result is built from. The trade output on sessions where
Kite exists must stay byte-identical (golden test).

### P5. Morning go/no-go line: "backtest data through <D>, source"

Gap: `scripts/go_no_go.py` has no backtest data check. On 24 Oct the morning would have shown GO with the night fetch
failed.

Build: one WARN item (never NO-GO; gates warn, the owner decides) from `backtest_freshness` P1: "Backtest data
through Thu 22 Oct for index 5-minute and options; Fri 23 Oct for the rest; Kite fetch failed (market-data not
reachable at 02:46)". The pre-market checklist (`orchestrator/premarket_plan.py` `checklist_block`) shows the same
line. Tests: go/no-go fixture with a PARTIAL freshness -> WARN text; CURRENT -> no line. Effort S. Risk low.

### P6. Our own recordings: labelled screens and expiring contracts only

Gap and decision: own bars are not Kite bars (1.4). Do **not** feed them into the backtest cache, stats, gate or
certification.

Build: (a) Day Review / Replay day may show a session from `bars_1m_live` when Kite bars are missing, labelled
"recorded live, not exchange history" (Codex, UI). (b) On an expiry day, if `session_options` fails, `kite_archive`
already keeps `quotes_tape` and `ticks` for the contracts. Add a check that the expiring contracts of open ideas are
present in that archive, and an INCIDENT if they are not, since Kite will never serve them later. Tests: label on
screen (Playwright, mocked); archive check fixture. Effort S-M. Risk low.

### Not in this plan, but blocking "point in time"

T-1582: build the CM-bhavcopy liquidity universe on this machine (`replay_lab.tools.cm_bhavcopy`; files are missing).
Until then most stock symbol-sessions stay NOT_EVALUATED however fresh the bars are.

---

## 4. What happens to Fri 23 Oct without any change

- Daily bars, stock 5-minute for the 212 replay-universe stocks, and 1-minute bars are already in the backtest (Kite
  data from the evening jobs). The 24 Oct 02:00 run used them.
- Index 5-minute, 534 stock 5-minute series, the last 15 minutes of index 1-minute bars, INDIA VIX daily, MIDCPNIFTY /
  NIFTYNXT50 and the option ladder arrive with the next successful `backtest_fetch`. Coverage `to` is 23 Oct 01:30, so
  the next run asks Kite from there and session 23 Oct is included. With today's scheduler that is Tue 27 Oct 01:30.
  The alternative is a manual `backtest_fetch` run outside the blackout after the owner's next Kite login; that is the
  owner's or lead's decision, and no login was made in this investigation.
- Then `backtest_run` recomputes 23 Oct for the affected series (incremental digest).
