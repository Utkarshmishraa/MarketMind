# Test committee T-097 — consolidated summary (Mon 5 Oct 2026, 06:30–07:30 IST)

Ten read-only Claude agents (one per area of `docs/TESTING_COMMITTEE.md`) ran against the deployed install
(`2ffc434`, later `de28275`) before the first live SHADOW session. Area 1's fault drills (kill/stop/freeze/reboot)
were deferred to after 15:45 IST so the live session is not disturbed. Evidence: `01`–`10` files in this folder.

## Verdict: **GO-WITH-CONDITIONS** for the SHADOW session (no orders, Telegram forwarding off)

No area found a P0 code defect. Every P0 was operational and is listed as a condition.

| Area | PASS | FAIL | BLOCKED | P0 | Notes |
|---|---|---|---|---|---|
| 1 Platform & self-healing | 12 | 5 | 6 (drills deferred) | 0 (1 pre-open action) | batch failed 03:11; duplicate recorder |
| 2 Market data & broker | 17 | 6 | 0 | 1 (Kite expired 06:25 — operational) | /health over-optimistic |
| 3 Decision pipeline & risk | 13 | 2 | 0 | 0 | ban list empty; index engine lacks R:R/₹ checks |
| 4 Ideas & approval inbox | 21 | 2 | 0 | 0 | gate blocks every idea on R:R; personal option card label |
| 5 Trade Tracker | 18 | 2 | 0 | 0 | personal levels need Kite; no time exits |
| 6 Dashboard UI | 11 | 1 | 0 | 0 | breadth tile from remote feed |
| 7 Pages & Orchestrator UI | 17 | 4 | 4 (Kite) | 0 (Kite login) | batch failure invisible in UI |
| 8 AIAD | 16 | 4 | 1 | 0 | no model admitted cold on the RTX 2060 |
| 9 Replay & benchmark | 9 | 9 | 0 | 0 | scoreboard over-counts "notified"; holdout not untouched |
| 10 Security & integrity | 19 | 5 | 2 | 0 | Next /api handlers bypass the guard; WS any origin; 777 files |

## Conditions before 09:15 IST (status at 07:30)

| # | Condition | Status |
|---|---|---|
| C1 | Kite login on the Kite machine (token expired ~06:25; one Kite login per API key, T-207) | **User** |
| C2 | Only one recorder at 08:50 (one-off `mia-recorder-20261005.timer` duplicated the weekday timer) | DONE — one-off stopped and disabled |
| C3 | Today's F&O ban list loaded (nightly NSE download timed out) | DONE — AMBUJACEM, BANDHANBNK, SAIL loaded 07:01; risk gate now fails closed when a day's list is missing (`8684152`) |
| C4 | Orchestrator dashboard switched to **Live** (this browser profile was left in Replay) | **User** |
| C5 | 08:56 IST: local model loaded by `aiad-warm` (`ollama ps`), AIAD admission `run_local` | Check at 08:56 |
| C6 | After 08:35: contract facts NIFTY FRESH (`/api/orchestrator/contract-facts`) | Check at 08:40 |
| C7 | Personal position shows MIA levels after Kite login (levels need the underlying spot) | Check after C1 |

## Findings → tickets (P1 first; P2 kept in the area files)

| Ticket | Finding (area) | Severity |
|---|---|---|
| T-212 | /health, Insight :8004 /health and the Kite pill report healthy/configured while the Kite token is expired; a login failure before the open reads "Market closed (not an outage)" (2, 6) | P1 |
| T-213 | Dashboard index strip (breadth, VIX) comes from the remote Insight labelled NSE_LIVE with an empty timestamp and contradicts the Kite-built data; no stale marker (2, 6) | P1 |
| T-214 | Security: 21 Next.js `/api/*` route handlers accept cross-site POSTs and call Athena server-side (guard bypass, e.g. Kite disconnect); WebSockets on :8000/:8004 accept any Origin (10) | P1 |
| T-215 | Runtime data world-writable (mode 777: databases, logs, replay data); replay WAL owned by the operator user (1, 9, 10) | P1 |
| T-216 | Batch failures are silent (no watchdog alert, not on the Batch page); NSE downloads fail because NSE stalls on the scheduler's custom User-Agent — user decision on the User-Agent (1, 3, 7, 9) | P1 |
| T-217 | Risk gate BLOCKs every entry idea: the idea engine's own levels give reward:risk 0.5–1.14 vs the 1.5 minimum, so with enforce every approval needs an override — user decision: align levels or the minimum (4) | P1 (decision) |
| T-218 | Personal/Tracker option cards in the inbox read "BUY · stock" and show the current premium as entry when the payload has no `contract` (4) | P1 |
| T-219 | Scoreboard counts trades as "MIA notified" when only the watchlist was sent (corrected: 18 trades, 50 % T1, −Rs 11,461); "16/17 to the minute" overstates the Liquide match; the modelled holdout includes the calibration sessions (9) | P1 |
| T-220 | The index (NIFTY) RiskEngine never checks reward:risk or per-trade rupee risk — must exist before any PAPER/ALERT mode (3) | P1 |
| T-221 | AIAD admission reserves 6 GB RAM on a 5.8 GB WSL machine (RTX 2060), so no text model is admitted cold; `check_workflow.py` reads the wrong path in the monorepo (8) | P1 |
| T-222 | Tracker: no equity lifecycle unit tests; no time/session-end exits (strategy decision); one rejected outbox event can block later ones (5) | P1 |
| T-223 | Platform: Orchestrator ignores SIGTERM until the 20 s kill; Repair runs `wsl --update` in market hours; `localhost` from Windows takes ~21 s (IPv6 first) (1) | P1 |
| T-147, T-083 | Full Kite API key returned to the browser; Kite secret in localStorage during OAuth — still open (10) | P2/P1 security |

Area 1 drills (restart budget, kill/stop/freeze, WSL reboot, clean-clone launcher) run after 15:45 IST.
