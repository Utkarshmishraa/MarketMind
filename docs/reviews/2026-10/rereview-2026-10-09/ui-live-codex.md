# T-511 — Codex live UI review, 9 October 2026

Initial rendered-page pass, approximately 08:30–08:40 IST. Application code was not edited, committed, pushed or deployed during this review. The live deployment can change independently; this is a point-in-time observation, not certification of a release SHA.

The interactive browser tool failed to initialize (Windows sandbox helper error). Fallback: installed WSL Playwright/Chromium, fresh browser context, Asia/Kolkata timezone. External network requests and non-GET/HEAD/OPTIONS methods were blocked in this context. No approval, login, restart, repair or account controls were activated. Blocking external resources and mutations limits this pass; ordinary user browser behavior may differ. Existing page GET handlers are not proven free of side effects (T-442).

Windows-side connectivity: Dashboard :3000, Orchestrator /health/ready :8001 and AIAD :3100 all returned HTTP 200. Rendering used the WSL loopback endpoints, so this is not a full Windows-browser or LAN acceptance check.

## Findings

| ID | Severity | Area | Finding | Evidence | Expected | Ticket |
|---|---|---|---|---|---|---|
| UI-C01 | MEDIUM | Readability | Visible leaf text remains below 12 px across several pages. | At 1366 px: /personal-trades minimum 9.5 px (284 leaf elements below 12); /market-insight 10.5 px (107); /dashboard 10.4167 px (11); /session 11.5 px (26); /news 10 px (23); /development 10 px (335). Standalone :8001 desk minimum 10.5 px at all three widths. Computed styles after hydration, not estimated from screenshots. | T-509 acceptance: no text below 12 px; body/table scale raised. | Covered by T-509; do not duplicate. |

## Verified observations

13 routes at widths 1366, 390 and 1920: **39/39 HTTP 200**, zero observed JavaScript `pageerror` events, zero observed HTTP 5xx responses, zero document-level horizontal overflow. Routes: /dashboard, /personal-trades, /market-insight, /session, /settings, /chart, /portfolio, /news, /backtesting (Research lab), /batches, /development, /system and /orchestrator. Heights: desktop 768; phone 844. Samples were taken 1.5 seconds after DOMContentLoaded; late failures remain possible.

No `DEMO / SIMULATED`, `SIMULATED DATA` or `TEST MODE ON` marker was detected in the sampled main-page text. This narrow marker check does not establish provenance of every displayed number or market-hours separation; this pass was before 09:15.

Standalone http://127.0.0.1:8001: v2 desk and AI panel present at 1366/390/1920, Ask control present, zero page errors and document overflow. No Approve button was present in these snapshots; absence of an actionable item limits live approval-flow verification.

## Remaining acceptance

Actual Windows/browser and LAN interaction, screenshots and visual inspection, internal panel clipping/scrolling, broken-link click-through, long-duration console monitoring, and a market-hours pass remain pending. These measurements do not establish that every page is visually correct. T-510 (trade-file space usage) needs visual confirmation; this pass neither closes nor duplicates it. /insight comparison and /ux-designs supplementary links were not included in the 13-route pass.

Read-only harness saved outside the checkout: `C:/Users/Utkarsh Mishra/.codex/visualizations/2026/10/09/01a11e86-0f98-7913-8728-3648604d7ef7/t511-review.cjs` and `t511-desk.cjs`. The harness emits only layout/error metadata, not account values or raw broker bodies.
