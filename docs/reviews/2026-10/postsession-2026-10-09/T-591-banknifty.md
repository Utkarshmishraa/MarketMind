# T-591: BANKNIFTY back in the idea engine (staged previous-day high / low rule)

Claude (quant engineer), 9 Oct 2026, after the close. The user decided this at about 16:40 on 9 Oct. Evidence for the
decision: BANKNIFTY broke its previous-day high at 09:32 on 9 Oct and held above it on every bar after 09:45 (T-551 A,
F8). It was never scanned.

## 1. Contract facts from primary sources (D-004, R-068)

### Expiry schedule: monthly only, on the last Tuesday of the month

| Source (opened 9 Oct 2026) | What it says |
|---|---|
| SEBI circular **SEBI/HO/MRD/TPD-1/P/CIR/2024/132**, 1 Oct 2024, "Measures to Strengthen Equity Index Derivatives Framework…", para 5.5.2-5.5.3 and table 7. Page: https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html · PDF: https://www.sebi.gov.in/sebi_data/attachdocs/oct-2024/1727786261636.pdf | From 20 Nov 2024, "each exchange may provide derivatives contracts for only one of its benchmark index with weekly expiry". The same circular sets the contract value for new index contracts at Rs 15-20 lakh on the day of review (para 5.4). |
| NSE circular **NSE/FAOP/64506** (Circular Ref. 123/2024), 10 Oct 2024, "Discontinuation of weekly Derivatives contracts on BANKNIFTY, MIDCPNIFTY and FINNIFTY index". https://nsearchives.nseindia.com/content/circulars/FAOP64506.pdf | NSE keeps weekly index options **only on NIFTY 50**. The last BANKNIFTY weekly expiry and last trading date was **13 Nov 2024**, and no weekly BANKNIFTY contract is generated after it. |
| NSE circular **NSE/FAOP/68747** (Circular Ref. 111/2025), 25 Jun 2025, "Revision in Expiry Day of Index and Stock Derivatives Contracts - Update" (modifies NSE/FAOP/68685 of 23 Jun 2025). https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf | BANKNIFTY **monthly and quarterly** contracts move from the last Thursday to the **last Tuesday** of the expiry month, for contracts expiring on or after 1 Sep 2025. Long-dated BANKNIFTY options were realigned at the end of day on 31 Jul 2025. Annexure note: "Dates may be subject to change on account of any holiday declared". |

**Finding:** BANKNIFTY has **no weekly options**. Its options are monthly (plus quarterly) and expire on the last
Tuesday of the month, or on the previous trading day when that Tuesday is a holiday. NIFTY is the only NSE index with
weeklies. `config/backtest.yaml` already models the BANKNIFTY weekly series as ending on 19 Nov 2024, which matches.

### Live contract facts (Kite NFO instrument list, via Insight data :8004)

`GET http://127.0.0.1:8004/api/instruments/BANKNIFTY` from WSL, `fetched_at` 2026-10-09T15:58:36+05:30, `source: KITE`:

| Field | BANKNIFTY | NIFTY (same call) |
|---|---|---|
| lot_size | **30** | 65 |
| strike_step | **100** | 50 |
| expiries | **2026-10-27**, 2026-11-23, 2026-12-29, 2027-03-30, 2027-06-29, 2027-09-28 | 2026-10-13, 10-19, 10-27, 11-03, 11-09, 11-23, 12-29, 2027-03-30 |
| nearest_expiry | 2026-10-27 | 2026-10-13 |
| contracts | 945 | 1,872 |
| config_mismatch | {} | {} |

The list itself shows monthly-only: no BANKNIFTY expiry falls between the monthly dates. 23 Nov 2026 is a Monday, so
Kite already carries the holiday shift (NSE/FAOP/68747 annexure note). The engine hard-codes none of these values. The
idea engine reads lot size, strikes and expiries per contract from the Kite NFO catalogue (`IdeasService.catalogue` →
`Contract.lot_size` / `expiry` / `strike`). The lot size in `config/instruments.yaml` (30) is display and fallback only,
and it agrees with Kite today.

## 2. How the contract is chosen for BANKNIFTY (existing picker, unchanged)

`staged.choose_staged_contract` runs with the index flag, as it does for NIFTY:

- **Expiry:** the nearest catalogue expiry with at least `staged.index_min_days_to_expiry` (2) calendar days left. For
  NIFTY that is usually the weekly. For BANKNIFTY it is the **current monthly** until 2 days before its expiry, then
  the next monthly. On 9 Oct that is 27 Oct (18 days). On 26 Oct (1 day left) it rolls to 23 Nov. In the backtest the
  median days to expiry at entry was 15 for BANKNIFTY against 4-5 for NIFTY. So a BANKNIFTY premium carries less gamma
  and theta per day than a NIFTY weekly, and costs more per lot.
- **Strike:** the nearest 100-multiple strike on the in-the-money side (CE: highest ≤ spot; PE: lowest ≥ spot). The
  strike step is 100 on the Kite list, so every listed strike qualifies. Near 55,000 that is at most 0.2 % in the money,
  about ATM.
- **Lot:** the chosen contract's own Kite lot size (30).
- **Rule:** the same staged previous-day high / low settings as NIFTY (hold 15 min, 09:45-14:30 window, ATR targets
  and stop, `idea_expiry` 15:00). No threshold changed, and no gate loosened.

## 3. Replay before enabling (existing backtest tooling, same rule)

Source: the nightly backtest output `replay_lab.backtest.cli` (`stats.json` / `trades.jsonl` under
`/opt/marketmind/mia/replay_lab/data/backtest`, generated 2026-10-08 13:26 UTC, config 850eb6369016, costs
2dca8f5fa392). Values are rupees **per 1 lot, net of costs.yaml costs and slippage**, with a 2-session horizon. The
engine replays `staged.simulate_staged` for the underlying "BANKNIFTY", which `is_index_symbol` treats as an index:
index strike rule and index DTE minimum, the same code path the live pass now uses. The **MODELLED** layer uses
Black-Scholes premiums from the underlying's own bars with a realised-volatility IV proxy (labelled MODELLED, not real
fills). **REAL_OPTION has n = 0 for BANKNIFTY** because no BANKNIFTY option minutes are cached, and NIFTY has only
n = 2 there. The commands are `python -m replay_lab.backtest.cli report --symbol BANKNIFTY` (and `NIFTY`), plus a
window filter over `trades.jsonl`.

T1 = T1 reached before the stop (outcome `T1_BEFORE_STOP`). Both sides are pooled; the per-side split is in the report
output.

| Window (MODELLED, 1-minute bars) | BANKNIFTY n | T1 | Exp. net / lot | NIFTY n | T1 | Exp. net / lot |
|---|---|---|---|---|---|---|
| Since 20 Nov 2024 (BANKNIFTY monthly-only) | 252 | 55.2 % | **-Rs 758** | 276 | 39.5 % | -Rs 1,559 |
| Since 1 Sep 2025 (Tuesday expiries) | 148 | 52.0 % | **-Rs 1,105** | 174 | 37.4 % | -Rs 1,800 |
| Since 1 Jul 2026 (recent ~70 sessions) | 33 | 42.4 % | **-Rs 1,280** | 38 | 42.1 % | -Rs 1,175 |
| Since 1 Sep 2026 | 12 | 41.7 % | -Rs 1,402 | 14 | 28.6 % | -Rs 1,547 |

| Window (MODELLED, 5-minute bars) | BANKNIFTY n | T1 | Exp. net / lot | NIFTY n | T1 | Exp. net / lot |
|---|---|---|---|---|---|---|
| Since 20 Nov 2024 | 263 | 55.1 % | -Rs 758 | 280 | 37.9 % | -Rs 1,729 |
| Since 1 Sep 2025 | 160 | 49.4 % | -Rs 1,231 | 181 | 35.9 % | -Rs 1,951 |
| Since 1 Jul 2026 | 41 | 39.0 % | -Rs 1,524 | 41 | 46.3 % | -Rs 949 |

Full-history report rows (holdout 2024-04-09 → 2026-10-08):

- **BANKNIFTY, MODELLED|minute:** STAGED_BREAKOUT CE HOLD n=134, T1 53.7 %, exp -Rs 921. STAGED_BREAKDOWN PE HOLD
  n=134, T1 55.2 %, exp -Rs 670.
- **NIFTY, same layer:** CE HOLD n=133, T1 35.3 %, exp -Rs 2,042. PE HOLD n=158, T1 43.7 %, exp -Rs 1,090.

The last BANKNIFTY trades in the window were 2 Sep to 7 Oct 2026. They include a CE stop on 7 Oct and a CE T1 on 30 Sep.
9 Oct is not in the 8 Oct run.

**Label: UNPROVEN, the same label as NIFTY.** Expectancy net of costs is negative in every window for both indices. No
cell is certified: `certifications.jsonl` is empty, so the T-225 gate shows UNPROVEN / not eligible. BANKNIFTY's T1 rate
is higher than NIFTY's over the monthly-only period, but its losses at the stop are larger per lot. That fits the
structural weakness T-551 A F4 found: T1 sits at about 0.73 R, so T1 must hit above about 58 % before costs to break
even. This replay does not show an edge for either index. It shows only that BANKNIFTY behaves no worse than NIFTY under
the same rule.

## 4. The change (config first; same mode as NIFTY)

- `mia/config/ideas.yaml` sets `staged.index_targets: [NIFTY, BANKNIFTY]`, with the sources in the comment.
  `mia/config/settings_registry.yaml` mirrors it in `rules.staged_levels`.
- `mia/orchestrator/ideas/index_targets.py` (new) builds the target list from that key plus the `config/instruments.yaml`
  INDEX row (`zerodha_token` 260105, `zerodha_symbol` "NSE:NIFTY BANK"). NIFTY keeps "NIFTY 50" / "NIFTY_50".
  BANKNIFTY uses its option root as spot symbol, daily-bar key and idea symbol. A missing key means NIFTY only, as
  before. A root without an INDEX row is left out and logged (fail closed).
- `mia/orchestrator/ideas/service.py`:
  - The staged pass scans every index target in the armed lane, as NIFTY 50 is. An index other than NIFTY needs NFO
    series in today's catalogue.
  - The index flag for the contract prefetch is now "is an index target" instead of `== "NIFTY 50"`.
  - The quote screen asks Kite for "NSE:NIFTY BANK".
  - The daily scan refreshes BANKNIFTY daily bars: 450 days on the first run, then incremental.
  - The 09:30 INDEX_PLAN card stays NIFTY-only. T-591 adds ideas, not plans.
- `staged.py` is **not touched**: `simulate_staged` already names the idea after the symbol, and `is_index_symbol`
  already covers BANKNIFTY. `find_approaching` (T-559, Codex) is untouched.
- **Ban list:** BANKNIFTY is in `ban_gate.DEFAULT_INDEX_UNDERLYINGS`, so it is never blocked. It stays unblocked even
  when today's list is unknown (tested).
- **T-540 desk line** (`desk_watch.py`, `desk_watch_router.py`, tooltip in `desk-watch.js`): one line covers NIFTY and
  BANKNIFTY. It is shown only when it is true for both. A BANKNIFTY breakout or idea removes the line: on 9 Oct the
  line would have been suppressed.
- **Mode:** the same as NIFTY. Staged ideas go to the approval inbox (PENDING_APPROVAL, user approval required), the
  backtest gate stays `mode: shadow` (risk.yaml, unchanged), and trading mode stays SHADOW. No gate, threshold or
  count limit changed.
- **First live effect:** BANKNIFTY daily bars are fetched on the next daily scan. Until then `_prev_context` is None
  and BANKNIFTY is skipped (fail closed). The service picks up the config change at its next restart or deploy.

## 5. Notes and follow-ups (not built here)

- The rollback path `notifications.fno_count_limits: true` exempts only `symbol == "NIFTY"` from the staged caps
  (`policy.apply_staged_budget`). BANKNIFTY would count against the caps there, which is stricter, not looser. It is a
  candidate ticket if the user wants index parity under caps.
- A BANKNIFTY 09:30 INDEX_PLAN card and BANKNIFTY in the desk "rule contract" box (NIFTY bias) were not requested
  and were not built.
- REAL_OPTION evidence for BANKNIFTY needs option minutes fetched for live BANKNIFTY contracts (`cli fetch --only
  options`). It is a candidate for the nightly backfill.
- Pre-existing test failure, not caused by this change:
  `test_ideas_latency_t267.py::test_entry_alerts_are_recorded_within_90_s_of_the_bar_close_end_to_end` (p90 247 s).
  It fails the same way on a copy of the working tree with the T-591 service.py hunks reverted.
