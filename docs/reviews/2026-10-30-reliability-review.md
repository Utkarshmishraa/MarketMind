# Reliability review, 30 Oct 2026 (analysis only, not committed)

Window: 20-30 Oct 2026. Evidence read: docs/board.json (1,806 tickets; 353 created since 26 Oct apart from perf and nightly), deploy-log.tsv (113 rows, 23-30 Oct), hotfix/log.tsv, perf-probe (48 probes, 29-30 Oct), watchdog (incidents.jsonl, perf-capture.json, service-alerts.json), nightly and gate logs of 30 Oct, COMMANDS.md Known problems. Counts are keyword-based and approximate. "Fixed tonight" is read from the ticket status string, not re-verified live.

## 1. Top 10 problems (trader impact x frequency)

| # | Problem | Evidence | Root-cause class | State on develop tonight |
|---|---|---|---|---|
| 1 | Slow reads and pages: the same ~25 reads go over budget again and again. data-collection, observed-signals, ideas, today, session-outcomes, news, history, atm-signals, plus FINNIFTY/MIDCPNIFTY. | 166 `[perf]` tickets (70 SUPERSEDED, 39 IN REVIEW, 36 DONE, 21 TODO). Probe: 48 probes, 244 over-budget hits; worst hours are 08Z and 10Z (13:30 and 15:30 IST) and 01Z (06:30 IST, just after deploys). Streaks: data-collection 5, today 2. | Cache/kept answers, cold-cache recompute after every restart or deploy | Partly: decisions read sweep with KeptAnswers merged (T-2422 in review); T-1964, 1974, 1982, 2016 DONE; about 21 still TODO |
| 2 | Deploy churn undoes itself. A hotfix was reverted 30 s later by the watchdog's morning start (T-2412, 30 Oct 14:44-15:05). | deploy-log: 8 hotfix or all deploys on 30 Oct alone; 12 hotfix REFUSED, 80 passed; record corrected by hand at 15:04 (the log's own line). | Deploy and process: two writers (deploy and watchdog) with no shared lock on "what should run" | Fixed (T-2412 DONE, d4127a602) |
| 3 | Deploys fail for missing images, then roll back. 10 NOT DEPLOYED, 9 ROLLBACK rows; 23 Oct ai image 7aa6bd1a x3; 24 Oct 14f9eebe x2, 9339b612; 29 Oct 58018155, eb22c962 ("image missing"). | deploy-log | Deploy process: a deploy is attempted before the tagged images exist; Known problem 14 (containerd image ids) | Mostly fixed (T-1550); "image missing" recurred 29 Oct, so a pre-flight "all images for this sha exist" check is not yet proven |
| 4 | Charts and NIFTY miss today's candles (only the last bars; owner saw 10:30-12:30 missing). | T-2416 (S1, 30 Oct); T-1309 (22 Oct pair panes out of sync); T-2424 (market-data restart leaves silent minute gaps); snapshots.db safety copy failed integrity check 30 Oct 06:30Z (incident log). | Data source (Kite history limits) plus restart losing in-memory rows | T-2416 DONE; T-2424 in review (labelled gap); snapshots.db corruption has no ticket seen in the board titles I scanned |
| 5 | Stale or wrong state shown as current. Examples: System page shows yesterday's FAILED backtest all day (T-2390); Dev board shows the last build's board (T-2358); Desk, Dev board and Holdings served with a year-long cache header (T-2415, S2); heatmap does not reset at day start (T-1945); a failed indicator read could be kept 30 s (T-2422). | tickets named | Cache/kept answers and time (session owner not used) | T-2390, 2358, 1945 DONE; T-2415 and T-2422 in review |
| 6 | Alerts that fire then vanish, or repeat. T-1247 (17 of 19 option alerts withdrawn 5-40 s later, 21 Oct); T-1339 (PRESTIGE alerted x7 under new ids, 22 Oct); T-1962 (carried ideas read as stale, resolved as policy D-001). | RECURRING tickets | Gate ordering (check after alert) and idea-id identity | Fixed or superseded; T-2037 (auto-clear, snooze) in review |
| 7 | Desk shows cards without a price or a reason. T-1972 (14 of 14 held cards "no live quote", 26 Oct); T-2431 (why no Ready card, in review); T-2111 (take vs watch lanes, DONE). | tickets named | Data joins, wording | T-1972 in review with 110 cards now carrying last premium; T-2431 in review |
| 8 | Test and gate unreliability. Nightly 30 Oct: client e2e 99 of 204 specs failed, e2e node 1, aiad 2 (test_t2143_rag); an earlier gate exited 15 with no verdict (T-2385); Known problems 13, 17, 19, 20, 21 are all env traps. | nightly logs; COMMANDS rows 13-21 | Tests/env (WSL bridge, shared tmp, stale node_modules) | Open: T-2427, 2428, 2429 TODO; T-2307 cuts Playwright to ~30-40 specs |
| 9 | UI interaction defects reported by the owner and fixed by hotfix: sound re-ask (T-803, RECURRING, ~3 rounds), list jumps to top (T-2419), cards scroll inside (T-1513 RECURRING), index strip re-flow (T-1145), stray scrollbars (T-2141). | tickets named | UI behaviour with no behaviour test, layout coupled to scroll rules | T-2419 in review; others DONE |
| 10 | Host resource and watchdog side effects: WSL memory not returned (T-1671, 82 percent), console window flashing every minute (T-1691, RECURRING, in review), after-close and morning start cycle racing deploys. | tickets named; watchdog "docker not answering" incidents 26 Oct and 30 Oct 01:11 | Host and process | T-1671 DONE; T-1691 in review |

Root-cause mix of the 353 tickets since 26 Oct (a ticket can match several; keyword counts): UI/wording about 171, tests/env 92, data source/Kite 73, time/clock/session 72, deploy/hotfix 26, cache/kept 15, config drift 8. UI churn is the biggest volume, but the S1 incidents are all in deploy, data capture and kept answers.

Hotfix log: 12 refusals, all with a valid reason (touches more than one service; waits for the freeze end; no changed files). The lane works as designed, but the 30 Oct run shows that the owner's day is spent shipping UI follow-ups one container at a time.

## 2. Systemic fixes

| Fix | Removes which class | Size | Priority |
|---|---|---|---|
| A. One "desired stack" record with a lock: deploy, rollback, watchdog start and `mm start` all read and write it, and the watchdog never starts a stack while a deploy holds the flag or a container is `starting` (T-2412 fixed the symptom; the lock removes the class). Add a deploy pre-flight: every image for the sha exists before anything is stopped. | Deploy undoing itself, "image missing" rollbacks (10 NOT DEPLOYED, 9 ROLLBACK) | M | P1 |
| B. Kept-answer rules in one util: a cached answer carries its input status and is never kept when a built-on read failed (T-2422 rule), is labelled "kept, age N s", and is warmed after every start so the first read after a restart is not cold. | Cold-cache slow reads (the 01Z and 08Z spikes), stale-looking data | M | P1 |
| C. Every page response `no-store` (T-2415) plus a build stamp shown in the UI footer and checked against the server's stamp. | Old page after a deploy | S | P1 |
| D. Collector and history store integrity: periodic `PRAGMA integrity_check` of snapshots.db with an alert; gap-labelling for all capture restarts (T-2424); a backfill job that fills mid-range chart gaps from the tape. | Missing candles, silent holes | M | P1 |
| E. Quote budget (Kite call allowance per minute, per consumer) so charts, option bars and the watchlist cannot starve one another; T-2430 (option bars from the tick stream) is the real fix. | Kite limits and slow history reads | L | P2 |
| F. Perf ticket grouping: one ticket per slow read, auto-reopened instead of a new one (70 of 166 `[perf]` tickets are SUPERSEDED duplicates), and a weekly "top 5 slowest" summary. | Board churn, lost signal | S | P2 |
| G. Behaviour tests for the repeat UI defects (scroll position kept on select, sound unlock, no inner scroll), run on Vitest/node as the Playwright cut proceeds (T-2307). | UI recurrences | M | P2 |
| H. Pin the WSL test environment (provisioned node_modules and python, one gate at a time) so nightly failures mean product failures: 99 client e2e failures are not credible as product defects without a triage. | Tests/env noise | M | P2 |

## 3. What to measure that we do not yet measure (daily trader-facing reliability numbers)

1. Data freshness at decision time: share of Ready-to-take and alert moments where the quote or bar behind the card was older than its limit (or labelled kept/last), by hour.
2. Alert quality: alerts fired that were withdrawn or resolved within 60 s, and repeat alerts for the same setup, per day (T-1247 and T-1339 were found by hand).
3. Candle and tick completeness: share of session minutes captured for NIFTY, the index set and the watchlist, with the labelled gap count (the System page shows sessions per dataset, not minutes lost today).
4. Deploys per day and "time to stable": number of deploys, rollbacks, hotfixes inside a session, and minutes in which the running build differed from last-good. 30 Oct had 8 deploys.
5. Cold-read penalty: first-read latency within 5 minutes of any restart vs steady state. The over-budget probe already shows the 06:30 IST spike, but nothing reports it as a number.

## 4. Usefulness gaps seen in the evidence (things asked for repeatedly or worked around)

- Outside calls: the owner keeps comparing third-party calls with MarketMind (T-2218, T-2433, T-2435 watchlist, T-2436 image snip). A first-class "my watchlist and outside calls" place is the clearest repeated request.
- "Why is nothing ready?" (T-2431) and "why no quote?" (T-1437, T-1972): the trader needs one plain line explaining empty or degraded states.
- The trader's own money first: My trades above lists (T-2196), day net equal to the broker (T-2113, T-2260), selling held shares shows as an open short (T-2389).
- Phones: OnePlus Open and Samsung layout fixes (T-2157, T-2178, T-2117, T-2118) keep returning; the phone width rule needs one test per supported device size.
- Levels in context: NIFTY plan ladder (T-2382), OI-wall context on cards (T-2322), pinned today's plan (T-2319); the trader wants levels, not raw numbers.
- Handover and self-service: KT-1 to KT-5 (T-2302 to T-2306) show the owner wants to run and change the system alone; VS Code local copy (T-2306) is in review.
- Open owner decisions that block usefulness: T-2438 (old NIFTY engine tables), SENSEX never scanned (T-2119 DEFERRED).

## Caveats

- Deploy-log covers 23-30 Oct only. Board classification is by keyword and will over-count UI/test tickets.
- No live check was done for this review; ticket statuses are as written on the board at the time of reading.
- The snapshots.db integrity incident (30 Oct 06:30Z, safety copy failed) is from the watchdog log; I did not find a ticket naming it, which may be a title-search miss. It deserves a look first.
