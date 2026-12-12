# Independent review, 12 December 2026

Scope: archived Oct-Dec study, research only. No change to live or paper eligibility. Inputs: the 12 Dec 04:30 orchestrator snapshot and the saved study exports. This checks several headline figures and runs an initial comparison of the owner's former INR 500 risk cutoff.

| Headline | Verdict |
|---|---|
| Option outcomes after estimated costs | Reproduced the booked gross returns and export arithmetic. All 4,717 exported idea IDs match closed LIVE ideas in the archive, and all 4,717 exit types and gross returns match. The 4,135 priced option ideas span 39 days. Gross return was +0.7344% on the average day and -0.2197% on the average trade. Net was -2.0543% on the average day and -2.8471% on the average trade, with t=-2.202 and 28.61% wins. All net values equal gross less exported costs. The charge schedule was not independently recalculated. |
| Recorded bid/ask: 2,426 ideas, -2.84% | Not independently reproduced. The saved quotes script can substitute a quote from before the decision when there is no quote at or after it. A causal fill sensitivity run should reject that fallback, enforce exit after entry and report coverage as well as returns. A valid displayed bid/ask is not proof of executable size. |
| Equity ideas versus NIFTY | Reproduced the equity export mean of +0.3967% across 582 ideas. The +0.62% matched NIFTY benchmark was not rerun. The benchmark must require a complete bar that ends after the benchmark entry, particularly for short holding periods. |
| No-signal baseline | Reproduced the saved screen counts of 4,503 lines, 1,808 eligible by sample floor, 473 with positive net means by both weighting methods, and 89 passing the saved study's one-sided normal approximation with BH at q=0.10. These counts do not independently verify the controls or prove out-of-sample profitability. Double 7s matched control excess was not rerun. |
| Option-cost correction | Inspected 82c184f8. It replaces the unsigned quadratic credit with signed repricing and floors pre-charge model loss at the premium. The corrected rule results and sensitivity to vol, expiry, spread and contract selection were not independently rerun. |
| Alerted versus refused | Reproduced the broader export: 601 alerted across 20 days averaged -0.0308% by day, versus 8,152 refused across 22 days averaging +0.0196%. The measure ends at 15:15 and describes signed underlying returns. These are different cohorts from the 242-trigger brief. They cannot identify the causal effect of lifting a filter. |

## First matched research screen

Take the same 4,135 closed, priced long-option ideas with their observed exit outcomes and the same exported costs. Compare the complete recorded cohort with the subset that would pass INR 500 of initial one-lot stop risk, before costs. Use entry premium and recorded historical lot size. Resolve initial stop from the persisted initial stop, then the first NEW_IDEA or ACTIVATED event with a stop, then the first trail's previous stop. Use the final stop only if there is no recorded trail or target event. Do not classify from the final stop alone: trailing can make a winning idea appear to have been low risk at entry.

- Recorded cohort, cutoff removed in this retrospective screen: 4,135 ideas across 39 days, -2.0543% average daily mean.
- INR 500 subset: 1 idea and 1 day, -25.7920% net. Above cutoff: 4,134 ideas, -2.0457% average daily mean.
- One qualifying outcome cannot estimate the value of the cutoff. It shows how little of this recorded sample the cutoff admits. This screen cannot recover opportunities that were never recorded or simulate simultaneous execution.

## Reproduction and next checks

Source SQL: select idea_id, kind, symbol, family, opened_session and payload_json from ideas where mode='LIVE' and status='CLOSED'. For exits select idea_id, type and detail_json from idea_events in LIVE mode with empty void_reason, ordered by at. Keep the last STOP_HIT, TRAILING_STOP_HIT, TIME_EXIT, TARGET_HIT, TARGET_3_HIT or EXPIRY_EXIT carrying detail_json.return_pct. For initial stops read nonvoid events ordered by at,event_id. Join ideas.json on idea_id. Recalculate daily means by grouping on day, then take the mean of those day means and divide by their sample standard error for t. For the saved screen use lines.json, require n>=30 and days>=10 and apply BH to sorted p=0.5*erfc(t/sqrt(2)). Source-level reruns remain open for quoted fills, benchmark and controls.

Next experiment: replay identical point-in-time candidates with the original logic and with personal eligibility filters disabled individually and jointly. Keep the same strategy invalidations, contract availability, dates, fills and costs. Freeze candidate definitions before prospective scoring. Track one-lot economics and missing data first, then test capital and portfolio limits separately for candidates with credible net results. The remaining competitor-inspired, independent and combined rule arms need frozen specifications and separate validation. No strategy is cleared for prospective execution by this review.

## Follow-up: executable quote timing sensitivity

Ran codex-causal-quotes.py against the archived orchestrator database, compressed session quotes and ideas export. The original selector reproduces 2,426 scored of 4,135 and -2.8405% mean per trade. Requiring quotes at or after each decision, within 120 seconds, and in entry-before-exit order leaves 2,034 scored. Mean per trade is -2.6480% and mean by day is -3.2767% (35 days, SE 1.0404 percentage points). The old and new selectors produce identical returns on all 2,034 shared rows. The reported difference is entirely from 392 excluded rows, not different fills for the matched sample. This is a recorded quote proxy; size and actual execution are unverified.

## Matched personal-limit replay

Run result: codex-matched-replay.json. Both arms reuse the exact same causal quote fills, quantities and dated charge calculations, preserving the recorded strategies and exit decisions. Baseline tested: fixed INR 100,000 capital, 0.5% initial per-trade risk, 2% open stop risk, 2% daily booked loss. No daily count was supplied. Decision logic was not rerun and the baseline is the stated personal-limit scenario, not a reconstruction of every historical guard.

Of 4,135 eligible recorded ideas, 2,034 had causal quotes. With personal limits removed all 2,034 are scored across 35 days: -2.6480% per idea, -3.2767% mean of daily means, INR -1,353,255.30 in summed one-lot net outcomes. The sum is not a portfolio drawdown or an executable account return. With personal limits applied, zero qualify. All 2,034 fail the initial per-trade risk ceiling after estimated stop execution costs. Zero net is inactivity. Downstream limits are masked in this scenario and no effect is inferred for any of them. The earlier single qualifying idea used recorded entry and stop before costs on the wider sample. The replay requires archived post-decision quotes and includes estimated stop costs. Returns are conditional on priced ideas; rejected upstream candidates and executable size remain unverified.
