# T-557 / T-596: target and exit study for staged option ideas, with the underlying-first view (REPLAY, decision pending)

Claude quant review, 9 Oct 2026 (after the close). Tickets T-557 (targets and exits rework, proposal 2 of
`A-signals-and-ideas.md`) and T-596 (user decision D-19: judge the signal on the underlying first,
`expert-D19-D22.md`). **This is a replay study. Nothing live was changed.** No setting, idea, database or service was
touched, and the live services were not called. Trade management stays the user's decision.

> **Verdict in one paragraph.** Today's staged ideas show **no directional edge on the underlying**. Over two years of
> real 1-minute underlying bars (53,886 ideas, 499 sessions), the underlying reaches its T1 level before its stop
> *less* often than a driftless random walk with the same distances, the same volatility and the same time left
> (held-out: stock CE 52.8 % vs 56.6 %, stock PE 54.1 % vs 56.3 %, NIFTY 46.4 % vs 51.9 %, BANKNIFTY 45.9 % vs
> 54.6 %). It also loses on the underlying after a cost proxy in every family. Under D-19 no family passes the gate,
> so **no option-side retuning (pricing, targets, T1 handling) should be adopted on this evidence**. The premium-side
> variants were all run and are reported below. Three of them beat today's rules in both layers and both periods:
> **D1** (stop to cost at T1, no trailing in between), **C2** (T1 at least 1.3 R, after Zerodha Varsity) and **E1**
> (no activation after 14:45). The gains are small, from ₹4 to ₹154 per lot per idea. Every interval includes zero,
> and none of them makes the MODELLED expectancy positive. Re-pricing at activation (A1/A2) and √time targets (B1/B2)
> change almost nothing or do worse. Booking at T1 (D3, D4, X5) is the worst choice in every period: a bigger hit
> rate, but less money.

## 1. Question and scope

Findings answered (`A-signals-and-ideas.md` F4-F7):
- T1 sits a median 0.73 R from entry.
- Premium targets are priced once at IDEA time and never re-priced at activation.
- Targets ignore the time left in the session.
- Nothing is booked at T1, so a T1 touch often ends at ₹0.

D-19 / T-596 adds three requirements:
- Store each trade's underlying path.
- For every variant, report the underlying-only result next to the MODELLED and REAL_OPTION premium results, per family.
- Mark whether the underlying beats the random-walk baseline (61 % at 0.28 vs 0.44 ATR) on the hold-out.

## 2. Method

**Code basis.** All runs used commit `d29e879`, the rules of the 9 Oct session (`config/ideas.yaml`, trailing apply
step 0.5 R, lock 0.75 R, at most 3 notices). The runs used a read-only snapshot of that commit plus the new study tool. The
working tree was not used, because two later `staged.py` commits landed during the study (see §8). The tool is
`mia/replay_lab/tools/target_exit_study.py` (new; tests: `mia/orchestrator/tests/test_target_exit_study.py`, 19
tests).

**Candidates.** `extract` runs the live staged engine (`simulate_staged`, via `replay_lab/backtest/engine.py`
`_staged_ideas`) over the backtest cache. It keeps one row per ACTIVATED idea:
- the IDEA-time premium entry, stop and targets;
- the activation minute and spot;
- the daily ATR and the IDEA's underlying invalidation;
- the 1-minute **premium** and **underlying** paths from the bar after activation to 15:15.

There are two layers, never mixed (docs/BACKTEST.md):
- **REAL_OPTION:** real Kite 1-minute premiums of the contracts in today's NFO catalogue.
- **MODELLED:** Black-Scholes premiums from the underlying's 1-minute bars, with the backtest's realised-volatility IV
  proxy (×1.15, uncalibrated), a constant IV and today's lot sizes.

**Exit simulation.** `orchestrator.ideas.lifecycle.step_option`, the live code, runs on 1-minute bars with these rules:
- a bar that touches both the stop and a target counts as the stop (T-053);
- a gap through the stop fills at the open (Q-008);
- a trade still open is closed at the close of the last bar ending by **15:15** (`config/early_exit.yaml` `last_exit_ist`).

Every variant uses the same exit, so carrying overnight (allowed for options) is not studied.

**Costs.** `replay_lab.outcomes.costs_for` with `config/costs.yaml` (as_of 2026-10-09, version `2dca8f5fa392`), for 1 lot:
- brokerage ₹20 per order, STT 0.15 % on the sell side, NSE 0.03553 %, SEBI fee, stamp duty and GST;
- slippage at the file's **uncalibrated** fallback of 0.5 % of premium per side;
- a split exit (D4) is costed as 2 lots with one buy order and two sell orders, then divided by 2. Options trade in
  whole lots, so "book half" needs at least 2 lots.

**Pre-registered variants** (fixed before any result was computed; the definitions are in the tool's `VARIANTS`):

| Code | Rule | Source of the number |
|---|---|---|
| B0 | Today's rules: IDEA-time ladder; T1 moves the stop to cost, T2 moves it to T1, T3 closes; trailing on | repo config |
| D1 | B0 without trailing between targets (stop to cost at T1 is kept) | variant of the repo rule |
| D2 | Hold for T3 with a static stop (T1 and T2 do not move the stop) | - |
| D3 | Exit everything at T1, static stop (the validation.yaml labelling policy) | repo `labelling.exit_policy` |
| D4 | Book half at T1; the other half follows B0 | - |
| A1 | Re-price stop and targets at activation: the `staged_levels` formula with the activation spot, time and the entry's IV | proposal 2(a) |
| A2 | A1, with the targets also priced half of the time left later (theta) | half: **to calibrate** |
| B1 / B2 | A1 / A2, with the target ATR multiples × √(minutes left to 15:30 / 375) | Varsity √time; the multiple is **to calibrate** |
| C1 | No trade when T1 is below 1.3 R | Zerodha Varsity: for every ₹1 risked, expect at least ₹1.3 ([Dow Theory part 2, §18.5](https://zerodha.com/varsity/chapter/dow-theory-part-2/), read 9 Oct 2026; the checklist in §18.6 prefers 1.5 for active traders) |
| C2 | Stretch the ladder so that T1 = 1.3 R (T2 and T3 keep their R ratios) | as C1 |
| E1 | No activation after 14:45 | repo `config/risk.yaml` `last_new_entry_time_ist` |
| E2 | No activation after 12:30 | **to calibrate** (from the 9 Oct observation) |
| X1-X6 | Combinations: A2+C2, A2+C2+D4, A2+C2+D3, A2+C2+D4+E1, A2+D4, A2+C2+D3+E1 | - |

**Underlying label (T-596 / D-19).** For each idea and variant:
- entry = the spot at activation;
- stop = the IDEA's underlying invalidation;
- T1-T3 = the underlying levels the premium targets were priced from (IDEA spot ± 0.28 / 0.52 / 0.76 ATR, stop 0.44 ATR);
- A and B variants re-anchor on the activation spot (theta does not exist on the underlying, so A1 = A2 there);
- C, D and E variants apply the same rule to the underlying;
- a PE idea is mirrored around its entry, and the exit uses the same `step_option`;
- result in R of the underlying risk;
- net R uses a cost proxy: `costs.yaml` `futures` for an index (that block has no slippage line, so the index cost
  is a lower bound) and `equity_intraday` for a stock, at one lot of quantity.

Two no-skill rates are reported:
1. **untimed**: b / (a + b), the closed form in `replay_lab/baseline.py`. It is 61.1 % at 0.28 / 0.44 ATR. With
   IDEA-time levels it is higher (about 72-76 %), because the underlying has usually moved toward T1 before the premium
   activates.
2. **timed**: the same driftless walk, which must also reach T1 before the 15:15 exit. This uses a two-barrier
   first-passage series with each trade's own 1-minute variance; it was checked against a Monte Carlo run (0.418 vs
   0.4135). The trades count an unresolved idea as a miss, so the timed rate is the fair comparison. The untimed 61 %
   overstates what a no-skill rule could reach before 15:15.

"Beats" is shown as point estimate / Wilson 95 % lower bound above the baseline.

**Development and held-out split.** The split was fixed before any evaluation, with `replay_lab/splits.py` and
`config/validation.yaml`:
- the latest 25 % of each layer's sessions is held out;
- the calibration sessions 29 Sep-1 Oct are never held out;
- **9 Oct 2026 is also never held out**, because the variants were designed from it (added to the tool as `LOOKED_AT`, T-219 rule).

| Layer | Development | Held-out |
|---|---|---|
| REAL_OPTION | 30 sessions, 10 Aug-9 Oct 2026 (incl. 29 Sep-1 Oct and 9 Oct), 267 ideas | 5 sessions: 28 Sep, 5-8 Oct 2026, 409 ideas |
| MODELLED | 378 sessions, 7 Oct 2024-9 Apr 2026 (+ 29 Sep-1 Oct, 9 Oct), 41,110 ideas | 121 sessions, 10 Apr-8 Oct 2026, 12,776 ideas |

**Statistics.**
- Wilson 95 % intervals for hit rates.
- A session-clustered bootstrap (2,000 resamples, seed 557) for the mean net result. Trades in one session are correlated.
- Max drawdown on the cumulative net ₹ per lot, ordered by activation time, taking every idea at 1 lot (a comparison
  measure, not a sizing).
- 19 variants were tested, with no multiple-testing adjustment. Read small differences as noise.

## 3. Data coverage

| Layer | Ideas | Sessions | Underlyings | NIFTY ideas | BANKNIFTY ideas |
|---|---|---|---|---|---|
| REAL_OPTION | 676 | 35 (10 Aug-9 Oct 2026) | 206 | 2 | 0 |
| MODELLED | 53,886 | 499 (7 Oct 2024-9 Oct 2026) | 218 (F&O stocks + indices) | 278 since 20 Nov 2024 | 253 since 20 Nov 2024 |

Index sessions from 20 Nov 2024 are reported as the index families. That is the date SEBI's one-weekly-expiry rule
started (SEBI/HO/MRD/TPD-1/P/CIR/2024/132, para 5.5.2-5.5.3, as cited in `expert-D19-D22.md`). Earlier index sessions
and FINNIFTY / MIDCPNIFTY are in the appendix. REAL_OPTION depth is thin before late September. Only strikes near
today's price were fetched (3 each side, 2 expiries), so older sessions have fewer ideas.

**Fidelity check (replay vs live).** Replaying 9 Oct gives the same figures the post-session review measured on the live
records:
- ideas: 52 in the replay, 52 activated in the review;
- T1 before stop: 30.8 % vs 33 %;
- median T1: 0.73 R vs 0.73 R;
- stops: 11 vs 11.

## 4. Results: premium, net of costs (₹ per lot per idea)

Development first, held-out second, for each layer. Every variant sees the same candidates.

#### REAL_OPTION premium, all ideas, development

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 37.5 % | 457 | 49 [-864 to 1,035] | +0.055 | 13,143 | -95,007 |
| D1 stop to cost at T1, no trailing | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 39.3 % | 482 | 74 [-844 to 1,080] | +0.067 | 19,800 | -92,982 |
| D2 hold for T3, static stop | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 41.2 % | 312 | -95 [-1,034 to 909] | +0.016 | -25,382 | -108,486 |
| D3 exit all at T1, static stop | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 50.9 % | 134 | -272 [-696 to 193] | -0.060 | -72,602 | -90,736 |
| D4 book half at T1, rest live | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 47.2 % | 305 | -97 [-760 to 633] | +0.001 | -25,859 | -81,930 |
| A1 re-price at activation | 267 | 30 | 0 | 0.71 | 42.7 % [37-49] | 16.5 % | 15.7 % | 37.1 % | 405 | -2 [-906 to 971] | +0.047 | -632 | -100,102 |
| A2 re-price at activation + theta | 267 | 30 | 0 | 0.70 | 43.1 % [37-49] | 16.5 % | 15.7 % | 37.1 % | 404 | -3 [-902 to 966] | +0.047 | -849 | -99,512 |
| B1 A1 + sqrt(time left) | 261 | 29 | 6 | 0.53 | 54.0 % [48-60] | 16.1 % | 21.8 % | 39.1 % | 352 | 8 [-842 to 873] | +0.044 | 2,186 | -88,770 |
| B2 A2 + sqrt(time left) | 261 | 29 | 6 | 0.52 | 54.0 % [48-60] | 16.1 % | 21.8 % | 39.1 % | 349 | 5 [-842 to 868] | +0.043 | 1,388 | -88,770 |
| C1 skip if T1 < 1.3R | 0 | 0 | 267 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 267 | 30 | 0 | 1.30 | 26.2 % [21-32] | 20.2 % | 4.9 % | 39.0 % | 493 | 85 [-869 to 1,117] | +0.086 | 22,712 | -94,599 |
| E1 no activation after 14:45 | 246 | 30 | 21 | 0.70 | 47.2 % [41-53] | 17.9 % | 17.5 % | 39.0 % | 514 | 128 [-834 to 1,216] | +0.087 | 31,481 | -92,347 |
| E2 no activation after 12:30 | 166 | 26 | 101 | 0.70 | 51.8 % [44-59] | 21.7 % | 21.7 % | 38.6 % | 513 | 128 [-1,143 to 1,626] | +0.128 | 21,218 | -61,456 |
| X1 A2 + C2 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 38.6 % | 411 | 4 [-925 to 1,001] | +0.065 | 942 | -99,183 |
| X2 A2 + C2 + D4 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 40.8 % | 307 | -98 [-940 to 803] | +0.024 | -26,191 | -98,869 |
| X3 A2 + C2 + D3 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 42.7 % | 118 | -288 [-1,073 to 599] | -0.038 | -76,863 | -113,994 |
| X4 A2 + C2 + D4 + E1 | 246 | 30 | 21 | 1.30 | 26.8 % [22-33] | 21.5 % | 4.5 % | 42.7 % | 351 | -32 [-918 to 963] | +0.053 | -7,853 | -93,248 |
| X5 A2 + D4 | 267 | 30 | 0 | 0.70 | 43.1 % [37-49] | 16.5 % | 15.7 % | 46.8 % | 265 | -137 [-796 to 585] | -0.004 | -36,538 | -88,218 |
| X6 A2 + C2 + D3 + E1 | 246 | 30 | 21 | 1.30 | 26.8 % [22-33] | 21.5 % | 4.5 % | 44.7 % | 146 | -238 [-1,088 to 715] | -0.014 | -58,525 | -106,720 |

#### REAL_OPTION premium, all ideas, held_out

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 49.9 % | 1,088 | 748 [-725 to 1,865] | +0.248 | 305,994 | -78,520 |
| D1 stop to cost at T1, no trailing | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 52.1 % | 1,243 | 902 [-582 to 2,162] | +0.299 | 368,848 | -68,417 |
| D2 hold for T3, static stop | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 59.2 % | 1,425 | 1,082 [-715 to 2,524] | +0.359 | 442,732 | -73,579 |
| D3 exit all at T1, static stop | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 66.0 % | 746 | 408 [-355 to 973] | +0.132 | 167,066 | -52,927 |
| D4 book half at T1, rest live | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 61.1 % | 872 | 540 [-579 to 1,352] | +0.179 | 220,742 | -67,664 |
| A1 re-price at activation | 409 | 5 | 0 | 0.72 | 56.0 % [51-61] | 14.2 % | 18.3 % | 50.6 % | 1,152 | 811 [-705 to 2,010] | +0.252 | 331,727 | -74,215 |
| A2 re-price at activation + theta | 409 | 5 | 0 | 0.71 | 56.7 % [52-61] | 13.9 % | 18.3 % | 50.6 % | 1,127 | 787 [-762 to 1,988] | +0.246 | 321,900 | -81,011 |
| B1 A1 + sqrt(time left) | 409 | 5 | 0 | 0.58 | 68.0 % [63-72] | 13.9 % | 24.9 % | 48.7 % | 1,040 | 700 [-663 to 1,825] | +0.227 | 286,351 | -74,363 |
| B2 A2 + sqrt(time left) | 409 | 5 | 0 | 0.57 | 68.0 % [63-72] | 13.9 % | 24.9 % | 48.7 % | 1,025 | 685 [-662 to 1,800] | +0.223 | 280,272 | -73,464 |
| C1 skip if T1 < 1.3R | 0 | 0 | 409 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 409 | 5 | 0 | 1.30 | 32.8 % [28-38] | 16.1 % | 2.7 % | 53.1 % | 1,235 | 894 [-673 to 2,031] | +0.305 | 365,737 | -73,024 |
| E1 no activation after 14:45 | 401 | 5 | 8 | 0.71 | 58.4 % [54-63] | 14.2 % | 19.5 % | 49.6 % | 1,101 | 760 [-751 to 1,869] | +0.252 | 304,575 | -78,316 |
| E2 no activation after 12:30 | 309 | 5 | 100 | 0.71 | 65.0 % [60-70] | 16.5 % | 24.9 % | 50.8 % | 1,251 | 901 [-802 to 2,133] | +0.325 | 278,502 | -66,305 |
| X1 A2 + C2 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 52.8 % | 1,271 | 930 [-729 to 2,154] | +0.296 | 380,179 | -77,403 |
| X2 A2 + C2 + D4 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 54.8 % | 1,131 | 794 [-672 to 1,869] | +0.250 | 324,670 | -77,412 |
| X3 A2 + C2 + D3 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 60.1 % | 1,069 | 729 [-668 to 1,802] | +0.233 | 297,971 | -85,145 |
| X4 A2 + C2 + D4 + E1 | 401 | 5 | 8 | 1.30 | 32.4 % [28-37] | 16.5 % | 2.2 % | 54.6 % | 1,145 | 806 [-696 to 1,873] | +0.254 | 323,251 | -77,208 |
| X5 A2 + D4 | 409 | 5 | 0 | 0.71 | 56.7 % [52-61] | 13.9 % | 18.3 % | 61.6 % | 905 | 573 [-600 to 1,435] | +0.177 | 234,169 | -70,386 |
| X6 A2 + C2 + D3 + E1 | 401 | 5 | 8 | 1.30 | 32.4 % [28-37] | 16.5 % | 2.2 % | 60.1 % | 1,082 | 740 [-692 to 1,806] | +0.237 | 296,552 | -84,941 |

#### MODELLED premium, all ideas, development

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 37.2 % | 288 | -52 [-146 to 44] | -0.016 | -2,117,861 | -3,504,581 |
| D1 stop to cost at T1, no trailing | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 38.2 % | 292 | -48 [-149 to 59] | -0.013 | -1,968,207 | -3,491,125 |
| D2 hold for T3, static stop | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 42.2 % | 310 | -30 [-150 to 96] | -0.007 | -1,222,025 | -3,273,754 |
| D3 exit all at T1, static stop | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 51.3 % | 203 | -136 [-209 to -59] | -0.042 | -5,609,596 | -5,996,792 |
| D4 book half at T1, rest live | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 48.1 % | 245 | -90 [-171 to -7] | -0.027 | -3,693,623 | -4,373,949 |
| A1 re-price at activation | 41105 | 378 | 5 | 0.72 | 40.3 % [40-41] | 18.9 % | 8.3 % | 37.4 % | 293 | -47 [-144 to 54] | -0.014 | -1,913,346 | -3,385,029 |
| A2 re-price at activation + theta | 41076 | 378 | 34 | 0.71 | 40.9 % [40-41] | 18.8 % | 8.4 % | 37.3 % | 291 | -49 [-147 to 50] | -0.015 | -2,011,965 | -3,472,393 |
| B1 A1 + sqrt(time left) | 40602 | 377 | 508 | 0.59 | 52.1 % [52-53] | 18.1 % | 13.8 % | 37.3 % | 281 | -52 [-149 to 43] | -0.016 | -2,121,608 | -3,391,418 |
| B2 A2 + sqrt(time left) | 40563 | 377 | 547 | 0.58 | 52.8 % [52-53] | 18.0 % | 14.0 % | 37.3 % | 281 | -52 [-148 to 42] | -0.016 | -2,095,638 | -3,416,736 |
| C1 skip if T1 < 1.3R | 0 | 0 | 41110 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 41110 | 378 | 0 | 1.30 | 21.2 % [21-22] | 22.1 % | 2.0 % | 38.5 % | 300 | -40 [-141 to 67] | -0.012 | -1,636,301 | -3,508,815 |
| E1 no activation after 14:45 | 38351 | 377 | 2759 | 0.72 | 43.9 % [43-44] | 20.9 % | 9.5 % | 38.2 % | 302 | -36 [-135 to 65] | -0.010 | -1,381,491 | -2,908,065 |
| E2 no activation after 12:30 | 29042 | 376 | 12068 | 0.72 | 49.0 % [48-50] | 24.7 % | 11.5 % | 38.1 % | 343 | 12 [-111 to 135] | +0.004 | 354,539 | -1,511,683 |
| X1 A2 + C2 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 38.8 % | 304 | -36 [-140 to 74] | -0.011 | -1,476,442 | -3,487,727 |
| X2 A2 + C2 + D4 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 41.0 % | 284 | -54 [-151 to 48] | -0.016 | -2,213,609 | -3,803,757 |
| X3 A2 + C2 + D3 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 44.2 % | 268 | -71 [-175 to 36] | -0.020 | -2,930,346 | -4,104,761 |
| X4 A2 + C2 + D4 + E1 | 38319 | 377 | 2791 | 1.30 | 21.7 % [21-22] | 22.7 % | 1.9 % | 42.3 % | 297 | -39 [-143 to 66] | -0.011 | -1,479,598 | -3,192,628 |
| X5 A2 + D4 | 41076 | 378 | 34 | 0.71 | 40.9 % [40-41] | 18.8 % | 8.4 % | 48.3 % | 248 | -87 [-170 to -0] | -0.027 | -3,572,805 | -4,325,018 |
| X6 A2 + C2 + D3 + E1 | 38319 | 377 | 2791 | 1.30 | 21.7 % [21-22] | 22.7 % | 1.9 % | 45.8 % | 280 | -58 [-167 to 52] | -0.016 | -2,214,259 | -3,492,699 |

#### MODELLED premium, all ideas, held_out

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 37.2 % | 220 | -134 [-296 to 26] | -0.036 | -1,708,922 | -2,309,313 |
| D1 stop to cost at T1, no trailing | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 38.3 % | 231 | -123 [-291 to 43] | -0.033 | -1,566,526 | -2,214,283 |
| D2 hold for T3, static stop | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 41.5 % | 230 | -124 [-311 to 62] | -0.032 | -1,582,801 | -2,452,304 |
| D3 exit all at T1, static stop | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 49.4 % | 129 | -225 [-336 to -116] | -0.065 | -2,871,223 | -3,096,495 |
| D4 book half at T1, rest live | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 46.7 % | 173 | -176 [-308 to -47] | -0.049 | -2,253,567 | -2,666,569 |
| A1 re-price at activation | 12775 | 121 | 1 | 0.72 | 37.4 % [37-38] | 18.2 % | 7.5 % | 37.4 % | 226 | -128 [-297 to 38] | -0.035 | -1,632,308 | -2,250,030 |
| A2 re-price at activation + theta | 12768 | 121 | 8 | 0.71 | 38.0 % [37-39] | 18.1 % | 7.6 % | 37.5 % | 225 | -129 [-297 to 35] | -0.035 | -1,641,143 | -2,245,133 |
| B1 A1 + sqrt(time left) | 12608 | 121 | 168 | 0.58 | 49.1 % [48-50] | 17.8 % | 13.3 % | 37.1 % | 179 | -169 [-319 to -10] | -0.045 | -2,130,166 | -2,644,931 |
| B2 A2 + sqrt(time left) | 12597 | 121 | 179 | 0.57 | 49.9 % [49-51] | 17.7 % | 13.5 % | 37.1 % | 180 | -169 [-319 to -11] | -0.045 | -2,123,637 | -2,638,921 |
| C1 skip if T1 < 1.3R | 1 | 1 | 12775 | 1.43 | 0.0 % [0-79] | 0.0 % | 0.0 % | 0.0 % | -125 | -199 [n/a] | -0.284 | -199 | -199 |
| C2 raise T1 to 1.3R | 12776 | 121 | 0 | 1.30 | 18.5 % [18-19] | 20.9 % | 1.7 % | 38.1 % | 240 | -114 [-296 to 67] | -0.032 | -1,457,076 | -2,224,143 |
| E1 no activation after 14:45 | 11882 | 121 | 894 | 0.72 | 40.9 % [40-42] | 20.2 % | 8.5 % | 38.2 % | 229 | -124 [-293 to 48] | -0.033 | -1,476,581 | -2,081,289 |
| E2 no activation after 12:30 | 8886 | 121 | 3890 | 0.72 | 44.5 % [44-46] | 24.5 % | 9.8 % | 37.0 % | 167 | -180 [-358 to 13] | -0.045 | -1,601,819 | -2,243,523 |
| X1 A2 + C2 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 38.3 % | 234 | -120 [-306 to 62] | -0.034 | -1,534,277 | -2,326,882 |
| X2 A2 + C2 + D4 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 40.2 % | 209 | -143 [-307 to 20] | -0.040 | -1,825,240 | -2,468,167 |
| X3 A2 + C2 + D3 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 43.1 % | 188 | -165 [-327 to -9] | -0.046 | -2,111,166 | -2,742,863 |
| X4 A2 + C2 + D4 + E1 | 11875 | 121 | 901 | 1.30 | 19.1 % [18-20] | 21.4 % | 1.6 % | 41.5 % | 217 | -134 [-306 to 41] | -0.038 | -1,595,954 | -2,250,279 |
| X5 A2 + D4 | 12768 | 121 | 8 | 0.71 | 38.0 % [37-39] | 18.1 % | 7.6 % | 46.9 % | 176 | -173 [-309 to -40] | -0.048 | -2,211,109 | -2,624,883 |
| X6 A2 + C2 + D3 + E1 | 11875 | 121 | 901 | 1.30 | 19.1 % [18-20] | 21.4 % | 1.6 % | 44.6 % | 196 | -158 [-329 to 15] | -0.043 | -1,872,061 | -2,521,399 |

#### Net Rs per lot versus the baseline (variant minus B0), premium, all ideas

| Variant | REAL dev | REAL held-out | MODELLED dev | MODELLED held-out | Better in all four? |
|---|---|---|---|---|---|
| D1 stop to cost at T1, no trailing | +25 | +154 | +4 | +11 | yes |
| D2 hold for T3, static stop | -144 | +334 | +22 | +10 | no |
| D3 exit all at T1, static stop | -321 | -340 | -85 | -91 | no |
| D4 book half at T1, rest live | -146 | -208 | -38 | -43 | no |
| A1 re-price at activation | -52 | +63 | +5 | +6 | no |
| A2 re-price at activation + theta | -52 | +39 | +3 | +5 | no |
| B1 A1 + sqrt(time left) | -41 | -48 | -1 | -35 | no |
| B2 A2 + sqrt(time left) | -44 | -63 | -0 | -35 | no |
| C1 skip if T1 < 1.3R | no trades | no trades | no trades | -65 | no |
| C2 raise T1 to 1.3R | +36 | +146 | +12 | +20 | yes |
| E1 no activation after 14:45 | +79 | +11 | +15 | +9 | yes |
| E2 no activation after 12:30 | +79 | +153 | +64 | -47 | no |
| X1 A2 + C2 | -46 | +181 | +16 | +14 | no |
| X2 A2 + C2 + D4 | -147 | +46 | -2 | -9 | no |
| X3 A2 + C2 + D3 | -337 | -20 | -20 | -32 | no |
| X4 A2 + C2 + D4 + E1 | -81 | +58 | +13 | -1 | no |
| X5 A2 + D4 | -186 | -176 | -35 | -39 | no |
| X6 A2 + C2 + D3 + E1 | -287 | -9 | -6 | -24 | no |

#### Baseline by activation time (development), premium

| Layer | Bucket | n | T1 before stop | Net Rs/lot | Net R |
|---|---|---|---|---|---|
| REAL_OPTION | 09:15-10:30 | 76 | 48.7 % | -544 | -0.051 |
| REAL_OPTION | 10:30-12:30 | 88 | 55.7 % | 750 | +0.299 |
| REAL_OPTION | 12:30-15:15 | 103 | 29.1 % | -112 | -0.075 |
| MODELLED | 09:15-10:30 | 14256 | 53.2 % | 89 | +0.022 |
| MODELLED | 10:30-12:30 | 14630 | 45.0 % | -65 | -0.014 |
| MODELLED | 12:30-15:15 | 11453 | 24.4 % | -187 | -0.058 |

How to read section 4:
- **MODELLED (2 years):** today's rules lose ₹52 per lot per idea in development and ₹134 in the held-out. Both
  intervals include zero.
- **REAL_OPTION:** the held-out is five sessions of a strong market (28 Sep, 5-8 Oct). Its +₹748 is a regime result,
  not an estimate of the edge. Development is +₹49, with an interval from -₹864 to +₹1,035.
- **Late ideas:** in MODELLED (n = 11,453), ideas activated 12:30-15:15 are the worst bucket: -₹187 per lot, T1 24 %. In REAL_OPTION their T1 rate is 29 %, but the 09:15-10:30 bucket lost more (-₹544, n = 76).
- **T1 handling:** exiting at T1 (D3) raises the net win rate to 49-66 % but lowers the money in every period.
  Booking half at T1 (D4) sits in between. Today's ₹0-after-T1 outcome is a *display* problem (T-558), not a money
  problem. Holding the runner pays for the T1-only exits.

## 5. Results: D-19 underlying first (T-596)

Each table shows, per variant, the underlying-only row and the premium row for each layer. The underlying rows of the
MODELLED set use **real underlying bars** over two years; only the premium there is modelled. Below are the four
families named in D-19 for five representative variants. **Every variant × family × period** is in the appendix
`T-557-exit-study-tables.md`.

#### D-19, STOCK_CE, development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.080 [-0.103 to -0.058] | - |
| B0 baseline (live rules) | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.016 | -57 [-176 to 58] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.265 [-0.413 to -0.109] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.195 | -755 [-1,503 to 398] |
| A1 re-price at activation | underlying (MODELLED set) | 19051 | 40.5 % [40-41] | 19.4 % | 61.1 % | no / no | 42.6 % | no / no | -0.089 [-0.120 to -0.061] | - |
| A1 re-price at activation | MODELLED premium | 19531 | 40.3 % [40-41] | 18.6 % | - | - | - | - | -0.015 | -57 [-180 to 64] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 108 | 35.2 % [27-45] | 25.9 % | 61.1 % | no / no | 42.4 % | no / no | -0.329 [-0.515 to -0.121] | - |
| A1 re-price at activation | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.208 | -813 [-1,602 to 378] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.081 [-0.105 to -0.059] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.013 | -49 [-182 to 78] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.249 [-0.406 to -0.100] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.194 | -740 [-1,525 to 370] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 19049 | 13.7 % [13-14] | 16.0 % | 44.6 % | no / no | 13.4 % | yes / no | -0.071 [-0.101 to -0.044] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 19532 | 20.9 % [20-22] | 21.5 % | - | - | - | - | -0.009 | -38 [-170 to 89] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 108 | 14.8 % [9-23] | 25.9 % | 48.7 % | no / no | 19.9 % | no / no | -0.307 [-0.481 to -0.139] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 111 | 12.6 % [8-20] | 24.3 % | - | - | - | - | -0.203 | -803 [-1,568 to 257] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 18212 | 57.1 % [56-58] | 13.2 % | 73.3 % | no / no | 59.8 % | no / no | -0.079 [-0.104 to -0.055] | - |
| E1 no activation after 14:45 | MODELLED premium | 18214 | 43.7 % [43-44] | 20.3 % | - | - | - | - | -0.011 | -45 [-171 to 83] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 100 | 53.0 % [43-62] | 20.0 % | 72.5 % | no / no | 59.6 % | no / no | -0.268 [-0.413 to -0.091] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 100 | 41.0 % [32-51] | 20.0 % | - | - | - | - | -0.185 | -719 [-1,521 to 585] |

#### D-19, STOCK_CE, held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.099 [-0.134 to -0.063] | - |
| B0 baseline (live rules) | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.049 | -184 [-355 to -8] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.037 [-0.460 to +0.239] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.052 | -208 [-1,614 to 896] |
| A1 re-price at activation | underlying (MODELLED set) | 6201 | 39.4 % [38-41] | 19.6 % | 61.1 % | no / no | 42.4 % | no / no | -0.117 [-0.162 to -0.074] | - |
| A1 re-price at activation | MODELLED premium | 6340 | 39.2 % [38-40] | 19.2 % | - | - | - | - | -0.047 | -174 [-352 to 8] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 166 | 44.0 % [37-52] | 26.5 % | 61.1 % | no / no | 47.5 % | no / no | -0.075 [-0.624 to +0.251] | - |
| A1 re-price at activation | REAL_OPTION premium | 166 | 44.6 % [37-52] | 25.3 % | - | - | - | - | -0.055 | -218 [-1,625 to 875] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.099 [-0.135 to -0.062] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.048 | -178 [-366 to 13] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.050 [-0.479 to +0.223] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.072 | -270 [-1,767 to 797] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 6200 | 14.0 % [13-15] | 16.4 % | 44.6 % | no / no | 13.4 % | yes / no | -0.108 [-0.152 to -0.062] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 6340 | 20.1 % [19-21] | 22.1 % | - | - | - | - | -0.048 | -162 [-361 to 47] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 166 | 19.9 % [14-27] | 26.5 % | 44.8 % | no / no | 18.9 % | yes / no | -0.028 [-0.555 to +0.323] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 166 | 21.1 % [16-28] | 29.5 % | - | - | - | - | +0.003 | -79 [-1,674 to 1,168] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 5935 | 54.4 % [53-56] | 13.8 % | 72.3 % | no / no | 58.4 % | no / no | -0.100 [-0.137 to -0.061] | - |
| E1 no activation after 14:45 | MODELLED premium | 5936 | 42.3 % [41-44] | 21.2 % | - | - | - | - | -0.046 | -173 [-358 to 23] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 163 | 58.9 % [51-66] | 22.1 % | 70.3 % | no / no | 60.1 % | no / no | -0.048 [-0.460 to +0.227] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 163 | 46.6 % [39-54] | 25.2 % | - | - | - | - | -0.054 | -216 [-1,614 to 922] |

#### D-19, STOCK_PE, development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.073 [-0.106 to -0.040] | - |
| B0 baseline (live rules) | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.018 | -56 [-211 to 101] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | +0.011 [-0.240 to +0.185] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.233 | 622 [-805 to 1,602] |
| A1 re-price at activation | underlying (MODELLED set) | 20183 | 41.0 % [40-42] | 19.7 % | 61.1 % | no / no | 41.9 % | no / no | -0.087 [-0.130 to -0.043] | - |
| A1 re-price at activation | MODELLED premium | 20735 | 40.2 % [40-41] | 19.2 % | - | - | - | - | -0.016 | -48 [-212 to 118] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 155 | 45.2 % [38-53] | 18.1 % | 61.1 % | no / no | 43.6 % | yes / no | +0.027 [-0.296 to +0.252] | - |
| A1 re-price at activation | REAL_OPTION premium | 156 | 46.8 % [39-55] | 15.4 % | - | - | - | - | +0.229 | 575 [-850 to 1,559] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.075 [-0.108 to -0.041] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.017 | -58 [-231 to 116] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | +0.008 [-0.244 to +0.180] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.253 | 653 [-858 to 1,722] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 20182 | 12.2 % [12-13] | 16.3 % | 44.6 % | no / no | 12.5 % | no / no | -0.079 [-0.124 to -0.035] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 20738 | 21.4 % [21-22] | 22.6 % | - | - | - | - | -0.017 | -52 [-222 to 125] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 155 | 24.5 % [18-32] | 16.1 % | 46.4 % | no / no | 16.8 % | yes / yes | -0.044 [-0.277 to +0.130] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 156 | 35.9 % [29-44] | 17.3 % | - | - | - | - | +0.291 | 717 [-804 to 1,776] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 19304 | 61.1 % [60-62] | 12.5 % | 75.2 % | no / no | 61.8 % | no / no | -0.072 [-0.105 to -0.038] | - |
| E1 no activation after 14:45 | MODELLED premium | 19305 | 44.0 % [43-45] | 21.4 % | - | - | - | - | -0.012 | -37 [-194 to 128] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 146 | 67.8 % [60-75] | 12.3 % | 75.8 % | no / no | 65.8 % | yes / no | +0.025 [-0.229 to +0.203] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 146 | 51.4 % [43-59] | 16.4 % | - | - | - | - | +0.274 | 708 [-816 to 1,716] |

#### D-19, STOCK_PE, held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.076 [-0.134 to -0.018] | - |
| B0 baseline (live rules) | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.020 | -72 [-357 to 217] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.149 [-0.206 to +0.314] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.447 | 1,387 [-607 to 2,418] |
| A1 re-price at activation | underlying (MODELLED set) | 6037 | 36.6 % [35-38] | 17.3 % | 61.1 % | no / no | 38.6 % | no / no | -0.081 [-0.163 to +0.007] | - |
| A1 re-price at activation | MODELLED premium | 6174 | 36.0 % [35-37] | 16.9 % | - | - | - | - | -0.020 | -71 [-376 to 236] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 240 | 60.4 % [54-66] | 5.4 % | 61.1 % | no / no | 43.8 % | yes / yes | +0.344 [-0.158 to +0.596] | - |
| A1 re-price at activation | REAL_OPTION premium | 241 | 63.5 % [57-69] | 6.6 % | - | - | - | - | +0.457 | 1,499 [-559 to 2,589] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.075 [-0.134 to -0.016] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.014 | -51 [-367 to 259] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.155 [-0.206 to +0.321] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.549 | 1,691 [-492 to 2,782] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 6037 | 9.3 % [9-10] | 14.1 % | 44.4 % | no / no | 9.9 % | no / no | -0.073 [-0.151 to +0.008] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 6175 | 17.2 % [16-18] | 19.4 % | - | - | - | - | -0.016 | -61 [-374 to 253] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 240 | 25.4 % [20-31] | 4.2 % | 47.2 % | no / no | 16.4 % | yes / yes | +0.279 [-0.137 to +0.490] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 241 | 40.7 % [35-47] | 7.1 % | - | - | - | - | +0.513 | 1,563 [-393 to 2,639] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 5693 | 56.4 % [55-58] | 11.8 % | 74.7 % | no / no | 58.9 % | no / no | -0.076 [-0.135 to -0.020] | - |
| E1 no activation after 14:45 | MODELLED premium | 5693 | 39.9 % [39-41] | 18.9 % | - | - | - | - | -0.016 | -63 [-372 to 241] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 236 | 75.4 % [70-80] | 3.4 % | 77.9 % | no / no | 66.7 % | yes / yes | +0.150 [-0.206 to +0.314] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 236 | 66.1 % [60-72] | 6.8 % | - | - | - | - | +0.456 | 1,413 [-636 to 2,424] |

#### D-19, NIFTY, development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.071 [-0.163 to +0.014] | - |
| B0 baseline (live rules) | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.062 | 247 [-214 to 731] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 209 | 42.6 % [36-49] | 24.9 % | 61.1 % | no / no | 43.7 % | no / no | -0.090 [-0.194 to +0.021] | - |
| A1 re-price at activation | MODELLED premium | 208 | 42.8 % [36-50] | 26.0 % | - | - | - | - | +0.050 | 211 [-255 to 707] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.080 [-0.172 to +0.006] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.059 | 203 [-276 to 690] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 209 | 14.4 % [10-20] | 22.5 % | 43.7 % | no / no | 11.7 % | yes / no | -0.072 [-0.175 to +0.031] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 209 | 27.8 % [22-34] | 29.2 % | - | - | - | - | +0.088 | 323 [-197 to 876] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 206 | 57.8 % [51-64] | 17.5 % | 74.9 % | no / no | 61.4 % | no / no | -0.070 [-0.155 to +0.020] | - |
| E1 no activation after 14:45 | MODELLED premium | 206 | 44.7 % [38-52] | 26.7 % | - | - | - | - | +0.065 | 254 [-220 to 727] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |

#### D-19, NIFTY, held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.144 [-0.285 to +0.001] | - |
| B0 baseline (live rules) | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.041 | -327 [-1,103 to 526] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| A1 re-price at activation | underlying (MODELLED set) | 69 | 31.9 % [22-44] | 23.2 % | 61.1 % | no / no | 37.1 % | no / no | -0.133 [-0.306 to +0.054] | - |
| A1 re-price at activation | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.044 | -313 [-1,113 to 569] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 61.1 % | yes / no | 48.7 % | yes / no | +0.975 [+0.358 to +1.591] | - |
| A1 re-price at activation | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.054 | 3,278 [-235 to 6,790] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.144 [-0.285 to +0.001] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.045 | -364 [-1,135 to 508] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 69 | 8.7 % [4-18] | 13.0 % | 43.5 % | no / no | 6.1 % | yes / no | -0.066 [-0.233 to +0.121] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 69 | 10.1 % [5-20] | 26.1 % | - | - | - | - | +0.032 | -61 [-971 to 999] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 13.6 % | yes / no | +1.016 [+0.298 to +1.734] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.391 | 1,102 [-748 to 2,952] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 67 | 46.3 % [35-58] | 13.4 % | 72.2 % | no / no | 52.7 % | no / no | -0.143 [-0.289 to +0.003] | - |
| E1 no activation after 14:45 | MODELLED premium | 67 | 31.3 % [22-43] | 26.9 % | - | - | - | - | -0.043 | -332 [-1,108 to 528] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |

#### D-19, BANKNIFTY, development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.103 [-0.186 to -0.024] | - |
| B0 baseline (live rules) | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.063 | -188 [-629 to 289] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 192 | 40.6 % [34-48] | 19.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.092 [-0.194 to +0.015] | - |
| A1 re-price at activation | MODELLED premium | 192 | 40.6 % [34-48] | 19.8 % | - | - | - | - | -0.042 | -117 [-578 to 380] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.101 [-0.182 to -0.021] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.031 | -43 [-535 to 446] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 192 | 8.3 % [5-13] | 16.7 % | 43.8 % | no / no | 10.0 % | no / no | -0.089 [-0.181 to +0.002] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 192 | 17.7 % [13-24] | 22.9 % | - | - | - | - | -0.054 | -191 [-664 to 311] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 191 | 61.3 % [54-68] | 12.0 % | 75.9 % | no / no | 61.7 % | no / no | -0.105 [-0.186 to -0.027] | - |
| E1 no activation after 14:45 | MODELLED premium | 191 | 41.9 % [35-49] | 21.5 % | - | - | - | - | -0.064 | -195 [-644 to 265] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |

#### D-19, BANKNIFTY, held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.162 [-0.304 to -0.015] | - |
| B0 baseline (live rules) | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.198 | -859 [-1,835 to 143] |
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 61 | 23.0 % [14-35] | 26.2 % | 61.1 % | no / no | 35.3 % | no / no | -0.249 [-0.424 to -0.074] | - |
| A1 re-price at activation | MODELLED premium | 61 | 24.6 % [16-37] | 26.2 % | - | - | - | - | -0.181 | -802 [-1,758 to 216] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.162 [-0.304 to -0.015] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.221 | -960 [-1,928 to 69] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 61 | 3.3 % [1-11] | 16.4 % | 43.5 % | no / no | 5.5 % | no / no | -0.182 [-0.355 to +0.012] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 61 | 6.6 % [3-16] | 27.9 % | - | - | - | - | -0.152 | -652 [-1,754 to 592] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 60 | 46.7 % [35-59] | 13.3 % | 75.2 % | no / no | 55.3 % | no / no | -0.159 [-0.307 to -0.011] | - |
| E1 no activation after 14:45 | MODELLED premium | 60 | 25.0 % [16-37] | 28.3 % | - | - | - | - | -0.193 | -836 [-1,781 to 169] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |

#### D-19 gate on the held-out: does the underlying beat the no-skill walk? (MODELLED set; REAL set in brackets)

| Variant | STOCK_CE T1 / untimed / timed | STOCK_PE T1 / untimed / timed | NIFTY T1 / untimed / timed | BANKNIFTY T1 / untimed / timed |
|---|---|---|---|---|
| B0 baseline (live rules) | 52.8 / 72.1 / 56.6 % (no, n=6200) [59 / 60 %, n=166] | 54.1 / 74.3 / 56.3 % (no, n=6037) [74 / 66 %, n=240] | 46.4 / 72.3 / 51.9 % (no, n=69) [100 / 65 %, n=2] | 45.9 / 75.2 / 54.6 % (no, n=61) |
| D1 stop to cost at T1, no trailing | 52.8 / 72.1 / 56.6 % (no, n=6200) [59 / 60 %, n=166] | 54.1 / 74.3 / 56.3 % (no, n=6037) [74 / 66 %, n=240] | 46.4 / 72.3 / 51.9 % (no, n=69) [100 / 65 %, n=2] | 45.9 / 75.2 / 54.6 % (no, n=61) |
| D2 hold for T3, static stop | 52.8 / 72.1 / 56.6 % (no, n=6200) [59 / 60 %, n=166] | 54.1 / 74.3 / 56.3 % (no, n=6037) [74 / 66 %, n=240] | 46.4 / 72.3 / 51.9 % (no, n=69) [100 / 65 %, n=2] | 45.9 / 75.2 / 54.6 % (no, n=61) |
| D3 exit all at T1, static stop | 52.8 / 72.1 / 56.6 % (no, n=6200) [59 / 60 %, n=166] | 54.1 / 74.3 / 56.3 % (no, n=6037) [74 / 66 %, n=240] | 46.4 / 72.3 / 51.9 % (no, n=69) [100 / 65 %, n=2] | 45.9 / 75.2 / 54.6 % (no, n=61) |
| D4 book half at T1, rest live | 52.8 / 72.1 / 56.6 % (no, n=6200) [59 / 60 %, n=166] | 54.1 / 74.3 / 56.3 % (no, n=6037) [74 / 66 %, n=240] | 46.4 / 72.3 / 51.9 % (no, n=69) [100 / 65 %, n=2] | 45.9 / 75.2 / 54.6 % (no, n=61) |
| A1 re-price at activation | 39.4 / 61.1 / 42.4 % (no, n=6201) [44 / 48 %, n=166] | 36.6 / 61.1 / 38.6 % (no, n=6037) [60 / 44 %, n=240] | 31.9 / 61.1 / 37.1 % (no, n=69) [100 / 49 %, n=2] | 23.0 / 61.1 / 35.3 % (no, n=61) |
| A2 re-price at activation + theta | 39.4 / 61.1 / 42.4 % (no, n=6201) [44 / 48 %, n=166] | 36.6 / 61.1 / 38.6 % (no, n=6037) [60 / 44 %, n=240] | 31.9 / 61.1 / 37.1 % (no, n=69) [100 / 49 %, n=2] | 23.0 / 61.1 / 35.3 % (no, n=61) |
| B1 A1 + sqrt(time left) | 49.5 / 67.4 / 53.7 % (no, n=6201) [55 / 57 %, n=166] | 49.6 / 68.5 / 52.1 % (no, n=6037) [73 / 55 %, n=240] | 43.5 / 66.1 / 46.8 % (no, n=69) [100 / 53 %, n=2] | 32.8 / 67.6 / 48.0 % (no, n=61) |
| B2 A2 + sqrt(time left) | 49.5 / 67.4 / 53.7 % (no, n=6201) [55 / 57 %, n=166] | 49.6 / 68.5 / 52.1 % (no, n=6037) [73 / 55 %, n=240] | 43.5 / 66.1 / 46.8 % (no, n=69) [100 / 53 %, n=2] | 32.8 / 67.6 / 48.0 % (no, n=61) |
| C1 skip if T1 < 1.3R | 50.0 / 34.8 / 33.1 % (point only, n=6) | 57.1 / 33.4 / 32.8 % (point only, n=7) | n = 0 | n = 0 |
| C2 raise T1 to 1.3R | 14.0 / 44.6 / 13.4 % (point only, n=6200) [20 / 19 %, n=166] | 9.3 / 44.4 / 9.9 % (no, n=6037) [25 / 16 %, n=240] | 8.7 / 43.5 / 6.1 % (point only, n=69) [50 / 14 %, n=2] | 3.3 / 43.5 / 5.5 % (no, n=61) |
| E1 no activation after 14:45 | 54.4 / 72.3 / 58.4 % (no, n=5935) [59 / 60 %, n=163] | 56.4 / 74.7 / 58.9 % (no, n=5693) [75 / 67 %, n=236] | 46.3 / 72.2 / 52.7 % (no, n=67) [100 / 65 %, n=2] | 46.7 / 75.2 / 55.3 % (no, n=60) |
| E2 no activation after 12:30 | 57.9 / 72.4 / 62.4 % (no, n=4621) [62 / 63 %, n=128] | 59.3 / 74.4 / 63.2 % (no, n=4067) [82 / 70 %, n=179] | 47.4 / 72.4 / 55.0 % (no, n=57) [100 / 65 %, n=2] | 47.7 / 73.8 / 57.5 % (no, n=44) |
| X1 A2 + C2 | 15.6 / 43.5 / 15.7 % (no, n=6201) [20 / 20 %, n=166] | 12.1 / 43.5 / 12.5 % (no, n=6037) [33 / 16 %, n=240] | 8.7 / 43.5 / 9.9 % (no, n=69) [50 / 20 %, n=2] | 6.6 / 43.5 / 9.6 % (no, n=61) |
| X2 A2 + C2 + D4 | 15.6 / 43.5 / 15.7 % (no, n=6201) [20 / 20 %, n=166] | 12.1 / 43.5 / 12.5 % (no, n=6037) [33 / 16 %, n=240] | 8.7 / 43.5 / 9.9 % (no, n=69) [50 / 20 %, n=2] | 6.6 / 43.5 / 9.6 % (no, n=61) |
| X3 A2 + C2 + D3 | 15.6 / 43.5 / 15.7 % (no, n=6201) [20 / 20 %, n=166] | 12.1 / 43.5 / 12.5 % (no, n=6037) [33 / 16 %, n=240] | 8.7 / 43.5 / 9.9 % (no, n=69) [50 / 20 %, n=2] | 6.6 / 43.5 / 9.6 % (no, n=61) |
| X4 A2 + C2 + D4 + E1 | 16.2 / 43.5 / 16.3 % (no, n=5936) [20 / 20 %, n=163] | 12.8 / 43.5 / 13.3 % (no, n=5693) [34 / 16 %, n=236] | 9.0 / 43.5 / 10.2 % (no, n=67) [50 / 20 %, n=2] | 6.7 / 43.5 / 9.8 % (no, n=60) |
| X5 A2 + D4 | 39.4 / 61.1 / 42.4 % (no, n=6201) [44 / 48 %, n=166] | 36.6 / 61.1 / 38.6 % (no, n=6037) [60 / 44 %, n=240] | 31.9 / 61.1 / 37.1 % (no, n=69) [100 / 49 %, n=2] | 23.0 / 61.1 / 35.3 % (no, n=61) |
| X6 A2 + C2 + D3 + E1 | 16.2 / 43.5 / 16.3 % (no, n=5936) [20 / 20 %, n=163] | 12.8 / 43.5 / 13.3 % (no, n=5693) [34 / 16 %, n=236] | 9.0 / 43.5 / 10.2 % (no, n=67) [50 / 20 %, n=2] | 6.7 / 43.5 / 9.8 % (no, n=60) |

How to read section 5:
- **The gate fails everywhere it can be measured.** On the MODELLED held-out (n = 61 to 6,200 per cell), no family
  beats even the *timed* random walk with today's levels. Against the untimed 61 % (or the 72-76 % that IDEA-time
  levels imply) the gap is larger.
- **Re-anchored levels show it most clearly.** With levels re-anchored at activation (A1), where the untimed baseline is
  exactly the expert panel's 61 %, the underlying reaches T1 in only 23-39 % of held-out ideas, against a timed
  baseline of 35-42 %.
- **The underlying loses after the cost proxy in every MODELLED cell** (net R from -0.07 to -0.25).
- **"C2 point only"** is not skill. A T1 at 1.3 R is rarely reached by 15:15, so its timed baseline is very low.
- **Only one REAL_OPTION cell passes:** stock PE on the five held-out sessions, 74 % vs a 66 % timed baseline. It is
  the regime of a single week and is not confirmed by the 121-session MODELLED held-out (54.1 % vs 56.3 %).
- **Vehicle drag.**
  - MODELLED, underlying → premium: the T1 rate falls about 15 points (55 % → 41 % for stock CE, development). Premium
    net R is less negative than underlying net R, because R is smaller in premium terms; the ₹ result is what counts.
  - REAL_OPTION premium is close to MODELLED premium where both exist (stock CE development: T1 36.9 % vs 41.2 %).

## 6. Recommendation (decision support only; the user decides trade management)

1. **D-19 gate: hold all option-side retuning.** The staged signal does not beat a no-skill walk on the underlying in
   any family, on two years of data or on the held-out. D-19 says a family that fails this gate stays held: no DTE,
   strike or exit tuning can rescue it. The next work belongs on the **signal side**: the entry trigger after a PDH/PDL
   break and pullback (T-551 A proposals 1, 3 and 4, T-560 ORB research). Exit polish comes after that.
2. **If the user still wants a management change for the shadow cards** (evidence is weak; every interval includes
   zero), these three were better than today in all four layer × period cells. Ranked by consistency:
   - **E1, no new activation after 14:45.** This already is the repo's own `risk.yaml` entry rule, applied to staged
     ideas. Gain +₹9 to +₹79 per lot. It also removes the ideas with the worst T1 rate.
   - **D1, keep stop-to-cost at T1 but drop trailing between targets.** Gain +₹4 to +₹154 per lot. Trailing at
     0.75 R locks the stop near cost early and cuts winners.
   - **C2, T1 at no less than 1.3 R (Varsity).** Gain +₹12 to +₹146 per lot. The hit rate falls to 18-33 %, so a card
     will "hit T1" much less often. That is a product trade-off the user must accept knowingly.
3. **Do not adopt** these, because they lost money in most periods:
   - book-at-T1 (D3, D4, X2, X3, X5, X6);
   - √time targets (B1, B2);
   - the C1 filter, which removes every idea: T1 is structurally 0.7 R, because the 0.28 ATR target sits against a
     0.44 ATR stop plus the 12 % floor;
   - re-pricing at activation as a money rule (A1, A2: -₹52 in REAL development, +₹3 to +₹63 elsewhere).
4. **A1 is still worth having as information.** Re-pricing at activation makes the card honest: it shows the level
   the premium now needs (F6). Card-only proposal 8, already ticketed, covers this.
5. **Re-run the study** when REAL_OPTION reaches 20 or more held-out sessions, and whenever the signal changes. The
   tool and the candidate extraction are reusable:
   `extract` takes about 3 minutes for REAL_OPTION and 17 minutes for MODELLED; `evaluate` takes about 12 minutes.

## 7. Risks and limits

- **Short REAL_OPTION period.** 35 sessions, 5 held-out sessions of one regime. Strikes exist only near today's
  price (survivorship of strikes). NIFTY n = 2 and BANKNIFTY n = 0 here: index premium evidence is MODELLED only.
- **MODELLED premium limits.** Constant IV (realised × 1.15, uncalibrated), Black-Scholes, today's lot sizes and
  catalogue strike grid. It cannot show IV moves. That is why A is judged on REAL_OPTION first; there it does not help.
- **Costs.** Slippage is the uncalibrated 0.5 % per side fallback. Index futures cost has no slippage line, so it is
  a lower bound. Partial exits are costed as 2 lots.
- **Timed baseline.** The variance comes from each trade's own 1-minute closes (direction-free). Microstructure noise
  can raise it slightly, which makes the baseline a little *higher*. The verdict holds against the untimed baseline
  too.
- **Exit horizon.** Every trade is closed at 15:15 the same day. The repo's labelling horizon (2 sessions) and
  overnight carry were not studied. Re-entry after a stop uses the baseline's idea set for every variant.
- **Snapshot rules.** The rules are those of `d29e879`. The later commit `dd8e230` ("round staged stops away from
  entry") slightly widens stops and is not in this study.
- **Multiple testing.** 19 variants, 2 layers and 2 periods, with no adjustment. Differences of tens of rupees per lot
  are within noise.

## 8. Found along the way (new tickets for the lead, not fixed here)

- **Regression on develop, commit `3db5095` ("preserve unknown watchlist price as null").** `simulate_staged` now
  emits `WATCHLIST` with `price=None`, and `Idea.emit` calls `round(price, 2)`, which raises `TypeError` whenever
  the option has no bar before the watch minute. Its own new test
  `orchestrator/tests/test_staged_alerts.py::test_watchlist_event_keeps_unknown_option_price_null` fails on develop.
  The REAL_OPTION backtest/replay path crashes on it. The live staged pass may also be affected when a contract has
  no premium bar yet. Severity: high, to check before the next session.
- **Performance, not a bug.** `market_schedule.option_expiry_at` re-reads `session_schedule.yaml` on every call. The
  study caches it locally. The nightly backtest pays the same cost.
- **Card wording.** Display "underlying reached T1, premium did not" and "T1 then closed at cost" are T-558 / D-19
  card items, not exit rules.

## 9. Reproduce

These commands run from `mia/` (WSL venv). Set `MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data`. The runs
used a snapshot of `d29e879`.

```bash
python -m replay_lab.tools.target_exit_study extract --layer real --workers 3 --out cand_real.jsonl.gz
python -m replay_lab.tools.target_exit_study extract --layer modelled --workers 3 --out cand_model.jsonl.gz
python -m replay_lab.tools.target_exit_study evaluate cand_real.jsonl.gz cand_model.jsonl.gz --json res.json --markdown tables.md
python -m pytest -q -p no:cacheprovider orchestrator/tests/test_target_exit_study.py
```

The candidate files (231 MB MODELLED) and the JSON results are not committed (replay cache, rebuildable).
