"""The quant engine of MarketMind research (audit 16 Nov 2026, Phase 1 quant core + Phase 2 jump model). SIMULATED.

* ``rng``            the one seeded-generator rule (SeedSequence streams per block of paths, keyed cell seeds);
* ``resample``       the ONE bootstrap: iid, stationary and circular block indices, automatic block length, clustered
                     (whole-session) means; every bootstrap of core/backtest and strategy_lab calls it;
* ``montecarlo``     empirical (recorded outcomes, block-aware) and parametric paths;
* ``risk``           strategy-risk figures over paths (drawdown, VaR / ES, streaks, ruin, limits, recovery, costs);
* ``permutation``    block-aware permutation tests against a naive benchmark or a control;
* ``jump``           Merton jump-diffusion: exact simulation, P / Q kept apart, two estimators with intervals, GBM check;
* ``first_passage``  P(target before stop within the hold) on the option premium path (underlying fallback labelled);
* ``volatility``     EWMA and HAR-RV forecasts, implied against forecast variance over the hold;
* ``seasonality``    the per-instrument time-of-day volatility profile;
* ``pricing``        the Merton series price of a European option on the forward, its Q calibration to option prices
                     (MertonQ, a type apart from the P law of ``jump``) and the P / Q gap;
* ``surface``        the implied-volatility surface from recorded quotes (parity forward, smile fit, RR25 / BF25, term
                     slope, IV rank) and its small gzip cache;
* ``pricing_check``  the one pricer against recorded quotes (round trip, solver failures, parity, Greeks), the
                     out-of-sample model comparison and the "model versus market" read of one contract;
* ``runs``           the reproducibility record of every run (seed, hash, data and code version, convergence, status);
* ``entry``          the thin entry point for nightly research and ``python -m backtest.quant``.
Research output only: nothing here approves, rejects, sizes or changes a live alert, and nothing is a gate (D-006).
"""
LABEL = "SIMULATED"
