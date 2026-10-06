# Committee Round 2 -- Trading Logic and Numbers Review

**Reviewer:** Claude Code (independent, read-only)
**Commit under review:** 118bcff (compared from d272289)
**Date:** 2026-10-06
**Scope:** early_exit.py, 14-early-exit-study.md, observed_signals.py, picks.py, risk_budget.py, option_guide.py, liquidity.py, risk.py (risk_today + gate counters), session.py/session_mode.py, batch live-window deferral, regime_vocab.py, vix_history.py, 16-variant-replay.md

---

## Verdict: APPROVED WITH NOTES

No order execution, no credentials, no service boundary violations, no look-ahead in replay studies. Two MAJOR findings require acknowledgement or a fix note before the affected tasks are marked DONE; no BLOCKER was found.

---

## Safety checklist

- No place_order, modify_order, cancel_order in any reviewed file. PASS.
- No hardcoded API keys, tokens or passwords. PASS.
- Live data does not flow into demo/mock paths: observed_signals marks all output UNPROVEN/observe-only with approvable: false. PASS.
- Orchestrator does not import Athena Python packages. PASS.
- No auto-approval from demo, replay or manual charts. PASS.
- Logging routes through market_observability and Operations collector. PASS.

---

## Findings

### [MAJOR] liquidity.py:118-161 vs risk.py:295-308 -- option_quality threshold unit mismatch

liquidity.py docstring (line 7-11): "Insight volume and open interest are UNITS (shares); the risk.yaml thresholds are in LOTS." It divides raw Insight units by lot_size before comparing against min_option_volume and min_option_oi.

risk.py (lines 295-308) compares ctx.option_volume (typed as int, no documented units) directly against the same thresholds with no lot-size division.

Scenario: NIFTY lot_size 25, 100 lots traded = 2500 raw units. liquidity.py: 2500/25 = 100 lots (at threshold). risk.py: 2500 >= 100 = PASS, even for a contract with only 50 lots (1250 units) which liquidity.py would flag as THIN. The two modules cannot both be correct under the same threshold value.

Fix: document definitively whether ctx.option_volume is in lots or units; verify every caller; if in units add lot-size division in the RiskEngine or change the risk.yaml comment to clarify units.

---

### [MAJOR] 16-variant-replay.md:39 -- held-out date range overlaps development period

Development: "35 sessions (2026-08-04 to 2026-10-01)". Held-out: "8 sessions (2026-09-18 to 2026-10-05)". The held-out START (2026-09-18) is BEFORE the development END (2026-10-01). Three sessions (2026-09-29/30, 2026-10-01) are flagged "can never be held out," confirming they were seen before the held-out was frozen.

Signal partition check: n_dev + n_held = 909 + 232 = 1141 = total. So the sets are complementary (no signal in both). Whether sessions 2026-09-18 to 2026-09-28 are in development or held-out is ambiguous. The verdict (all Holm p = 1.0000) is unchanged either way. But the date descriptions should be clarified: list the exact session dates in each partition or confirm the split is strictly chronological.

---

### [MINOR] risk.py:130-148 / 507-528 -- display vs gate discrepancy on missing daily_loss_rupees

If the Tracker returns a valid day-state dict without the daily_loss_rupees key, sync_daily_state defaults stats.daily_loss_rupees = 0.0 and sets _day_state_unavailable = False (gate allowed) but _daily_rupees_reported = False (risk_today returns null). Gate uses 0.0 and passes the daily-loss check; UI shows unknown. Only manifests if Tracker omits the key; post-T-152 Trackers always include it. No immediate fix; add a comment.

---

### [MINOR] picks.py vs risk.yaml -- max_trades_per_day: 5 is never the binding constraint

Per-trade ceiling Rs 1,500; daily ceiling Rs 2,500. After one stopped trade (Rs 1,500 loss), remaining = Rs 1,000, which is below the Rs 1,500 per-trade ceiling. The daily rupee limit stops entries after the first stop. max_trades_per_day: 5 is never reached. risk.yaml comment ("the per-trade and daily loss ceilings bind first") is accurate. Worth confirming this is the intended design.

---

### [MINOR] early_exit.py:232-258 -- VWAP/EMA cause uses option premium bars

_cause_vwap_ema uses ctx["bars"] which for an option idea are the OPTION contract bars (instrument_token is the option token, see cache_bars_source:491-503). The study shows this cause produces 49 of 54 total false alarms (30% false-alarm rate on target trades). Labelled "UNCALIBRATED defaults." Flag as the primary calibration target when revisiting thresholds.

---

### [NOTE] 14-early-exit-study.md -- net -17.6R arithmetic verified, no double-counting

STOPPED (n=64) and TARGET (n=161) are non-overlapping groups. 54 stopped warned + 54 target warned = 108 total (precision denominator = 108). Net R = 30.75 - 48.33 = -17.58, shown as -17.6R. Correct. R saved uses stop-out price; R given up uses first target price. Appropriate and disclosed.

---

### [NOTE] 16-variant-replay.md -- no look-ahead, Holm correct, costs conservative

All variants fixed in signal_variants.yaml (sha256 0bc9cfa97bc1f35a) before reading results. Break-even at 1R with c = 0.49R: p* = (1 + 0.49) / (1 + 1) = 0.745 = 74.5% shown in Section 3. Correct. Holm over 19 variants; all held-out p = 1.0000. Partial exit costed as two round trips (conservative). Slippage 0.05% per side labelled UNCALIBRATED.

---

### [NOTE] vix_history.py:46-52 -- plausibility bounds appropriate

VIX_MIN = 5.0, VIX_MAX = 100.0 (exclusive). India VIX has historically traded 8-90+. Rejected bars counted, never stored. Idempotent append allows partial back-fills to resume.

---

### [NOTE] regime_vocab.py:21 -- UNMAPPED is correct

HIGH_VOLATILITY, UNCERTAIN, BREAKOUT*, BREAKDOWN* map to UNMAPPED, not guessed. No gate decision uses this module.

---

### [NOTE] Session mode and batch live-window deferral are consistent

PRE_OPEN in session_mode.py (from 08:00, display only) is separate from the opening_window gate (blocks until 09:30). Batch live-window guard defers Kite-heavy jobs during 09:15-15:29. Window-edge tests at 09:14/09:15/15:29/15:30 all pass.

---

### [NOTE] option_guide.py -- DTE guard and lots floor correct

dte_trading = 0 gives EXPIRY_DAY; dte_trading <= 1 blocks the debit spread (DTE_TOO_LOW). _lots_fit returns floor(effective / risk_per_lot); result 0 gives DOES_NOT_FIT. No lot is coerced to 1.

---

### [NOTE] liquidity.py fail-closed

NO_QUOTE is the default verdict. Every path that cannot produce a live two-sided quote returns NO_QUOTE or THIN. Both block APPROVE via block_reason.

---

### [NOTE] observed_signals.py CE/PE direction and tie rule

long = side == "CE". Adverse uses low for CE (stop below entry), high for PE (stop above entry). Stop check precedes target check via break; intra-bar tie registers as STOP. Consistent with T-300. partial flag fires when first LTP sample is more than 2 minutes late; disclosed in the tracking block.

---

## Conclusion

APPROVED WITH NOTES. No order execution, no credential leakage, no boundary violations. The two MAJOR findings (option volume/OI unit mismatch between risk.py and liquidity.py; held-out date range ambiguity in 16-variant-replay.md) need acknowledgement or fix notes in the tracker before those tasks are marked DONE.
