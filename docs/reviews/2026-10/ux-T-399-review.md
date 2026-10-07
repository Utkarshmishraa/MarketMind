# T-399 Research lab redesign: trader and UX review

Date: 8 Oct 2026, read-only. Read: the T-399 spec, the four canvases, `ResearchWorkspace.jsx`, `backtest_service.py`, `wealth_routes.py`, `backtest.yaml`, `costs.yaml`, `validation.yaml`, `risk.yaml` backtest_gate, T-225, `web-access.mjs` and `tokens.json`. All figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The order is right: sample first, then the after-cost result, then the shape. The verdict comes from rules, win rate sits beside its break-even, and charts open on demand. But the result panel shows numbers today's engine cannot produce. `/api/backtest/run` is a long-only, daily, cash replay of `derive_signal_from_technicals`. It has no costs, no lots, no interval, no split, and a yfinance fallback (`backtest_service.py:56-85,216-354`). T-399.1 cannot pass until that gap is closed.

## 2. Must-fix

1. **The run view claims capability the engine lacks.**
   - Why: "Net expectancy per lot", "bootstrap 95%", "costs.yaml as of 06 Oct 2026" and "development sessions only" (`Main.dc.html:140,185-186`) are not computed. The Strategy select lists PDH breakout, 44-EMA and ORB, but the label only names the saved run (`ResearchWorkspace.jsx:136`). ORB on daily candles is impossible.
   - Change: either serve the result from replay_lab (`stats.json`/`trades.jsonl`, with layers), or label the daily engine as "gross % per trade, no costs, NO EDGE CLAIM POSSIBLE". Add the backend tickets.
2. **Out-of-sample shown separately, with the split boundary honest.**
   - Why: the run view has no walk-forward or holdout section. "POSITIVE, UNVALIDATED" points to a place that does not exist. "Sessions 312" over 01 Oct 2024–30 Sep 2026 (about 495 sessions) is not the 75% development share (about 371, `validation.yaml:8`). There is no purge or embargo anywhere in code (grep). With `horizon_sessions: 2`, a trade entered on the last development session resolves inside the holdout.
   - Change: three columns, Development | Walk-forward (x of y months positive, `risk.yaml:120`) | Holdout (sealed / certified on date / failed, ledger). Show a 2-session embargo, or state "no embargo".
3. **Costs from the right block, listed in full.**
   - Why: "STT 0.15% sell · slippage 0.5% per side" (`Main.dc.html:186`) are option rates (`costs.yaml:17,47`) applied to a RELIANCE cash run. The delivery block is STT 0.1% on both sides, stamp 0.015%, DP ₹15.34 and slippage 0.05% (`costs.yaml:72-81`), and those rates are flagged "verify" (`:57`).
   - Change: name the block. List brokerage, STT (including exercise STT, `:20`, when held to expiry), exchange, SEBI, stamp, GST and slippage, plus the stressed 2x expectancy (`risk.yaml:115`).
4. **Option-evidence labels in the Gate view.**
   - Why: "Staged option · MODELLED 5m" hides that premiums are priced by Black-Scholes with an UNCALIBRATED IV proxy (`backtest.yaml:95-102`). The ₹ figures use today's lot size (`:123-124`, `lot_size_basis`). The regime shows two of the three dimensions (alignment is missing, `:150`). The REAL_OPTION veto, peer/shrunk source, survivorship, stats age and config_version are absent. The interval is 90% session-clustered (`:154`), not 95%.
   - Change: add a chip per row: MODELLED (Black-Scholes) / REAL_OPTION · lot CURRENT_CATALOGUE / CONTRACT · peer · survivor universe · as of date. Show every gate check, including drawdown in daily budgets, which is UNAVAILABLE without a budget (`risk.yaml:119`).
5. **Demo arithmetic that does not hold.**
   - Why: with 41% wins, PF 0.94 and −₹21 on n 38, the average win is about ₹803 and the average loss about ₹593. The SD is about ₹687 and the 95% half-width about ±₹218, so −₹239 to +₹197, not "−₹160 to +₹118". R-117 reuses that interval and prints "−0.03 R" beside "+₹9". R-116 has "9 trades in 7 sessions" with one open position at a time.
   - Change: generate the DEMO numbers from one trade list.
6. **LAN read-only is enforced on the server.**
   - Why: `web-access.mjs:168` blocks LAN POSTs only until HTTPS is set up. After that, a phone could start a run or a publish.
   - Change: deny `POST /api/backtest/run` and `/api/knowledge/sync` for `x-mia-lan-gateway` on any scheme, with a 403 test.
7. **Teaching built for this page.**
   - Why: `Teaching.dc.html` is the Personal-trades canvas (fills basis, MAE, "Two rules broken"). It says "needs n of 20", against 30 (`validation.yaml:24`, `risk.yaml:111`), and uses the M1-rejected "realised loss and open risk" (`:102`). None of the §5 terms appear.
   - Change: build the glossary from expectancy, the session-clustered bootstrap, PF, drawdown, break-even rate, development / walk-forward / holdout, embargo, modelled vs real premium, lot basis, survivorship, multiple testing and trade R.

## 3. Should-fix

- Show the trial count ("14 runs on RELIANCE: the best of many looks good by chance"), with the FDR note (`validation.yaml:60`). "Compare two" invites cherry-picking.
- Name the data source and adjustment: Kite cache or yfinance `auto_adjust` (`backtest_service.py:79`). Note the Kite cache freezes around 4 Nov 2026 (T-225).
- QUEUED/RUNNING with progress (`States.dc.html:54`) does not exist: the POST is synchronous. Add a timeout and cancel, or drop the states.
- Gate cells can number in the tens of thousands. Default to a family × regime summary, paginated or virtualised.
- Dropped versus today: the per-symbol AIAD deep link (`:121,139`), each run's window and saved time, the summary note, Refresh, and the Sharpe / calibration metrics (state why they are dropped).
- Phone cards are divs and cannot be opened. Allow a read-only detail.
- Q5: n 30 for development and 10 for holdout. Q1: yes, via replay_lab stats, read-only, with layers.

## 4. Domain and accessibility errors

- Option STT applied to cash equity (`Main.dc.html:186` vs `costs.yaml:72-81`).
- "bootstrap 95%" vs `ci_level: 0.90` (`backtest.yaml:154`).
- ORB on daily candles (`Main.dc.html:140`). ORB needs an intraday opening range (T-225 S5, line 169).
- n 20 vs 30 (`Teaching.dc.html:102`).
- Form input border `--line` #2b3340 on card #151a21 is 1.37:1. Against its own fill #1b212a it is 1.27:1. Both are below 3:1 (WCAG 1.4.11), and light mode #d5dae1 on #fff is 1.41:1.
- Text passes: dim #8f99a8 on #151a21 6.07:1, amber verdict #f2b544 on #33290f 7.83:1.
- `.why` buttons are 22 px tall, below the 24 px minimum.

## 5. Keep

- Sample → after costs → shape, and no headline under the minimum n.
- Win rate only beside its cost-adjusted break-even.
- Verdicts from rules: NO EDGE SHOWN, SAMPLE TOO SMALL, and never "works".
- Gate evidence read-only, with "shadow mode: holds nothing" and UNCALIBRATED.
- JSON under Advanced, and runs fetched on blur.
- The publish poll pauses while hidden and stops after 3 min.
- The equity chart opens only on request.
- The phone is read-only, with no Run button.
