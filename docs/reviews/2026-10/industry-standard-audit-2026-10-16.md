# Industry-standard audit: is any rule built on the owner's knowledge? (16 Oct 2026)

Owner, 16 Oct 2026: "recheck everything and make sure everything we built is industry standard and none of my knowledge
is being applied as rule or strategy". Four read-only specialist audits (strategy and idea rules; risk, gates, costs
and broker rules; market data and indicators; every owner-derived decision), consolidated by Claude (product owner).
Nothing was edited during the audit; no secret was read; Kite was not contacted. Rule: D-004 (market rules and trading
logic from primary sources with URL and date, never from the owner's statements; the owner decides WHAT is built).

## Verdict

| Area | Verdict |
|---|---|
| Exchange, regulatory and broker facts (charges, STT, session times incl. the CAS era, holidays, lot sizes, MIS times, expiry calendar, ban list, short selling) | **Industry standard.** ~38 values verified against primary sources on 16 Oct; 0 market rules taken from the owner. One stale citation (ban list) and one source never actually read (stock E-4). |
| Indicator and statistics definitions (EMA, Wilder RSI / ATR / ADX, Bollinger, session VWAP, Black-Scholes / IV, realised vol, Wilson, Holm, bootstrap, random-walk baseline) | **Industry standard, with 11 deviations** - the material ones: Supertrend flips on the previous band (non-standard; live and chart agree with each other but not with the standard or the research tool), option "relative volume" is not time-of-day adjusted, premiums are rounded like published tips instead of the 0.05 tick, Insight hard-codes a different risk-free rate. |
| Gates and personal limits | **Mostly correct**: gates fail closed, personal limits are advisory (D-006). Exceptions: two owner timing rules are enforced gates (one labelled VALIDATED with no source), a latent D-006 leak (backtest drawdown limit in rupees of the owner's capital), one fail-open path (backtest gate mode on an unreadable config). |
| **The live idea families (staged options, equity, intraday options)** | **NOT industry standard.** Their parameters were fitted to reproduce an external app's published alerts (3 alerts for the equity / options blocks, 15 for the staged block; the cited calibration report is not in the repository) and to owner statements, not to outcomes or a published method. They are labelled "hypothesis" in config but cards do not say so, and the replay (T-858 / T-869) measured them at or below chance. |
| Attribution | Several of OUR recommendations are credited to the owner (D-16, D-19, D-22, holdout split, ambiguous bar, trailing mechanics, 15:00 cutoff, trades-per-day 10, max capital 15 %). |

## What the owner legitimately decided (kept, correctly)

Product (what to build, show, notify): ~22 board decisions and ~40 config / code items (e.g. Equity BUY only, sounds,
count caps off, desk layout). Risk preference (advisory per D-006): risk 2 % per trade, 3 R daily budget, Rs 3 lakh
base, 15 % max capital per trade, 10 trades per day, 30 min cooldown, carry allowed.

## Fix plan (tickets on docs/BOARD.md)

| Ticket | Priority | Fix |
|---|---|---|
| T-872 | P1 | Every idea card states its basis: "rules fitted to an external app's alerts / owner-specified; measured at or below chance" (merged with T-870's measured edge line); the reference app is no longer cited as justification anywhere (code comments, desk_watch). |
| T-873 | P1 | Market times from the sourced schedule only: monitoring.session_close 15:30, picks session_end 15:30, early_exit last_exit 15:15, equity last_trigger 15:00 and options.py 14:30 become schedule anchors (CM_CAS / FO close minus a labelled house margin). |
| T-874 | P1 | The owner's timing rules (last entry 14:45, no entry in the first 15 min) become ADVISORY under D-006 (warn, never block), relabelled UNVALIDATED; the only hard time limits are sourced schedule boundaries. Trailing: outcomes reported with and without it; decided_by ARCHITECT. |
| T-875 | P1 | Indicator fixes: Supertrend flips on the current band (Seban / TradingView definition) in server and chart with a parity test; option relative volume uses the scanner's time-of-day profile; premiums round to the 0.05 tick (stop away from entry); Insight reads the shared risk-free rate; regime score drops EMA44 and moves its thresholds to config labelled UNCALIBRATED. |
| T-876 | P2 | Unsourced trading values that gate the inbox are labelled and replay-tested: the equity setup score behind min_equity_score 60, the volume-pace curve; universe filters, tick 0.05 (use the instrument tick_size), index strike chooser (config says first_otm, code picks ITM), hh20 / hh252 wiring. |
| T-877 | P2 | Citations: ban gate re-cited to SEBI 2025/79 + NSE/SURV/71090 (confirm the 80 % exit); read NSE Clearing 109/2018 (stock E-4) and record URL + date; verify the six strategies.yaml class citations (volume, issue, URL, date); correct the over-claimed family mappings (S5 / S4 "variant" -> none, UNPROVEN); add INTRADAY_44EMA_PULLBACK as UNPROVEN. |
| T-878 | P2 | D-006 / fail-closed: backtest drawdown limit expressed in R per lot (not the owner's capital); backtest gate mode on an unreadable config = HOLD when last known enforce; unlabelled house margins (min DTE 1 / 6 / 7, equity cutoff 15 min) labelled CONVENTION. |
| T-879 | P2 | Attribution sweep: "recommended by <lead / panel, doc>; accepted by the owner <date>" in DECISIONS.md, BOARD decision rows, settings_registry decided_by and code comments; "user decided" only for product and risk-preference items. |
| T-880 | P3 | Remaining deviations: flat-window RSI one rule everywhere; early-exit EMA seeded from history; Insight trend_strength on Wilder ATR, AlphaTrend / OTT labelled third-party; opening range from schedule + config; MACD TA-Lib claim verified or dropped; bootstrap p wording; Supertrend 7/3 default cited; dead chartIndicators.js removed; NSE 2027 holiday calendar when published. |
| T-869 | P1 (running) | Replace the externally fitted entry rules with pre-registered, published-source candidates scored on held-out sessions; no live rule change before the decision rule passes. |

Until T-872 lands, read every staged / equity / intraday option alert as an unvalidated observation fitted to an
external app, not a tested signal.
