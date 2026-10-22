# T-1336 results: MIA's own rules on hard-to-exit (THIN) option contracts, after real exit costs

**PROVISIONAL / DESCRIPTIVE. REPLAY / RECORDED DATA.** Scored 22 Oct 2026 after 15:45 IST (nice 19), exactly as
pre-registered in `t1336-hard-to-exit-backtest-prereg.md` (written 14:10 IST, before any outcome). Tool:
`mia/replay_lab/tools/thin_backtest.py`. Database read from a read-only copy taken at 15:46 IST (deleted after). No
Kite call, no rule or config change, no order of any kind. Limits used (`risk.yaml option_quality`): spread <= 2 %,
volume >= 100 lots, OI >= 500 lots, min 1 day to expiry. Costs `costs.yaml` version `1df9549aaf5f`.

## In plain words

- **No. Nothing here is worth turning into a normal alert. Recommendation: keep collecting.** That was fixed in
  advance: 3 development sessions is far below the 40 sessions `validation.yaml` asks for.
- **THIN contracts lost money in both samples once filled at the ask and sold at the bid:** −0.79 R a trade on the
  development days (n 7), −0.65 R on the holdout day 22 Oct (n 23).
- **On 22 Oct the THIN ideas reached T1 before the stop more often than not:** 13 of 23, 57 % (95 % interval 37–74 %).
  They still lost money. The candle model (the card price, the usual paper ledger without a tape) puts them at
  −0.29 R. Real bid/ask fills put them at −0.65 R. The gap is −0.36 R a trade, which is the spread paid on the way in
  and out. **The spread ate the edge.** The signals were not wrong; the contracts were too expensive to trade.
- **OK contracts did not make money here either** (dev −0.25 R, n 9; holdout −1.11 R, n 5, no T1). So this is not
  "THIN bad, OK good". On these few days most ideas lost money after real costs. The difference between buckets is
  not measurable with this n.
- **Most ideas could not be labelled THIN or OK** (49 of 65 in development, 25 of 53 on the holdout day). The rule
  needs a taped quote *at or before* the moment the card was shown. The Desk quotes a card only after it is shown, so
  the first quote is usually seconds later. The live verdict was never journalled either (see "Data gaps"). The
  UNLABELLED group is reported as its own group, never folded into THIN or OK.
- **The only positive cell is not evidence.** INTRADAY_BREAKDOWN UNLABELLED on 19 and 21 Oct made +0.94 R a trade
  (n 19), but 17 of its 19 exits are candle prices with fallback slippage, not a taped bid. It had 3 trades on the
  holdout day (−0.57 R). The pre-registered "worth watching" test needs development > 0 and holdout > 0 with n >= 5 in
  both. **No cell passed it.**

## Table 1: by liquidity bucket

T1 rate = ideas that reached T1 before the stop ÷ closed ideas (an ambiguous bar counts as stop; NONE / EXIT_OTHER
count as not T1). Net R = (taped bid at exit − taped ask at entry) × lot − charges, ÷ planned risk × lot (CANDLE price
where nothing was taped within ±120 s). Candle R = card entry → the idea's own exit price, costs.yaml fallback
slippage. Gap = net R − candle R, paired.

| Part | Bucket | n closed | open (not scored) | T1 | T1 rate (Wilson 95 %) | Net R mean / median | Net R sum | Net ₹ (1 lot, sum) | Candle R mean | Gap |
|---|---|---|---|---|---|---|---|---|---|---|
| Dev (16\*, 19, 21 Oct) | THIN | 7 | 7 | 2 | 29 % (8–64 %) | −0.79 / −0.83 | −5.50 | −18,337 | −0.77 | −0.01 |
| Dev | OK | 9 | 5 | 5 | 56 % (27–81 %) | −0.25 / −0.16 | −2.25 | −8,885 | +0.23 | −0.48 |
| Dev | UNLABELLED | 49 | 15 | 25 | 51 % (37–64 %) | +0.05 / −0.12 | +2.20 | +16,924 | +0.22 | −0.18 |
| **Holdout (22 Oct)** | THIN | 23 | 26 | 13 | 57 % (37–74 %) | −0.65 / −0.68 | −14.86 | −41,359 | −0.29 | −0.36 |
| Holdout | OK | 5 | 12 | 0 | 0 % (0–43 %) | −1.11 / −1.35 | −5.56 | −14,693 | −0.94 | −0.17 |
| Holdout | UNLABELLED | 25 | 17 | 9 | 36 % (20–55 %) | −0.65 / −0.95 | −16.30 | −57,081 | −0.44 | −0.21 |

\* 16 Oct was already scored by T-496 (in-sample). All THIN and OK ideas in development are from 16 Oct: on 19 and 21
Oct no idea could be labelled. Every cell is below `reporting.min_n` (30) except development UNLABELLED (49).
Holdout "open": the copy was taken at 15:46 IST on the holdout day, so ideas still open then (carried STAGED ideas,
exits not yet settled) are counted, not scored.

## Table 2: by family × bucket

| Part | Family / bucket | n | open | T1 rate (Wilson 95 %) | Net R mean | Candle R mean | Fill basis entry / exit (TAPE–CANDLE) |
|---|---|---|---|---|---|---|---|
| Dev | INTRADAY_BREAKDOWN / UNLABELLED | 19 | 5 | 68 % (46–85 %) | +0.94 | +1.19 | 18–1 / 2–17 |
| Dev | INTRADAY_BREAKOUT / UNLABELLED | 8 | 1 | 13 % (2–47 %) | −0.66 | −0.65 | 8–0 / 1–7 |
| Dev | STAGED_BREAKDOWN / OK | 2 | 1 | 0 % (0–66 %) | −1.23 | −1.05 | 2–0 / 1–1 |
| Dev | STAGED_BREAKDOWN / THIN | 5 | 4 | 20 % (4–62 %) | −0.96 | −0.87 | 4–1 / 4–1 |
| Dev | STAGED_BREAKDOWN / UNLABELLED | 13 | 4 | 46 % (23–71 %) | −0.78 | −0.55 | 10–3 / 7–6 |
| Dev | STAGED_BREAKOUT / OK | 7 | 4 | 71 % (36–92 %) | +0.03 | +0.59 | 7–0 / 7–0 |
| Dev | STAGED_BREAKOUT / THIN | 2 | 3 | 50 % (9–91 %) | −0.35 | −0.55 | 2–0 / 1–1 |
| Dev | STAGED_BREAKOUT / UNLABELLED | 9 | 5 | 56 % (27–81 %) | −0.03 | +0.04 | 5–4 / 2–7 |
| Holdout | INTRADAY_BREAKDOWN / OK | 0 | 2 | – | – | – | – |
| Holdout | INTRADAY_BREAKDOWN / THIN | 1 | 6 | 0 % (0–79 %) | −1.18 | −1.08 | 1–0 / 1–0 |
| Holdout | INTRADAY_BREAKDOWN / UNLABELLED | 3 | 6 | 33 % (6–79 %) | −0.57 | −0.46 | 3–0 / 3–0 |
| Holdout | INTRADAY_BREAKOUT / OK | 1 | 0 | 0 % (0–79 %) | −0.39 | −1.08 | 1–0 / 1–0 |
| Holdout | INTRADAY_BREAKOUT / UNLABELLED | 1 | 0 | 100 % (21–100 %) | −0.36 | −0.06 | 1–0 / 0–1 |
| Holdout | STAGED_BREAKDOWN / OK | 3 | 3 | 0 % (0–56 %) | −1.27 | −0.85 | 3–0 / 3–0 |
| Holdout | STAGED_BREAKDOWN / THIN | 19 | 20 | 58 % (36–77 %) | −0.61 | −0.25 | 19–0 / 19–0 |
| Holdout | STAGED_BREAKDOWN / UNLABELLED | 18 | 10 | 33 % (16–56 %) | −0.87 | −0.57 | 18–0 / 18–0 |
| Holdout | STAGED_BREAKOUT / OK | 1 | 7 | 0 % (0–79 %) | −1.35 | −1.07 | 1–0 / 1–0 |
| Holdout | STAGED_BREAKOUT / THIN | 3 | 0 | 67 % (21–94 %) | −0.69 | −0.31 | 3–0 / 3–0 |
| Holdout | STAGED_BREAKOUT / UNLABELLED | 3 | 1 | 33 % (6–79 %) | +0.50 | +0.18 | 3–0 / 3–0 |

## Fill basis counts (every scored row)

| Part | Bucket | Entry TAPE / CANDLE | Exit TAPE / CANDLE | Exit time DETECTED / BAR | Slippage basis |
|---|---|---|---|---|---|
| Dev | THIN | 6 / 1 | 5 / 2 | 7 / 0 | floor 4, floor+half-spread 3 |
| Dev | OK | 9 / 0 | 8 / 1 | 9 / 0 | floor 8, floor+half-spread 1 |
| Dev | UNLABELLED | 41 / 8 | 12 / 37 | 23 / 26 | floor 11, fallback+floor 31, fallback 7 |
| Holdout | THIN | 23 / 0 | 23 / 0 | 23 / 0 | floor 23 |
| Holdout | OK | 5 / 0 | 5 / 0 | 5 / 0 | floor 5 |
| Holdout | UNLABELLED | 25 / 0 | 24 / 1 | 25 / 0 | floor 24, fallback+floor 1 |

"floor" = both sides taped (the half-spread is already in the ask/bid price; only the one-tick floor is added, as in
the paper ledger). "half-spread" = a CANDLE side charged half the labelling quote's spread. "fallback" = a CANDLE side
with no known spread, charged costs.yaml's 0.5 % of premium. On 22 Oct every THIN and OK trade had both sides taped.

## Labels (why so many are UNLABELLED)

| Session | THIN | OK | UNLABELLED: no tape at or before the card | UNLABELLED: tape too old (stale) |
|---|---|---|---|---|
| 16 Oct | 14 | 14 | 26 | 5 |
| 19 Oct | 0 | 0 | 15 | 0 |
| 21 Oct | 0 | 0 | 18 | 0 |
| 22 Oct (holdout) | 49 | 17 | 36 | 5 (+1 no two-sided bid/ask) |

(Counts are all ideas, open ones included: 16 Oct 59, 22 Oct 108. For example 22 Oct THIN 49 = 23 closed + 26 open.) Main THIN reasons: spread above 2 % and OI
below 500 lots on 16 Oct; volume below 100 lots and OI below 500 lots on 22 Oct.

## Data gaps found (each has a ticket)

1. **`idea_alert_snapshots` has 0 rows.** `orchestrator/ideas/journal.record_first_shown` is called only by tests, so
   the live first-shown verdict, bid/ask and time were never journalled. That is why the label had to come from the
   replay alone. Ticket **T-1345**.
2. **The tape has no depth, and THIN contracts are not quoted to their exit.** Kite's full quote has 5-level depth and
   `last_trade_time` (https://kite.trade/docs/connect/v3/market-quotes/, read 22 Oct 2026). The tape does now carry
   `lastTradeTime` on 22 Oct rows, but no depth. Exits on 19 and 21 Oct mostly fell back to candle prices. Ticket
   **T-1344**.
3. The three NSE pages named in the pre-registration could not be opened (timed out); nothing in this report is
   taken from them.

## Decision (as pre-registered)

PROVISIONAL / DESCRIPTIVE. **Keep collecting.** No bucket is proposed for normal alerting, and no limit or rule
change is proposed. Re-score under a new pre-registration after 10 more taped sessions, once T-1344 and T-1345 are
live (labels from the live first-shown verdict, exits with a taped bid and depth).
