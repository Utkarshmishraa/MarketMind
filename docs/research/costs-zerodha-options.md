# Costs of NSE option buying at Zerodha (for `core/config/costs.yaml`)

Date read: **5 Oct 2026** (the `as_of` in costs.yaml). Scope: buying NSE stock/index options and selling them
back before expiry (long premium, intraday or a few sessions). Used by `core/replay_lab/outcomes.py`.

## Charges

| Item | Rate | Side | Source |
|---|---|---|---|
| Brokerage | Rs 20 per executed order | buy and sell (2 orders per round trip) | zerodha.com/charges |
| STT | **0.15 % of premium** (was 0.10 % from 1 Oct 2024; raised by Union Budget 2026-27 from 1 Apr 2026) | sell only | zerodha.com/charges; ICICI Direct, Outlook Money budget notes |
| STT on exercise | 0.15 % of intrinsic value | buyer, only if exercised | zerodha.com/charges — not applied (MIA exits before expiry: intraday option ideas at the F&O close in expiry week, `options.same_day_exit_due`, T-1610) |
| NSE transaction charge | 0.03553 % of premium | both | zerodha.com/charges; "true to label" revision effective 1 Oct 2024 (Zerodha Z-Connect) |
| IPFT | Rs 0.01 per crore of premium (+ GST) | both | zerodha.com/charges — negligible |
| SEBI turnover fee | Rs 10 per crore | both | zerodha.com/charges |
| Stamp duty | 0.003 % (Rs 300 per crore) | buy only | zerodha.com/charges |
| GST | 18 % of brokerage + SEBI fee + transaction charge (+ IPFT) | — | zerodha.com/charges |

Worked example (also a unit test): 1 lot of 50, buy at 100, sell at 120 → brokerage 40, STT 9.00, exchange 3.91,
SEBI 0.01, stamp 0.15, GST 7.92 → Rs 61.0 statutory+broker; plus slippage.

## Slippage

Alerts quote a single price; a real fill crosses the spread. Rule: half the quoted bid-ask spread per side when
a quote is known at that moment; otherwise `slippage.fallback_pct_of_premium_per_side` (0.5 %, an
**uncalibrated** estimate for liquid monthly stock options), never less than one tick (0.05). Replace the
fallback with the measured median half-spread from archived chain snapshots (T-164 / T-183) once ≥ 20 sessions
exist. For a Rs 8 premium the one-tick floor (0.6 % per side) already dominates, which is why cheap options
cost proportionally more.

## Sources

- Zerodha charges (F&O options column): https://zerodha.com/charges
- Zerodha Z-Connect, SEBI "true to label" circular — NSE option transaction charge revision from 1 Oct 2024:
  https://zerodha.com/z-connect/business-updates/sebis-true-to-label-circular
- STT 0.15 % on option premium from 1 Apr 2026 (Budget 2026-27):
  https://www.icicidirect.com/ilearn/futures-and-options/articles/stt-changes-in-budget-2026-what-f-o-traders-should-know,
  https://www.outlookmoney.com/invest/stt-hike-from-april-1-2026-budget-what-it-means-for-futures-and-options-traders
- Zerodha support, how STT is calculated:
  https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated
- NSE circular on transaction charges (archive): https://nsearchives.nseindia.com/content/circulars/FA56129.pdf
  (the fetch timed out on 5 Oct; the rate was taken from Zerodha's charges page, which itemises NSE's rate)

Limitations: brokerage-side rounding on contract notes (STT to the rupee) is not reproduced (< Rs 1 per trade);
partial exits at T1/T2/T3 would add orders and are not modelled by the labeller (T-186 experiments). Recheck after
every Union Budget and NSE fee circular.
