# T-538: no index F&O idea today + NIFTY "OI-change premium flow" INSUFFICIENT DATA (diagnosis)

Claude quant review agent, 9 Oct 2026, 12:18-12:40 IST, market LIVE. Read-only on the live services: GET requests only,
and the recorder database was opened read-only (`sqlite mode=ro`, as user `mia`). No settings changed, no restarts, no
secrets read.

## Summary

**Correction (9 Oct 2026):** The first draft used an incomplete spot snapshot. The verified signal-engine bars show a 9 Oct
high of **22,580.75 at 14:18**, a previous-day low of **22,179.90**, and an INDEX_PLAN bearish level at the
**opening-range low, 22,294.75**. The corrected setup evidence below replaces the earlier 22,531 / 22,187 / 22,295 figures.

| Question | Cause | Bug? |
|---|---|---|
| (a) No NIFTY / BANKNIFTY / FINNIFTY / SENSEX idea | NIFTY traded **inside the previous day's range** (22,294.75-22,580.75 against PDH 22,599.05 / PDL 22,179.90). The only engine that makes index ideas (staged PDH/PDL breakout) had no setup. The other indices are **not scanned by any idea family** (by design). | No. The design gap is a user decision (D-A below). |
| (b) Flow panel INSUFFICIENT DATA | The data-driven materiality is **price ≥ 60.04 % AND OI ≥ 78.4 %**. It filtered **all 22** ATM±5 contracts. The data is fine: no rows missing oi/ltp, the expiry matches, and first ≠ last. The panel's reason "no fresh build-up" was false: put OI rose +7.25 Cr in the window. | Reason text: **yes, fixed**. Threshold method: **user decision** (D-B below), because no primary source sets a threshold. |

## (a) Why no index idea fired

### Pipeline facts (code at HEAD, live config `/opt/mia/config/*`)
- **Staged engine** (`orchestrator/ideas/service.py` `staged_pass`):
  - The target list is `("NIFTY 50", 256265, "NIFTY")` plus NIFTY-500 *stock* members. NIFTY 50 always heads the
    armed lane (`_fast_lanes`), so it is checked every minute.
  - **BANKNIFTY, FINNIFTY, MIDCPNIFTY and SENSEX are never targets.** They are not stock members, and SENSEX is BFO.
- **Slow intraday-option family** (`slow_pass`): it iterates over NFO underlyings but requires `tokens[symbol]` (NSE cash
  segment) and `daily_bars(symbol)`. "NIFTY" has neither: its daily bars are stored as `NIFTY_50`. So index options never
  enter this family. `options.min_days_to_expiry: 7` would also rule out the weekly anyway.
- **Equity families** cover stocks only.
- **Signal engine** (:8005) covers NIFTY 50 / NIFTY BANK, but `mode: observe` (live config line 46). It creates
  **no inbox item by design** (safe default).
- **Ban gate (D-35):** index underlyings are exempt (`ban_gate.DEFAULT_INDEX_UNDERLYINGS`, `new_entry_block`). The
  "NIFTY 50" target is added unconditionally and is never in `ban_blocked`. Today's ban list is loaded
  (`/api/orchestrator/ideas/status` → `ban_list.loaded: true`). **Not a cause.**
- **Backtest gate:** `mode: shadow` (407 log lines today, all `"mode": "shadow"`). It only acts on ideas that exist.
  None was derived for NIFTY. **Not a cause.**
- **Expiry:** the index contract minimum is `index_min_days_to_expiry: 2`. The weekly 13 Oct has 2 trading days left,
  and the 09:30 plan picked `NIFTY26O1322500CE` / `22300PE`. **Not a cause.**

### Per-setup evidence for NIFTY today

| Setup (ideas.yaml `staged`) | Condition | Today | Result |
|---|---|---|---|
| INDEX_PLAN (09:30 levels) | ≥15 one-minute bars before 09:30 | Posted: `INDEX_PLAN:NIFTY:2026-10-09`, "bullish above 22,599; bearish below 22,294.75" (opening-range low), PENDING_APPROVAL in the live inbox | **Fired.** It is category INDEX_PLAN, not OPTION_IDEA, so it does not count as an "idea" in the client's view. |
| STAGED_BREAKOUT (CE) | 1-minute close **above PDH 22,599.05**, held `watch_hold_minutes: 15`, between 09:45 and 14:30 | Session high **22,580.75 at 14:18** | **No setup.** 18.30 points short. |
| STAGED_BREAKDOWN (PE) | 1-minute close **below PDL 22,179.90** (8 Oct low) | Session low **22,294.75 at 09:25** | **No setup.** 114.85 points above. |
| Immediate "at" entry | — | Indices have no immediate path (no volume; `first_stage`) | n/a |
| Gap rule | `gap_level: prev_day`; open beyond PDH/PDL | Open 22,314.95, inside 22,179.90-22,599.05 | n/a |

The spot path (recorder, 1-minute) went 09:15 22,320 → 09:51 22,459 → 11:21 22,527 → 12:17 22,476: a rally from
a lower open that stayed inside the previous day's range.

**Control: the engine does fire on range-break days.** NIFTY index ideas by session (`/api/orchestrator/ideas?session=`):

| Session | Index ideas |
|---|---|
| 5 Oct | 0 |
| 6 Oct | 1, STAGED_BREAKOUT `NIFTY26O1322600CE` |
| 7 Oct | 0 |
| 8 Oct | 1, STAGED_BREAKDOWN `NIFTY26O1322500PE` |
| 9 Oct | 0 |

So zero index ideas on an inside day is the rule working as configured, not a failure.

### Errors and noise checked (not causal)
- One NIFTY 1-minute history timeout at 11:52 IST (`idea_history_failed symbol=NIFTY 50 ... ConnectTimeout`). The next
  pass refetches, and spot never came near either level.
- `idea_quote_chain_failed symbol=NIFTY error=ReadTimeout`, 36 times between 11:00 and 12:10 IST
  (`orchestrator/ideas/liquidity.py`, read-time quote fetches). These are not part of the idea derivation. Recorded as
  an observation only, because the file is out of scope.
- `decision_cycle_failed error=OperationalError` (14 times) and `worker_failed name=operations_probe` (database
  errors) belong to the decision scheduler, not to the ideas engine. They are worth a separate ticket.

### D-A (user decision): index coverage
Today only NIFTY can produce an index idea, and only through the PDH/PDL staged rule. Options:
1. **Keep as is** (recommended for now). It is honest: inside days give no index idea. Show the INDEX_PLAN card in the
   F&O view so the client sees the index was evaluated.
2. Add BANKNIFTY (and FINNIFTY / SENSEX) as staged targets with the same rule. This needs the index tokens, daily bars
   under the index name, and lot/expiry rules verified from NSE/BSE circulars (D-004), plus a replay before going live.
3. Show a per-index "no setup: inside previous-day range (PDH x / PDL y)" status line, so "0 ideas" is explained in the UI.

## (b) NIFTY OI-change premium flow

**Endpoint:** the Market insight v2 card "OI-change premium flow" (`Questions.jsx` → `SmartMoneyBlock`) reads
`GET :8004/api/signals/smart-money/NIFTY` (`signals_api.smart_money_payload`). That endpoint returns INSUFFICIENT DATA
when `flows.classified == 0`. Net flow is then `null`, which the card shows as "—".

**Live payload at 12:18:56:** `status INSUFFICIENT_DATA`, `snapshot_first 09:15:00`, `snapshot_last 12:18:56`,
`snapshots_used 183`, `used_live_chain true`, `source KITE_LIVE`. The confluence component reads
"bullish Rs 0.00 Cr vs bearish Rs 0.00 Cr; closing positions Rs 0.00 Cr; **0 contracts**".
Writer pressure in the same model: **put OI change +7.25 Cr vs call OI change +9.60 L**.

**Thresholds in use** (`/api/buildup-lab/strikes/NIFTY?range=5`, same `materiality_for`):
`mode median_abs_change, sessions 4, min_price_change_pct 60.04, min_oi_change_pct 78.4`.

How they arise (prior sessions, ATM±5, first → last snapshot, median |change| per session):

| Session | Median \|dPrice\| % | Median \|dOI\| % | Note |
|---|---|---|---|
| 5 Oct | 20.78 | 66.61 | |
| 6 Oct | 99.30 | 77.85 | **expiry day** of the 6 Oct weekly |
| 7 Oct | 13.79 | 78.95 | |
| 8 Oct | 106.02 | 144.99 | 360-point down day |
| **Median across sessions** | **(20.78+99.30)/2 = 60.04** | **(77.85+78.95)/2 = 78.40** | |

Data checks: 22 of 22 contracts have ltp and oi at both ends (`skipped_contracts: 0`). Expiry 2026-10-13 is the same at
both ends (one expiry today). First (09:15) ≠ last (12:19). The 09:15 row is a genuine opening-minute quote:
22400 CE 92.90 → 111.05 at 09:16.

**Per-contract changes at 12:19 against the thresholds** (✓ = passes that axis):

| Strike | Side | LTP | dPrice % | dOI % | OI change | P ≥ 60.04 | OI ≥ 78.4 | Class |
|---|---|---|---|---|---|---|---|---|
| 22200 | CE | 318.70 | +57.66 | −41.36 | −1,350,245 | | | none |
| 22200 | PE | 38.85 | −49.05 | +95.61 | +6,130,280 | | ✓ | none |
| 22250 | CE | 278.05 | +62.84 | −61.88 | −2,021,240 | ✓ | | none |
| 22250 | PE | 48.30 | −48.67 | +181.15 | +4,046,445 | | ✓ | none |
| 22300 | CE | 240.35 | +71.62 | −43.13 | −2,842,190 | ✓ | | none |
| 22300 | PE | 59.65 | −48.40 | +222.48 | +12,094,160 | | ✓ | none |
| 22350 | CE | 203.70 | +77.28 | −36.96 | −1,177,215 | ✓ | | none |
| 22350 | PE | 73.40 | −47.16 | +661.38 | +7,800,520 | | ✓ | none |
| 22400 | CE | 170.85 | +83.91 | −40.88 | −4,366,115 | ✓ | | none |
| 22400 | PE | 90.00 | −45.62 | +496.30 | +14,680,445 | | ✓ | none |
| 22450 | CE | 140.25 | +90.69 | +60.52 | +2,309,645 | ✓ | | none |
| 22450 | PE | 109.45 | −44.69 | +766.90 | +9,041,500 | | ✓ | none |
| 22500 | CE | 113.60 | +96.54 | +26.56 | +3,325,530 | ✓ | | none |
| 22500 | PE | 132.60 | −43.11 | +449.85 | +13,212,745 | | ✓ | none |
| 22550 | CE | 89.95 | +97.91 | +58.75 | +2,790,710 | ✓ | | none |
| 22550 | PE | 159.10 | −41.38 | +340.95 | +2,594,930 | | ✓ | none |
| 22600 | CE | 69.70 | +94.97 | +35.17 | +3,725,800 | ✓ | | none |
| 22600 | PE | 188.50 | −38.79 | +67.02 | +1,817,140 | | | none |
| 22650 | CE | 53.00 | +93.43 | +5.12 | +281,840 | ✓ | | none |
| 22650 | PE | 222.10 | −36.73 | +86.05 | +617,305 | | ✓ | none |
| 22700 | CE | 39.65 | +90.62 | +2.26 | +283,075 | ✓ | | none |
| 22700 | PE | 258.45 | −34.72 | +15.56 | +446,160 | | | none |

Every put shows heavy OI addition with a falling premium: the SHORT_BUILDUP quadrant, the day's main OI story. Every
put fails the price axis, because a 0.7 % index move takes about 45 % off a 4-DTE put, not 60 %. The calls pass on price
but their OI change is small or negative. Under the published sign-only rule all 22 contracts classify.

**Is it mid-session only? No: it is mostly structural.** Contracts classified under the current 60.04 / 78.4
thresholds, compared with the sign-only rule (recorder replay):

| Session | 09:30 | 10:15 | 11:15 | 12:15 | 13:15 | 14:15 | 15:15 | close | sign-only |
|---|---|---|---|---|---|---|---|---|---|
| 9 Oct | 0 | 0 | 0 | 0 | — | — | — | (12:20) 0 | 22 of 22 |
| 8 Oct | 0 | 0 | 0 | 2 | 2 | 2 | 3 | 5 | 22 of 22 |
| 7 Oct | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 of 22 |
| 6 Oct | 0 | 0 | 3 | 4 | 8 | 8 | 8 | 9 | 22 of 22 |
| 5 Oct | 0 | 0 | 0 | 10 | 0 | 0 | 0 | 0 | 22 of 22 |

Three things combine:
1. **Full-session medians are applied to partial windows.** The panel is blank before about 11:00 on every day.
2. **Both axes are required, and each threshold is a median.** By construction only contracts above the median on both
   axes classify, and price and OI changes are anti-correlated for ITM/OTM legs, so even at the close it is 0-9 of 22.
3. **Sessions with different DTE are pooled.** The 6 Oct expiry day (premiums → 0) and a 360-point trend day sit in the
   same median as normal days, which inflates the price threshold.

Percentage OI change on a small opening base also inflates the OI axis (22450 PE +767 %).

### Fix implemented (clear bug: false reason text, Honest-data rule)
`mia/insight_data/signals.py`: the flows loop now counts `contracts` and `below_materiality`. This counts contracts
whose price and OI both moved but got no class. The `buildup_flow` reason now says why it is empty:
- Filtered by materiality: `"22 of 22 ATM+-5 contracts under build-up materiality (price >= 60.04% AND OI >= 78.4% since 09:15)"`.
  It is kept short so it survives the 200-character smart-money label.
- Only closing positions: `"no fresh build-up: all N classified contracts are closing positions (unwinding / covering)"`.
- Nothing moved: `"no contract with both a price and an OI change"`.

No threshold or classification changed. Test:
`insight_data/tests/test_t372_definitions.py::test_t538_flow_reason_names_the_materiality_filter_when_every_contract_is_under_it`.
It fails on the old code (KeyError `below_materiality`; the old reason was "no fresh build-up"). Insight_data suite:
114 passed.

### D-B (user decision): build-up materiality method
None of these options is backed by a primary source for a *threshold*. Only the sign-only quadrant table is published:
Zerodha Varsity, Open Interest chapter, https://zerodha.com/varsity/chapter/open-interest/, opened 6 Oct 2026, already
cited in `config/insight_signals.yaml`. Per D-004 the method is not changed here.

1. **Recommended: sign-only quadrant (`buildup_materiality: {mode: fixed, min_price_change_pct: 0, min_oi_change_pct: 0}`).**
   This is the published rule. Audit D-002's noise concern (a 1-minute window) is largely handled already, because the
   window is the session since 09:15 (`change_window: session`). Each row and the flow are still labelled
   "consistent with, not proof of". It is a config-only change.
2. Keep data-driven, but **time-matched**: compare against the prior sessions' median change over the same elapsed time
   since 09:15, exclude expiry-day sessions, and apply materiality to **OI only**, since price is already the direction
   axis. This is a code change, and its numbers are still uncalibrated.
3. Keep the current rule and accept that the panel is blank most of the day. The new reason text now says why.

## Files
- `mia/insight_data/signals.py`: reason fix (flows counters + `why_flow`).
- `mia/insight_data/tests/test_t372_definitions.py`: T-538 test.
- Not touched: `chain.py`, `api.py`, `liquidity.py`, `router.py`, desk files, `athena/app/client/*`, config files.
