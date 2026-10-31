# T-349 Evening gate fixes (6 Oct 2026)

Source: docs/reviews/2026-10/21-market-expert-round2.md (advisor decisions, followed as written). Deploy after the close; no mid-session restart.

## 1. Option volume/OI units (T-345)
- Insight `totalTradedVolume` / `openInterest` are UNITS (contracts x lot). risk.py compares them with limits documented in lots (min_option_volume 100, min_option_oi 500), so the check never bound for NIFTY.
- `core/orchestrator/pipeline.py`: `units_to_lots(units, lot_size)` divides by `facts.lot_size` from the fresh Kite contract facts already read there. A missing or non-positive lot size gives None, which risk.py reads as OPTION_VOLUME/OI_UNAVAILABLE (fail-safe, as before). risk.py is unchanged. The option evidence keeps the raw units and adds `lot_size`, `volume_lots`, `open_interest_lots`.
- Thresholds unchanged. New keys `option_quality.nifty_weekly` (enabled false; 1000 lots, 5000 lots, 1.0 percent) record the advisor's proposal. UNVERIFIED practitioner rules of thumb; nothing reads them. Tune from archived chain snapshots (T-164/T-183) after 20 sessions.

## 2. Reward:risk basis
- Option cards put T1 at 1.0R, T2 at 1.5R, T3 at 2.33R, so a T1 basis against 1.5 failed every card in enforce mode.
- `entry.rr_basis` in risk.yaml: `t1` (old), `t2` (default, advisor decision of 6 Oct), `blended` (mean R of the available targets). `min_risk_reward` stays 1.5; equality passes after rounding to 2 decimals.
- `ideas/risk_gate.py` check text lists every target: "R:R T1 1.00, T2 1.50, T3 2.33; gate uses T2 ...". No targets, a missing T1 on the t1 basis, or an unknown basis = UNAVAILABLE, never PASS. A missing T2 falls back to the highest available target and the text says so. A missing `rr_basis` key keeps the T1 behaviour.
- Not changed here (other owners): risk.py:414 (NIFTY RiskEngine, still T1), picks.py and ideas-view.js (show "to T1" labels from `reward_risk_t1`), and `/api/orchestrator/ideas/config` (does not expose `rr_basis`). Session outcomes do not display the gate R:R. Follow-up needed so every display names the same basis.

## 3. costs.yaml (as_of 2026-10-06)
- equity_intraday.nse_txn_pct 0.00297 -> 0.00307. New `futures` block (STT sell 0.05, NSE 0.00183, stamp buy 0.002, IPFT Rs 0.01/crore, SEBI Rs 10/crore, brokerage 0.03 percent capped Rs 20, GST 18). Source zerodha.com/charges, fetched 6 Oct 2026. Options IPFT stays Rs 0.01 per crore.
- Consumers: replay_lab/outcomes.py (options blocks), replay_lab/backtest/engine.py (equity blocks), option_guide.py and risk_budget.py (options). Nothing reads `futures` yet.
- `gate_config_version()` hashes costs.yaml: the cell cache reads as foreign and verdicts show HOLD (shadow mode: card text only, routing unchanged) until the nightly `backtest_run` rebuilds it. Run `backtest_run` straight after the deploy.

## Tests
test_idea_risk_gate.py (each basis, fallback, rounding, UNAVAILABLE), test_risk_entry_evidence.py (lots conversion with lot 65), test_backtest_gate_cache.py (costs values, futures block), test_settings_registry.py (new keys registered), test_signal_router.py (D10 test updated).
