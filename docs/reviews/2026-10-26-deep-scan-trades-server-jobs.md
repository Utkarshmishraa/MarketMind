# Deep scan 26 Oct 2026 (after close): Trades, Server, Jobs

Owner, 26 Oct after the close: "analyse today's session and find any other issue that occurred in any of our services".
Scope: the trades service (`mia/trade_tracker`), the server (`mia/server`: Kite session, gateway shadow, portfolio,
candles API) and the jobs container (batch scheduler, backups, nightly reports, backtest fetch and rebuild).
Read-only: container logs, `http://127.0.0.1:4000` GET reads, the batch scheduler's `state.json`, the watchdog's
`incidents.jsonl` and a copy of the trades store. Nothing was written to the live stack.

## What was read

| Source | Window | Note |
|---|---|---|
| `docker logs` trades, server, jobs | since the 15:52 IST recreation (deploy d64a209d) | the 14:11 and 15:57 full deploys recreated the containers, so the in-session lines of the old containers are gone |
| Watchdog `incidents.jsonl` | 26 Oct | no action on trades, server or jobs (only the known `decisions` report-container rows, T-2043) |
| Front door health reads | 16:55-17:00 IST | trades ready (6 workers running, 0 restarts, outbox 0 pending / 0 failed); server ready (Kite reads 89 calls, 0 errors); Kite connected |
| Operations board (decisions) | 17:00 IST | server, trades, jobs cards OK; jobs 27 of 27 done for 26 Oct |
| Batch `state.json` | 26 Oct round | every job SUCCESS, attempt 1 |
| Trades store copy | 26 Oct | 24 personal legs, 24 opened / 24 closed events, all delivered; 67 broker orders, 0 duplicate order events |
| Gateway shadow report | 26 Oct | 30 samples 09:15-15:21 IST + after close, verdict DIFFERENT (see 1) |

Checked and correct: today's realised P&L (24 legs, sum of `sell - buy` = Rs 4,823 = the Day read; 10 wins, 13 losses,
1 flat), no missed or doubled PERSONAL_OPENED / PERSONAL_CLOSED event (the 14:11 deploy recreated trades while two NIFTY
legs closed; both closes were detected within 3 s), outbox empty, no failed job, no retry storm, no worker restart.

## Issues

| # | Issue | Evidence (IST) | Root cause (code) | Fix | Severity | Ticket |
|---|---|---|---|---|---|---|
| 1 | The gateway shadow said DIFFERENT for trades and orders | sample 1 only, 09:15:20, field `(value)`, direct_count 1 / gateway_count 1 / unpaired 0; every later sample equal (up to 70 trades, 67 orders) | not a race. `broker_positions._get_json` returned `body.get("data") or {}`: before the first fill Kite answers `data: []`, the direct path made it `{}` while the gateway keeps `[]`; `compare()` then took the non-list branch (`(value)`) | `_get_json` keeps Kite's data as returned (only a missing `data` is `{}`); callers already check the shape | P2 (blocked the gateway switch) | T-2057, c1faa7b3 |
| 2 | The shadow had no way to tell a race from a real difference | T-1830: "re-read once on a mismatch" | `gateway_shadow.sample` compared one pair per read | a DIFFERENT read is read once more both ways; DIFFERENT only if the second pair still differs; both compares kept (`first_read`, `reread`), races counted as `settled_on_reread`; a failed re-read keeps the first answer | P2 | T-1830, b3f51110 |
| 3 | The backtest fetch counts 16 symbols as failed every run, silently | `backtest_tail` 16:20-16:42: failed day 16, 5minute 16, minute 1; no WARN line; job SUCCESS | `replay_lab/backtest/data.py` fetch loop: `tokens.get(symbol) is None -> failed += 1`, no log, no name. The NSE index lists carry DUMMYHEG, DUMMYINGL1/2, DUMMYINXGN, BIRET, EMBASSY, BAGMANE, NIFTYFPI, E2E, HFCL, STLTECH, SIGMAADV, LOTUSDEV, TRIVENIPT, DIACABS that Kite's NSE / INDICES list does not have | counted as `not_listed` with their names in the summary and the run log; `failed` stays for real request failures | P3 | T-2058, 6f8ed1f1 |
| 4 | `backtest_tail` result says "backfill 0% of 1744 series complete, 2,356 requests left" after a complete tail | 16:42 result; the 08:45 night result said 68.8% | `replay_lab/backtest/cli.py` measured progress with `plan(now)` while the tail records its session only to the session's open (`coverage_end(..., tail_session)`, so the night re-reads it): every series looked one session short | progress measured as of the coverage the tail may record (the same `coverage_end` rule); the line says the session is provisional | P3 | T-2059, 4c41abb3 |
| 5 | Server SWR warning drops the reason | `Swr refresh failed: cache aiad-news, error _NoPage` x4, 15:58:15-15:58:58 (right after the 15:57 deploy) | `mia/server/src/core/swr.py` logs the exception class only; `news_reader._NoPage` carries a safe fixed reason | plan: log the reason for exceptions that declare a safe reason, never `str()` of an arbitrary exception | P3 | T-2060 (TODO) |
| 6 | `paper_replay` re-runs every recovery session on each batch pass | 16:46 and 16:57: 19 sessions 25 Sep-26 Oct each pass, 15 of them "nothing to replay" | the job has no "unchanged since last run" check | plan: skip a session whose input fingerprint (rule versions + entered ideas) is unchanged | P3 | T-2061 (TODO) |

## Already ticketed (evidence only, no new ticket)

- T-2031 (re-opened leg anchor): the store still holds the wrong anchors of today's earlier legs, e.g. NIFTY 22600CE
  leg 6 anchor 168.81 vs entry 197.55, NIFTY 22700PE leg 3 anchor 205.79 vs entry 169.32 (fixed for new legs).
- T-2053 (after-close Kite history load): `backtest_tail` itself made 2,577 history requests 16:20-16:42 (about 117 a
  minute) beside the orchestrator-candles reads; it finished inside its 17:00 limit.
- T-1957 / T-1714 (server candles/history over budget, p95 2.4 s over 1,254 requests today) and T-2054 (margins).
- T-1830: the 26 Oct verdict stays DIFFERENT; with 1 and 2 deployed, Tuesday's session is the next full shadow run.

## Observations, not defects

- The two full deploys at 14:11 and 15:57 recreated trades and server; the 14:11 one was inside the 08:15-15:45 freeze
  (deploy lane "deploy/gate"). No event was lost. Container logs of the session are lost on every recreation, so a
  scan after the close only sees the last container's lines.
- Scoreboard "58 of 58 entered MIA ideas" vs paper ledger "61 entered ideas" (23 Oct: 152 vs 153): different
  definitions (the scoreboard counts option trades it can label); not checked further here.
- `kite_margins_read` logs one INFO line per Kite call (every 10-40 s while a page polls); the 10 s cache holds.
