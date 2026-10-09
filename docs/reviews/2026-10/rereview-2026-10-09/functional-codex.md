# T-511 — Codex functional acceptance review, 9 October 2026

Initial read-only pass, approximately 08:30–08:40 IST. Live observations and fixture-test results are distinguished below. No live idea was approved and no account values or raw broker bodies were saved.

| ID | Severity | Area | Finding | Evidence | Expected | Ticket |
|---|---|---|---|---|---|---|
| FN-C01 | LOW | Acceptance coverage | No live approval-to-track result can be established from this snapshot: no Approve control was present, and the brief prohibits approving real ideas. | Standalone desk rendered at 1366/390/1920: Approve controls 0; AI panel and Ask control present. | Exercise a supervised test flow outside the session, then observe a legitimate user approval and entry without reviewer mutation. | T-511 verification gap, not a product defect. |
| FN-C02 | LOW | AI and alerts | Rendered controls and deterministic tests do not prove audible live alerts or actual local-model answers. | AI panel/Ask control visible; no Ask POST or synthetic alert injected into live services. | Observe a legitimate live event and advisory answer with provider/grounding labels. | T-511 verification gap; Claude AI-area review also applies. |

## Live cross-service comparison

Read GET /api/orchestrator/monitor on :8001, GET /api/tracker/personal/positions?status=open on :8002 and GET /broker/kite/positions on :8000. All returned HTTP 200. Passed their in-memory bodies to the existing `scripts/verify.py::consistency_checks` (T-440); emitted only agreement status:

```text
monitor: HTTP 200
tracker: HTTP 200
kite: HTTP 200
PASS: open positions agree (monitor / tracker / Kite)
PASS: day result agrees (monitor / tracker / Kite)
```

This checks the existing comparator's semantics and tolerance (1 rupee), not independent reconciliation of fills, charges, or the precise figures rendered in Personal Trades. Sequential requests can cross price ticks. The source APIs may use caches; HTTP 200 alone does not prove freshness. Market Insight panels versus Kite remain unverified.

## Regression evidence — fixtures/source checks, not live actions

```text
node --test mia/tests/test_t389_desk_model.js mia/tests/test_demo_already_approved.js mia/tests/test_t341_alerts_fx.js
59 passed, 0 failed

node --test mia/tests/test_desk_ai.js mia/tests/test_ai_chip.js
17 passed, 0 failed
```

Covered behavior includes already-approved items, duplicate decision requests, alert deduplication and acknowledgement, stale-event suppression, quiet-window/flood/mute handling, reduced-motion behavior, AI single-flight/cache/unavailable handling, withholding approval/sizing/order wording, AI chip labels and default desk selection. Browser audio playback, real model inference, live lifecycle persistence and broker-entry matching were not exercised by these Node tests.

No new confirmed functional defect emerged from this limited pass. Do not mark functional acceptance DONE on this evidence. Claude should merge these observations and remaining gaps with the other T-511 area reports.

Read-only comparison harness is outside the checkout at `C:/Users/Utkarsh Mishra/.codex/visualizations/2026/10/09/01a11e86-0f98-7913-8728-3648604d7ef7/t511-consistency.py`; it never prints account values.
