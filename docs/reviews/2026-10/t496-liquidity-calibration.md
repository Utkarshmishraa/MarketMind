# T-496: option liquidity limits, exit slippage and near-ban warnings (17 Oct 2026)

Read-only study on copies of live data, scored exactly as pre-registered in `t496-preregistration.md` (written
23:10 IST, amendment 1 at 23:15 IST, both before any outcome was computed). REPLAY / RECORDED DATA, report only:
nothing in config or code was changed, no Kite call was made, nothing places, changes or cancels an order. Proposed
values are for the lead to apply at the next deliberate backtest rebuild, with the owner seeing this evidence.

## In plain words

- **The sample is small.** Bid/ask quotes were recorded on **one session only (16 Oct)**. That gives 70 stock-option
  entry alerts with a quote at alert time, and 33 closed paper trades of those. A second session (15 Oct) adds traded
  minutes and volume from 1-minute candles, but has no bid, ask or open interest. No NIFTY or other index option idea
  is in the sample. Every number below is **provisional**.
- **Keep today's limits (2 % spread, 100 lots volume, 500 lots open interest).** Do not loosen or tighten them yet.
  - The pre-registered test asked whether a contract loses more than a quarter of its planned T1 move to the
    buy-at-ask / sell-at-bid spread. **No idea did.** The worst was exactly 25 % (ENRIN 2850 PE, 6.7 % spread). The
    median was 8 %. So that test cannot separate good from bad contracts, and the pre-registered rule supports no
    change in either direction.
  - What goes wrong in thin contracts is **waiting for a buyer**, not the size of the spread. The contracts that
    today's rule calls THIN were slower and dearer to exit on 16 Oct (table 2). After the exit signal, the median wait
    for a buyer at the exit price was about 4.5 minutes for THIN, against the same minute for OK. The median half-spread
    at exit was 1.18 % against 0.67 %. That supports keeping the rule. It is still one session, and most THIN trades
    were puts on one falling day, so the gap in net R (−0.78 R against −0.02 R) is not evidence about the limits.
- **"Minutes since the last trade" should be shown, not used as an entry rule yet.** At alert time almost every
  contract had traded in the last few minutes (136 of 140 within 5 minutes). IEX 107 PE had traded 2 minutes earlier,
  because the alert bar itself held a trade. The measure that separated IEX was its **share of minutes with any
  trade** (1 % of the day so far). Only 3 of 140 ideas were below 10 %. Keep minutes-since-last-trade on the card and
  on open positions, where it does matter (IEX at its exit: 11 minutes). A share-of-traded-minutes rule needs its own
  pre-registration.
- **Paper results look better than the live market.** The paper ledger filled every one of these trades at the card
  price (FALLBACK entry, CANDLE exit). On the 20 trades where the tape has both sides, buying at the ask and selling at
  the bid scored a mean of −0.47 R, against −0.14 R in the ledger. The median gap was 0.28 R per trade. The costs.yaml
  fallback slippage of 0.5 % of premium per side is below the measured half-spread for stock options (median 0.77 %).
- **Near-ban warning (sourced).** NSE alerts members on trading terminals when a stock's delta-adjusted open
  interest (FutEq OI) passes **60 % of MWPL**. The stock enters the ban when this exceeds **95 %** at end of day, and
  normal trading resumes at **80 % or below**. MarketMind has none of these utilisation numbers today; it reads only
  the ban list. Proposal: a warning line at 60 % and 95 %, display only, from NSE's own published figures. When the
  figure is unknown the line says "unknown", never "OK". No other level (for example 90 %) has a source, so none is
  proposed.
- **What changes on the Desk now: nothing from this study.** T-976's THIN watch-only cards keep today's limits.
  Be aware that on 16 Oct, **34 of the 70** quoted stock-option entry alerts (49 %) would have been THIN, so
  watch-only. The reasons were spread above 2 % (26), OI below 500 lots (25) and volume below 100 lots (9).

## Data used (read-only copies in WSL `/dev/shm/t496`, deleted after)

| Source | What | Sessions |
|---|---|---|
| orchestrator DB `ideas`, `idea_events` (LIVE) | 176 option ideas; 140 with an entry alert (IDEA / NEW_IDEA / ACTIVATED); all stock options, families STAGED_BREAKOUT / STAGED_BREAKDOWN | 15 and 16 Oct |
| orchestrator paper ledger | 111 option BUY rows (entered), 73 CLOSED | 15 and 16 Oct |
| quote tape `live_sessions/2026-10-16/{option,desk}_quotes.ndjson` | bid, ask, LTP, day volume, OI, lot size. **No depth and no last-trade time** (checked: no depth field in any row) | 16 Oct only |
| 1-minute option candles `universe/options_minute` | OHLC and volume for 137 of the contracts | 15 and 16 Oct |

Tape at alert: 70 of 140 ideas (all 16 Oct). Alert, entry and exit times are the events' `detected_at` (amendment 1).

## Table 1: the pre-registered selection (X = 0.25)

CR = round-trip spread at the alert (ask − bid) ÷ planned move (T1 − entry). COSTLY = CR > X.

| X | COSTLY ideas (of 70) |
|---|---|
| 0.10 | 19 |
| 0.20 | 1 |
| **0.25 (pre-registered)** | **0** |
| 0.33 | 0 |

At X = 0.25, every grid value of every measure keeps at least 90 % non-COSTLY ideas, so step 2 picks the loosest
value: no spread limit, volume ≥ 0, OI ≥ 0, no minutes limit. Step 3 (does the rejected group exit worse?) cannot run
because nothing is rejected. Sample rule: one session, so PROVISIONAL. **Result: no limit change is supported.**
Loosening a fail-closed gate on a test that did not discriminate is not proposed.

Sensitivity only (not the pre-registered selection): at X = 0.10 the same procedure would pick spread ≤ 2 % (95.5 % of
kept ideas non-COSTLY; 2.5 % gives 89.1 %), volume ≥ 500 lots (90.2 %), OI ≥ 1,000 lots (92.3 %), and no
minutes-since-last-trade limit (best 81.5 %).

## Table 2: today's rule (THIN = spread > 2 % or volume < 100 lots or OI < 500 lots), 16 Oct, tape at alert

| Group | Alerts | CR median | Closed trades | Half-spread at exit, median (n) | Minutes to a buyer at the exit price, median | Exit filled within 1 min | Ledger net R, mean | Bid/ask net R, mean (n) |
|---|---|---|---|---|---|---|---|---|
| OK | 36 | 0.053 | 19 | 0.67 % (13) | −0.2 (same minute) | 11 of 19 | −0.02 | −0.24 (12) |
| THIN | 34 | 0.102 | 14 | 1.18 % (9) | 4.45 | 6 of 14 | −0.78 | −0.82 (8) |

"Minutes to a buyer" is the time-to-fill proxy: minutes from the exit signal to the first 1-minute candle with volume
whose high reached the exit price. A value of 0 or below means a buyer paid that price in the same minute. An exit
that was never reached again before 15:30 counts at its censor value (a lower bound). The net R gap is confounded:
11 of the 14 THIN trades were puts (PE) on a falling-then-recovering day, and 13 of the 19 OK trades were calls (CE).

## Table 3: bands (16 Oct tape; volume and minutes also use the 15 Oct candles)

| Measure, band | Alerts | Closed | Half-spread at exit, median | Minutes to a buyer, median | Ledger net R, mean |
|---|---|---|---|---|---|
| spread < 1 % | 11 | 4 | 0.60 % | 3.4 | +0.11 |
| spread 1–2 % | 33 | 19 | 0.73 % | 3.5 | −0.26 |
| spread 2–3 % | 19 | 7 | 1.22 % | −0.1 | −0.64 |
| spread 3–5 % | 5 | 3 | 3.49 % (n 1) | 0.2 | −0.73 |
| spread ≥ 5 % | 2 | 0 | – | – | – |
| OI < 100 lots | 5 | 1 | 3.49 % | 5.4 | −1.05 |
| OI 100–500 | 20 | 10 | 0.94 % | 8.0 | −0.67 |
| OI 500–1,000 | 19 | 12 | 0.67 % | −0.2 | −0.28 |
| OI ≥ 1,000 | 26 | 10 | 0.73 % | −0.1 | −0.01 |
| volume < 25 lots | 4 | 1 | – | −0.3 | +1.94 (n 1) |
| volume 25–100 | 10 | 3 | – | 16.1 | −1.07 |
| volume 100–500 | 31 | 16 | 1.00 % | 2.75 | −0.40 |
| volume ≥ 500 | 95 | 53 | 0.73 % | −0.2 | −0.01 |
| last trade < 1 min ago | 104 | 56 | 0.70 % | 1.1 | −0.05 |
| 1–5 min | 32 | 16 | 1.00 % | −0.1 | −0.29 |
| 5–15 min | 2 | 1 | 3.49 % | 5.4 | −1.05 |
| ≥ 15 min | 2 | 0 | – | – | – |
| traded-minute share < 10 % | 3 | 0 | – | – | – |
| 10–50 % | 18 | 5 | 2.36 % | 10.5 | −0.26 |
| 50–90 % | 48 | 30 | 0.77 % | 0.85 | −0.26 |
| ≥ 90 % | 71 | 38 | 0.74 % | −0.2 | +0.02 |

What the bands show (descriptive, small n): OI below 500 lots and volume below 500 lots go with slower fills. Spread
goes with exit cost but not with fill time. The 500-lot OI cut is where the fill wait changes on this day. Spread at
the alert predicts the spread at the exit (n 22: median 1.41 % at the alert, 1.54 % at the exit). The minutes since
the last trade from candles and from the tape agree (median difference 0.3 min, n 37).

Paper ledger against the bid/ask (paired, n 20): ledger mean −0.14 R, bid/ask mean −0.47 R, median gap −0.28 R.
All 73 closed ledger trades were filled at the card price (entry FALLBACK, exit CANDLE), because the ledger runs
recorded `tape_status UNAVAILABLE`.

## Proposed config (for the lead at the next deliberate rebuild; nothing applied)

`mia/config/risk.yaml` (values unchanged, label and evidence changed; `risk.yaml` is read by the gate, so apply only
with the rebuild):

```diff
 option_quality:
-  max_bid_ask_spread_percent: 2.0 # UNVALIDATED — spread as % of option premium
-  min_option_volume: 100          # UNVALIDATED — minimum traded contracts (day volume from the quote)
-  min_option_oi: 500              # UNVALIDATED — minimum open interest (contracts, from the quote)
+  # T-496 (17 Oct 2026, docs/reviews/2026-10/t496-liquidity-calibration.md): PROVISIONAL. Replay on the one taped
+  # session (16 Oct, 70 stock-option alerts, 33 closed): the pre-registered spread-vs-T1 test supported no change;
+  # contracts this rule calls THIN exited slower (median ~4.5 min to a buyer vs the same minute) and dearer
+  # (half-spread 1.18 % vs 0.67 %). Re-score after 10 more taped sessions (pre-registration in the same folder).
+  max_bid_ask_spread_percent: 2.0 # PROVISIONAL (T-496) — spread as % of option premium (mid)
+  min_option_volume: 100          # PROVISIONAL (T-496) — day volume in LOTS from the quote
+  min_option_oi: 500              # PROVISIONAL (T-496) — open interest in LOTS from the quote
```

`mia/orchestrator/ideas/liquidity.py`: **no new constant.** `minutes_since_last_trade` stays a displayed fact, not a
gate. Live Kite quotes carry a last-trade time, but the tape does not record it. For the next study, record it: add
`lastTradeTime` (and depth, below) to what `QuoteTape.record` writes.

`mia/config/costs.yaml`, candidate only (costs.yaml is hashed into the gate `config_version`, so a rebuild is
needed): `slippage.fallback_pct_of_premium_per_side: 0.5`. The measured median half-spread of stock options on 16 Oct
was 0.77 % (at the alert, n 70; at the exit, n 22). Either raise the fallback to about 0.75 for stock options only, or
better, have the ledger use the taped bid/ask (T-831 tape path) so the fallback is rarely needed. Owner decision. It
changes the paper P&L figures.

## Near-ban warning (primary sources, read 17 Oct 2026)

| Level | Rule | Source |
|---|---|---|
| 60 % of MWPL, intraday | NSE broadcasts an MWPL-utilisation message on trading terminals once FutEq OI in a security's futures and options "exceeds 60% of the MWPL", at 4 random snapshots a day, from 3 Nov 2025 | NSE circular NSE/SURV/71090 (Ref. 849/2025), 31 Oct 2025, Annexure 1, items 1.1–1.4, https://nsearchives.nseindia.com/content/circulars/SURV71090.pdf (fetched and read) |
| 95 % of MWPL, end of day | Exchanges test whether market-wide FutEq OI exceeds 95 % of MWPL. Once it does, the ban period starts and trading must reduce FutEq OI on an end-of-day basis | SEBI/HO/MRD/TPD-1/P/CIR/2025/79, 29 May 2025, paras 5.2.6 and 5.3.2 (PDF https://www.sebi.gov.in/sebi_data/attachdocs/may-2025/1748521484014.pdf, text extracted and read) |
| Intraday surveillance | At least four random intraday checks; actions such as additional surveillance margin "once OI utilization breaches certain limits" (no level given) | same circular, para 5.4.1 |
| 80 % of MWPL | Normal trading resumes at 80 % or below | SEBI Master Circular 30 Dec 2024, ch. 5, 3.3.2.1.2.3 (as cited in `t877-citations-2026-10-17.md`; not re-read today) |
| Data | Clearing corporations "have been disseminating FutEq OI for all the scrips/indices on their websites" | same circular, para 5.1.3 |

Current MarketMind behaviour: only the NSE ban list (`fo_secban.csv`) is read, and it fails closed (`ban_gate.py`).
**No near-ban warning exists**, and no MWPL utilisation is stored.

Proposal (display only, not a gate; a new ticket):

- Read NSE Clearing's published per-stock FutEq OI and MWPL, read-only, with the file name and URL verified first.
  Today's search did not confirm the exact file, so it is listed as a data gap.
- On a stock-option card and on an open stock-option position:
  - utilisation ≥ 60 %: "NSE is alerting members: FutEq OI is at N % of the market-wide limit (MWPL)".
  - ≥ 95 % at end of day, or on tomorrow's ban list: "enters the F&O ban from the next trading day; while banned,
    trades may only reduce your position".
  - Unknown: "MWPL utilisation unknown", never "OK".
- The warning matters for overnight carry. An exit (a reducing trade) stays allowed during a ban (5.3.2), so this is
  not an intraday exit problem.
- No 70 / 80 / 90 % "near ban" level is proposed for entries: none has a primary source. 80 % is the exit level from
  a ban, not a warning level.

## What more data would firm this up

1. **More taped sessions.** Ten or more sessions with `option_quotes` / `desk_quotes` covering every carded contract
   from the alert to the exit. On 16 Oct the tape covered 70 of 75 entry alerts, and only 22 of the 33 closed exits
   had a tape row within ±120 s.
2. **Quoted depth** (best five bid/ask quantities from the Kite quote) in the tape. Then a fill at the bid can be
   checked against the size available, not assumed.
3. **Last-trade time** (`lastTradeTime`) in the tape, so minutes since the last trade comes from the quote itself.
4. **Paper ledger fills from the tape** (entry at the ask, exit at the bid). Today every row is FALLBACK / CANDLE.
5. **Kite order history** (T-977, read-only `get_orders` / `get_order_history`), so real placement-to-fill times
   replace the candle proxy.
6. **Index options in the sample.** `option_quality.nifty_weekly` (disabled) cannot be calibrated from this data. No
   index-option idea was alerted in these sessions.
7. **A pre-registered traded-minute-share measure** (IEX: 1 %), scored on new sessions only.
8. **NSE FutEq OI / MWPL data** for the near-ban warning.

## Method notes

- Scripts (scratchpad, not committed): `score.py` (extraction, deterministic: a second run on a fresh copy gave the
  same analysis), `analyze.py` (pre-registered selection, bands, comparison).
- In-sample: IEX 107 PE and the 16 Oct contracts of `exit-fills-2026-10-16.md` were known before the study (stated
  in the pre-registration).
- Owner fills (Tracker), as a cross-check from T-973: the liquid stock-option exits on 16 Oct filled in ≤ 17 s, apart
  from a limit above the market (HINDALCO, 74 s). The THIN contract (IEX) waited 58 s for the next buyer, its first
  trade in 11 minutes.
