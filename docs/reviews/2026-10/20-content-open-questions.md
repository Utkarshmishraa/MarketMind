# 20 - Content review: open numeric questions (not changed, owner to decide)

Raised by `20-committee2-content.md` (N1 and m9). No config default was changed. Date: 2026-10-06.

## Q1. Is Target 1 for option ideas 1.0 R or 1.5 R?

Found in the code:
- `mia/config/ideas.yaml:44`: `targets_r: [1.0, 1.5, 2.33]`. `mia/orchestrator/ideas/options.py:182` builds `targets = entry + k * risk` for each k, so an option idea's Target 1 is 1.0 R (break-even win rate 50 percent before costs).
- `mia/config/risk.yaml:19`: `min_risk_reward: 1.5` ("reward to T1 / risk to the stop").
- `mia/orchestrator/tests/test_signal_router.py:218-224` (design D10): "with targets_r[0] = 1.0 the committed 1.5 reward:risk gate blocks; the engine does not widen targets." So a 1.0 R first target is blocked by the 1.5 gate by design.
- Teaching copy in `coach-content.json` (`reward_risk`) uses 1.5 as the example (40 percent break-even) and also mentions 1.0 (50 percent); it says "to Target 1" and "at or above the configured minimum", which is true for either value. Wording left as is.

Question for the owner: should the option-idea T1 be 1.5 R (so ideas can pass the gate), or should the gate read a different target? Not tuned here.

## Q2. IPFT charge `ipft_rupees_per_crore: 0.01`

- `mia/config/costs.yaml:28` and the registry mirror `mia/config/settings_registry.yaml:745` hold `0.01`. The comment cites zerodha.com/charges ("Rs 0.01 per crore + GST").
- Consumers: `mia/orchestrator/option_guide.py:186` and `mia/orchestrator/risk_budget.py:122` divide by 1e7 and apply to traded value (premium turnover).
- The reviewer reports the broker page for NSE options as Rs 50 per crore (UNVERIFIED beyond that page). If 50 is right, the effect on a typical trade is about a rupee, so the impact is small.

Question for the owner: verify against the current NSE circular, then decide whether to change the default.
