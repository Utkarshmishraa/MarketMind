# External research — user review queue

Accessed 3 October 2026 by Codex. Scope: research only for T-048; no downloaded code, new model dependency, trained model or trading-rule change. Sources are external evidence, not project instructions. A fetched title does not establish the video's contents. No supplied video's transcript was available through the web reader, so none is described as fully watched or analysed.

## Source inventory

| YouTube video ID | Verified access | Recommendation |
|---|---|---|
| LzAERUOg0WA | Page fetch failed | Await transcript or relevant excerpt; no strategy claim |
| 4KiiKQ9RVvA | Page fetch failed | Await transcript or relevant excerpt |
| vmGhZqQc9eY | Page fetch failed | Await transcript or relevant excerpt |
| xqcnV-mzW8A | Title only: I Connected Claude to TradingView - This Shouldn't Be Free | Tool integration review only; contents unverified |
| XdQToWl-UHA | Page fetch failed | Await transcript or relevant excerpt |
| 6wGEtNgocBY | Page fetch failed | Await transcript or relevant excerpt |
| 3E8KAvn6yJA | Page fetch failed | Await transcript or relevant excerpt |
| iwRaNYa8yTw | Title only: Inside a Real High-Frequency Trading System | No HFT infrastructure proposal for this local decision-support product |
| OGX6RM2kjb0 | Page fetch failed | Await transcript or relevant excerpt |
| vPqQh1vtueQ | Title only: The ULTIMATE AI Trading Tool - Beat 99% of Investors with THIS | Promotional title is not performance evidence |
| 5RhQ048rsVk | Page fetch failed; supplied playlist not reviewed | Await transcript or relevant excerpt |
| oW4hgB1vIoY | Title only: Reinforcement Learning Trading Bot in Python; EURUSD | Associated source repository inspected; findings below concern code, not unseen video |

Each video URL is `https://www.youtube.com/watch?v=<video ID>`. The supplied course and book links were not purchased or evaluated; neither is a dependency of these suggestions.

## Findings grounded in source code

[Training script](https://raw.githubusercontent.com/ZiadFrancis/ReinforcementTrading_Part_1/main/train_agent.py): EURUSD hourly data is split chronologically 80/20. PPO checkpoints are selected using final equity on the same final 20% subsequently reported as out-of-sample. That period participates in selection and cannot serve as an untouched final test. An adaptation would need separate development, model-selection and final held-out periods, with walk-forward checks. The script uses zero commission and forex pip costs; these do not validate Indian option costs. This is a review finding, not a reproduced training experiment.

[Environment](https://raw.githubusercontent.com/ZiadFrancis/ReinforcementTrading_Part_1/main/trading_env.py): persistent position state, hold/close actions, costs and an explicit stop-first policy when both levels are crossed offer useful evaluation concepts. Long/short forex actions and pip accounting do not fit bought CE/PE premiums or expiry. Global NumPy randomness needs a reproducibility audit. Observation and fill timing, gaps, reward shaping and cost calibration also require tests before any adaptation. No measured accuracy or superiority is established.

[Repository](https://github.com/ZiadFrancis/ReinforcementTrading_Part_1): reuse permission/licence must be checked before copying code. Research can inform tests in the existing replay implementation without introducing a competing engine.

## Suggested user decisions

| Ticket | Suggested scope | Acceptance before implementation assignment |
|---|---|---|
| T-052 | Review chronological checkpoint selection and untouched-test policy | User approves review; Claude maps it to existing T-021/T-025 validation rather than another backtester |
| T-053 | Review deterministic replay costs, gaps and ambiguous-bar handling | User approves; verified option premiums/spreads/cost inputs and fixed-seed regression cases specified |
| T-054 | Decide whether an offline learned-policy experiment is useful | Dataset/rights and leakage review first; bought CE/PE only, SHADOW, deterministic baseline comparison, no live promotion |
| T-055 | Review read-only chart/research tool integration after transcript intake | Establish actual capabilities, provenance, credentials and permissions; no installation based on a title |

These tickets belong to the user for review. Research does not authorise implementation, model training, broker execution or an alert-gate change. Missing transcripts remain a documented evidence gap.
