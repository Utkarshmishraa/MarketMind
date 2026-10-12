# T-708: option-buying alert diagnosis

Checked 12 Oct 2026, during the NSE session. This was a read-only diagnosis: no service was restarted, no inbox decision was made, and no broker mutation was called.

## Finding

Option idea generation is not globally blocked. At 10:16 IST, the running Orchestrator reported session `LIVE`, `new_alerts_allowed: true`, service `ready`, and effective trading mode `SHADOW`. Kite (`ZERODHA`) was `VALID`; FYERS was disconnected, which is separate from the Kite-backed option data path.

A read-only `GET /api/orchestrator/ideas?mode=live&limit=500&events=compact` returned a current option idea:

| Field | Observed value |
| --- | --- |
| Underlying / contract | HDFCLIFE / HDFCLIFE26OCT565CE |
| Setup | `INTRADAY_BREAKOUT` |
| Event | `NEW_IDEA` at 10:05 IST, premium ₹13.55 |
| Idea status | `ACTIVE` |
| Inbox status | `PENDING_APPROVAL` |
| Notification policy | `notify=true`, no silent events |
| Backtest annotation | `HOLD`: direction disagreement, gate-cache config mismatch, and modelled-only evidence |

The backtest annotation is not suppressing this entry: the committed `backtest_gate.mode` is `shadow`, and the event itself says `routing: UNCHANGED`. The idea was saved and remains pending approval. The read-only query proves the alert exists in the Orchestrator data model; it does not prove a particular browser tab rendered it or that an external notification was delivered.

## Why alerts can be absent

The live staged-option worker returns without creating signals when the session is not live or no latest universe scan is available (`mia/orchestrator/ideas/service.py:741-756`). Candidate underlyings must also be in the current scan and have usable Kite instrument/contract data. A new stock-option setup can be excluded by the ban gate or expiry floor; the chooser requires at least five NSE trading sessions to expiry for stock options (`mia/orchestrator/ideas/staged.py:212-217`, `mia/config/ideas.yaml:59-67`). The intraday option builder requires a daily bias, a completed opening range, a qualifying breakout of both the opening-range and previous-day level, the correct VWAP side, and at least 3× earlier-session average volume (`mia/orchestrator/ideas/options.py:85-112`, `mia/config/ideas.yaml:49`). Staged alerts have their own hold, timing, retest/premium-bar, and level-validity conditions (`mia/orchestrator/ideas/staged.py:269-370, 480-542`).

After generation, F&O count caps are configured off (`mia/config/ideas.yaml:82-90`), so those caps are not the current broad blocker. The remaining policy can still silence duplicate same-underlying/same-option-type entries; the store records suppressed entry reasons in `idea_notify_log` (`mia/orchestrator/ideas/policy.py:15-18, 32-88, 92-131`; `mia/orchestrator/ideas/store.py:590-603`). Invalid entry levels are also deliberately kept out of the inbox.

The separate approval gate controls whether a person can approve a card; it does not control whether the signal is generated. The backtest gate only changes routing when explicitly set to `enforce`; current config is `shadow` (`mia/config/risk.yaml:94-105`).

## What is blocked in the current runtime

The effective trading mode is `SHADOW` (reported by the live `/api/orchestrator/status` GET at 10:16 IST; it comes from `ORCHESTRATOR_TRADING_MODE`, defaulting to SHADOW in `mia/orchestrator/config.py:77,116-118`). SHADOW is the safe default and intentionally disables outbound Telegram alerts. The inbox also holds a generated idea at `PENDING_APPROVAL`; notification forwarding is a separate switch, defaults off in `mia/orchestrator/inbox.py:40`, and only approved rows are considered by the forwarder (`mia/orchestrator/api.py:187-214`).

Therefore:

- If “no alerts” means no Telegram message, yes: outbound notifications are disabled in the observed SHADOW runtime; the forwarding switch and human approval are additional requirements.
- If it means no in-app option ideas, no: the app’s read model contains a fresh HDFCLIFE option entry pending approval. If it is missing from the page, investigate the page/filter/render path separately; do not relax signal gates based on this diagnosis.

## Validation

The existing alert-flow, staged-alert, options-engine, and idea-risk-gate tests passed offline: **52 passed**. These suites use test fixtures; no live broker calls were made by the test run.
