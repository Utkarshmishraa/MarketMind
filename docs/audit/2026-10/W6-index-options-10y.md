# W6: index options (NIFTY, BANKNIFTY), 10-year MODELLED test (T-373 part)

Agent: W6 (Claude, research subagent). Date: 6-7 Oct 2026. Code: committed c2a4309 (a `git archive` snapshot in the
scratchpad, because the working tree has uncommitted edits to `mia/orchestrator/ideas/*`). Data: read-only
`/opt/marketmind/mia/replay_lab/data` (root through a temporary `scripts/.tmp_w6.sh`, now deleted). No Kite calls, no
commits. Tools: `docs/audit/2026-10/tools/W6-index/` (run.py, analyse.py, dte_split.py, dte4_net.py, probe*.py,
`*.out.txt`, summary.json). The per-trade JSONL (about 3 MB per variant) stays in the scratchpad and is not committed.

## Verdict

**No.** No index-option family has a positive after-cost expectancy over 2016-10 to 2026-06 at any premium level
tested (1.0x, 1.2x, 1.5x). Unlike the 28-stock test (W3-J / X-quant, where gross was +0.005 to +0.051 R and the
costs caused the loss), **the index loss is already GROSS: -0.13 to -0.22 R before costs.** The cause is
near-expiry weeklies: 56 % of the entries have 3 days or less to expiry, and those entries lose about -0.38 R gross.
**No slippage assumption flips the sign.** At zero slippage the net is still -0.16 to -0.25 R. Break-even would need
the trader to be paid about 2-3 % of the premium on each side.

[FOUNDATIONAL note, not a new defect] The index-option conclusions rest wholly on MODELLED premiums. The cache has
only 21 sessions of real NIFTY option minute data and 0 for BANKNIFTY (section 2).

## 0 Scope and method

- Families: STAGED_BREAKOUT (CE) and STAGED_BREAKDOWN (PE) through the production `engine.modelled_trades` →
  `simulate_staged`, using 5-minute index bars.
  - INTRADAY_BREAKOUT/BREAKDOWN were also enabled but **produced 0 index trades**. Every index bar in the cache has
    volume 0 (184,885 of 184,885 NIFTY 5-minute bars), so `find_intraday_signal`'s volume-surge filter
    (`min_bar_volume_ratio: 3.0`) can never pass. This is the same root cause as A-001.
  - The NIFTY 09:30 INDEX_LEVELS pipeline is **not simulable**: it has no replay engine (backtest.yaml, D4).
- Live exit policy: `ctx.horizon = 1` (same-session exit). Every labelled bar that closes after 15:15 IST is cut, so
  an open trade exits at the close of the 15:10-15:15 bar. Ideas activated at or after 15:15 are dropped.
  - Before 3 Aug 2026, sessions trade continuously to 15:30. After 3 Aug, index bars freeze after 15:15 (E-001).
  - Because of the 15:15 cut, the exit rule is identical in both periods.
- Main window: sessions before 2026-07-01, the same window as X-quant. Sessions after that are reported separately
  (79 rows, all negative).
- Premium sensitivity:
  - `ivK` multiplies the production IV proxy multiplier (1.15) by K = 1.0, 1.2 or 1.5. Near the money the BS premium
    is about linear in σ. Median entry premium for NIFTY: 153 at 1.0x, 171 at 1.2x, 202 at 1.5x.
  - `px1.5` multiplies every modelled premium bar by 1.5 instead.
  - The audit found index premiums modelled 10-30 % too low (J model_vs_real: ATM model/real 0.80-0.93). These
    variants bracket that gap. The OTM-put 3x gap is not reproduced by a uniform scale: staged index contracts are
    near the money (`strike_rule: first_otm`).
- Units:
  - R = rupees / ((entry - stop) x qty).
  - Primary sizing is NOTIONAL: qty = ₹10,000 / entry premium. Lot sizes changed over the decade, so the current lot
    (NIFTY 65, BANKNIFTY 30) is reported only as a cross-check (`lot=` column).
  - Costs come from costs.yaml, re-implemented in my own code. They match the production `cost_rupees` exactly
    (maximum difference ₹0.00).
  - 2026 rates are applied to all years. STT was lower before, so old-year costs are slightly overstated (< 0.1 % of
    the exit premium).
  - Slippage: production fallback of 0.5 %/side, plus a sweep at 0 / 0.05 / 0.1 / 0.2 / 0.3 %.
- Statistics:
  - 95 % intervals from a session-cluster bootstrap.
  - Wilson interval on the T1 rate.
  - One-sided p for net > 0 from a cluster-robust SE.
  - Holm correction across 16 tests (4 variants x 2 indices x 2 staged families).

## 1 Reference expectations

- A long option held intraday pays theta for every minute it is held. For a weekly ATM option with 1-3 days to
  expiry, theta per day is a large fraction of the premium: it is proportional to 1/√T. So a breakout that does
  not move quickly loses even without costs. Expected sign: worse gross close to expiry.
- Index option bid/ask on NIFTY near-month ATM is usually 1-2 ticks (₹0.05-0.10) on a ₹100-200 premium, about
  0.05 %/side. So 0.5 %/side is conservative for NIFTY. It may be fair for post-Nov-2024 BANKNIFTY monthlies.
  UNVERIFIED: no archived quotes were found.
- With fixed rules and no fitting in this harness, every session is out of sample relative to the staged
  parameters. Those parameters were calibrated on 30 Sep and 1 Oct 2026 (ideas.yaml).

## 2 Data coverage (probe.out.txt, probe_real.out.txt)

| series | NIFTY 50 | NIFTY BANK |
|---|---|---|
| daily | 2016-05-10..2026-10-06, 2,581 sessions | same |
| 5-minute | 2016-10-10..2026-10-06, 2,476 sessions (57 in 2016) | same |
| 1-minute | 2024-10-07..2026-10-06, 496 sessions only | same |
| volume | 0 on every intraday bar | 0 on every intraday bar |
| REAL option minute data | 24 contracts, **21 sessions (2026-09-03..2026-10-05)**, 2 expiries | **none** |

There is no 10 years of index minute data: the decade is 5-minute bars. No archived option-chain or bid/ask history
was found under /opt/marketmind; a filename search found only code and one 4 Oct evidence JSON.

## 3 Results (main window, notional units, slippage 0.5 %/side; analyse.out.txt)

| variant | cell | n (sessions) | T1 rate | gross R [95 %] | net R [95 %] | net, 0 slippage | break-even slippage |
|---|---|---|---|---|---|---|---|
| iv1.0 | NIFTY STAGED_BREAKOUT | 780 (777) | 0.286 | -0.220 [-0.276,-0.171] | -0.290 [-0.345,-0.241] | -0.249 | none (-3.1 %) |
| iv1.0 | NIFTY STAGED_BREAKDOWN | 622 (616) | 0.410 | -0.133 [-0.198,-0.071] | -0.201 [-0.264,-0.139] | -0.161 | none (-2.0 %) |
| iv1.0 | BANKNIFTY STAGED_BREAKOUT | 760 (759) | 0.299 | -0.216 [-0.270,-0.160] | -0.277 [-0.331,-0.221] | -0.242 | none |
| iv1.0 | BANKNIFTY STAGED_BREAKDOWN | 637 (633) | 0.350 | -0.197 [-0.261,-0.133] | -0.257 [-0.322,-0.195] | -0.222 | none |
| iv1.2 | both indices, all | 2,707 | 0.326 | -0.197 [-0.231,-0.163] | -0.271 [-0.305,-0.237] | -0.228 | none |
| iv1.5 | both indices, all | 2,578 | 0.323 | -0.206 [-0.240,-0.171] | -0.293 [-0.327,-0.257] | -0.242 | none |
| px1.5 | both indices, all | 2,878 | 0.415 | -0.205 [-0.239,-0.170] | -0.299 [-0.334,-0.264] | -0.244 | none |

Holm (m = 16): every one-sided p for net > 0 is 1.0, so all adjusted p are 1.0. Higher premiums make the result
worse, not better. With a higher IV, the same underlying move buys less R and more theta.

**Per year (iv1.0, net R):**
- NIFTY BREAKDOWN is positive in 2016-2018 only (+0.06, +0.02, +0.08). Those were monthly-only years: NIFTY weeklies
  started in Feb 2019.
- From 2019, NIFTY BREAKDOWN is negative every year (-0.14 to -0.38).
- BANKNIFTY (weeklies since 2016) is negative in 10 of 11 years. The one exception is 2026 H1 BREAKDOWN at +0.10.
- Full per-year detail is in summary.json.

**Per period (both families, iv1.0, net):**
- NIFTY: 2016-20 -0.149; 2021-23 -0.310; 2024-26H1 -0.335.
- BANKNIFTY: 2016-20 -0.306; 2021-23 -0.323; 2024-26H1 -0.138 (fewer weeklies after Nov 2024).

**Per regime (iv1.0, net):**
- Every NIFTY trend cell is negative. Best is TREND_UP at -0.185; RANGE is -0.277 and TREND_DOWN -0.294.
- The VIX split shows no difference (HIGH_VOL -0.250, NORMAL_VOL -0.250).

**Mechanism (dte_split.out.txt, gross R, iv1.0):**

| days to expiry | NIFTY | BANKNIFTY |
|---|---|---|
| 3 or less | -0.380 (n 744) | -0.387 (n 829) |
| 4-7 | +0.027 | +0.077 |
| 8 or more | +0.066 | +0.023 |

`index_min_days_to_expiry: 2` sends most index ideas into weeklies that expire within 2-3 days.

**Exploratory, post-hoc subset (dte4_net.out.txt; NOT a pre-registered test, not Holm-corrected):** entries with 4 or
more days to expiry.
- Gross is +0.049 R [+0.003, +0.097].
- Net is -0.030 at 0.5 %/side slippage and +0.007 [-0.039, +0.055] at 0.1 %/side (p = 0.38).
- Break-even slippage: 0.18 %/side at 1.0x premium, 0.15 % at 1.2x, about 0 at 1.5x, and negative at px1.5.
- This is the only place where a slippage assumption flips the sign, and even there the result is
  indistinguishable from zero.

## 3a Findings

W6-001 | W6 | backtest / index options | HIGH | Staged index-option ideas lose gross over 10 years (-0.13 to -0.22 R/trade) under the live exit; the loss is not costs | engine.modelled_trades + staged.choose_staged_contract (ideas.yaml `index_min_days_to_expiry: 2`) | a long-premium intraday rule needs a move larger than theta; theta near expiry is large | tools/W6-index/analyse.out.txt, dte_split.out.txt | `run.py iv1.0`, then analyse.py | ideas on weeklies with 3 days or less to expiry lose about 0.38 R gross | staged index alerts, the gate's historical_expectancy | users shown index option alerts that are negative-expectancy before costs | med (the evidence is MODELLED: constant IV, no smile, no expiry-day IV dynamics) | DECISION ITEM: do not certify staged index option alerts; if index options stay, test a minimum of 4 days to expiry (or the next weekly) on REAL premiums before any change | keep alerts informational only | fewer index alerts | real-premium replay of at least 60 sessions with 4 or more days to expiry | OPEN

W6-002 | W6 | intraday family / data | MEDIUM | INTRADAY_* option families can never fire on indices from cached data (index volume is always 0, so the volume-surge filter always fails) | options.find_intraday_signal (`min_bar_volume_ratio: 3.0`), cache index bars | an index has no traded volume; futures volume is the proxy | probe.out.txt: 184,885 of 184,885 zero-volume bars; 0 intraday rows in every variant | run.py | the family is silently absent for indices in replay; live behaviour depends on the live feed (also volume 0 per A-001) | backtest coverage claims | index intraday "no signal" is structural, not market-driven | high | link to A-001: use the near-month futures volume (rollover from the previous day's volume) or drop the family for indices | -- | -- | unit test: an index session produces a signal on futures volume | OPEN

W6-003 | W6 | data coverage | OBSERVATION | Real index option minute data: 21 NIFTY sessions (24 contracts, 2 expiries), 0 BANKNIFTY; no archived chain or bid/ask history | replay cache | -- | probe_real.out.txt | probe_real.py | every index-option expectancy claim is MODELLED | gate, certification | -- | high | record expired-contract minute data daily (Kite drops it at expiry) plus chain snapshots for spreads; at least 60-120 sessions across both indices before re-testing | buy vendor historical index option data | cost | -- | OPEN

## 4 What would make this test more reliable (and could prove it wrong)

1. **Real premiums.** Replay the same rules on recorded NIFTY and BANKNIFTY option minute bars, including the intraday
   IV and the expiry-day IV dynamics. Today there are 21 NIFTY sessions, too few. Record contracts before they
   expire (Kite drops them at expiry), or buy vendor history.
2. **Measured spreads.** Archive the bid/ask of chosen contracts to replace the 0.5 % fallback. It matters only for
   the dte ≥ 4 subset.
3. **Calendar.** The model uses Thursday expiries until 1 Sep 2025, but BANKNIFTY expired on Wednesday from Sep 2023,
   and holiday shifts are ignored. This misdates days-to-expiry by 1 day for some BANKNIFTY trades and could move
   rows between the dte buckets.
4. **Exit model.** The labeller is T1-or-stop with a 15:15 close. Live staged exits use trailing (`mode: apply`) and
   T2/T3, and were not modelled; the same caveat applies to W3-J and X-quant.
5. The intraday family needs a futures volume series (W6-002) before it can be tested on indices at all.

## 5 Component trust table

| component | purpose | implementation | reference principle | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Staged index option alerts | index CE/PE ideas | orchestrator/ideas/staged.py; ideas.yaml staged | after-cost expectancy > 0 out of sample | 10-year modelled replay, 2 indices, 4 premium variants | own analysis, Holm | MODELLED 2016-10..2026-06 | gross loss from near-expiry theta | HIGH | T5 (modelled replay: negative) | do not certify; retest with real premiums and dte ≥ 4 |
| Intraday option family on indices | intraday index ideas | options.find_intraday_signal | needs a volume proxy | 0 signals over 10 years | -- | -- | structurally silent | MEDIUM | T2 | futures volume or disable |
| Index option premium model | backtest premiums | replay_lab/backtest/engine.py premium_bars | BS with market IV | J model_vs_real; this sensitivity | -- | -- | constant IV; 10-30 % low | MEDIUM | T3 | record real index option data |
| INDEX_LEVELS (NIFTY 09:30 plan) | index plan | staged.index_levels | -- | no replay engine | -- | none | unvalidated | -- | T1 | keep UNPROVEN |
