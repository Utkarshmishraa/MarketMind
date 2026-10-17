# Open-ticket triage, 17 Oct 2026 (Saturday, read-only)

Scope: every IN PROGRESS, TODO and BLOCKED row in the task database (72 rows: `python -X utf8 scripts/tasks.py list --state ...`).
Method: `tasks.py show <ID>`, `git log --all --grep <ID>`, the code and tests on `origin/main` (8b5c281b), the gate script,
the live Docker stack (8/8 containers healthy, `GET http://127.0.0.1:3300/api/orchestrator/health` ready) and the WSL
distro (no MarketMind / Ollama systemd units installed, `ollama.service` inactive). No board change and no code edit was made.

Classes: **ALREADY-DONE** (acceptance met on main, evidence checked), **SUPERSEDED** (replaced by a later ticket or decision),
**STALE-RESET** (IN PROGRESS, nobody on it, back to TODO), **REAL** (still needed; "active" = claimed and worked 16-17 Oct,
keep IN PROGRESS), **OWNER** (needs the owner's decision or a manual step).

Counts: ALREADY-DONE 2 · SUPERSEDED 13 · STALE-RESET 6 · OWNER 8 · REAL 43 (13 active today/yesterday, 30 not started).

Note on DONE: CLAUDE.md (R-086) says DONE needs the owner's acceptance; the board already uses "DONE; verified 17 Oct" rows
under the owner's 17 Oct instruction, so the two lines below follow that form. Use IN REVIEW instead if that instruction does not cover them.

## Table

| ID | Title (short) | Class | Evidence / scope | Size | Safe now |
|---|---|---|---|---|---|
| T-492 | Verified exchange schedules across engines | ALREADY-DONE | `mia/orchestrator/tests/test_t492_session_time_literals.py` on main (889d4343): ratchet over all service packages, each remaining literal listed with reason; row text already says IN REVIEW | - | - |
| T-588 | Price ladders and evidence on idea cards | ALREADY-DONE | `mia/tests/test_desk_pick_plain_2026_10_09.js:33` ladder Stop / Now / Trigger / Target 1 (Now between the right levels); `mia/tests/test_t611_step_headlines.js:74` evidence `n 101 · -₹128/lot · UNPROVEN`; both run by the gate (release-gate.sh:324 runs every mia/tests/*.js); Desk ladder refined by T-902 | - | - |
| T-518 | One healthy Ollama service | SUPERSEDED | Docker runtime (CURRENT_STATE 16 Oct; D-36 / ADR-C1): AIAD uses Ollama on the Windows host (`deploy/docker/compose.yaml:511` `AIAD_OLLAMA_URL http://host.docker.internal:11434`); WSL `ollama.service` inactive and no unit file | - | - |
| T-549 | Prevent WSL shutdowns | SUPERSEDED | WSL/systemd runtime retired (CURRENT_STATE 16 Oct); Docker Desktop + `MarketMind Docker watchdog` scheduled task (every 2 min) replace the keep-alive | - | - |
| T-530 | Orchestrator stalls from long SQLite writes | SUPERSEDED | T-564 (event-loop SQLite off-loop), T-793 DONE 16 Oct live-verified (sqlite_write_lock_held logging), root-cause experiment is T-841 | - | - |
| T-570 | Desk polling load / first paint | SUPERSEDED | ETag/304 built (http_perf.py); legacy polls removed by T-585; push events by T-586 (new idea in 306 ms, poll fallback 15 s); /monitor diet T-566 -> T-927 | - | - |
| T-592 | Fired ideas time-ordered, lapsed labelled | SUPERSEDED | Desk layout replaced by stage columns T-612.x / T-846 / T-886: `desk-model.js:508,517` LAPSED / SKIPPED go to "ended" with "did not happen"; time-ordered single list no longer the design | - | - |
| T-616 | UI quality audits umbrella | SUPERSEDED | Only 00-baseline + 01-inventory exist; the later phases ran as their own tickets and the owner's redesigns T-886 (Desk), T-895 (Insight), T-552 (Dashboard); per-ticket e2e is now a standing rule in CLAUDE.md | - | - |
| T-299 | Keep the board focused | SUPERSEDED | T-908 DONE: task DB is the source, BOARD.md generated (`tests/ops/test_t908_board_from_db.py`); this triage does the archive pass | - | - |
| T-305 | RSI-reclaim variants | SUPERSEDED | No RSI-reclaim family in `config/ideas.yaml` / `strategies.yaml` / `family_basis.yaml` (only the early-exit VWAP/EMA reclaim); entry research now runs as pre-registered candidates in T-869 step 2 (D-18) | - | - |
| T-347 | Daily trade cap vs risk | SUPERSEDED | T-882: `config/guardrails.yaml:15 trades_per_day: null # removed`; T-874 personal rules advisory. The 1.5 reward:risk question (T-217) belongs to T-869 / T-294 | - | - |
| T-414 | Split UX findings into tickets | SUPERSEDED | Design tickets T-393..T-404 are no longer in the DB; the owner's 16-17 Oct redesigns T-886 / T-895 and R-108 (cards, vertical columns) replace the 9 Oct canvases | - | - |
| T-486 | Read-only demo and morning checks (12 Oct) | SUPERSEDED | Date passed; `scripts/demo-readiness.sh` is the WSL `marketmind demo-check` of the retired runtime; Docker health + watchdog + nightly snapshot replace it | - | - |
| T-505 | Board decisions / process docs | SUPERSEDED | `board_summary` no longer exists; T-908 (DB board) and T-904 (single source of truth audit, SSOT batches) carry the work | - | - |
| T-605 | Underlying-first signals before live use | SUPERSEDED | Exactly T-869 step 2 (8 pre-registered underlying-first candidates, Holm, held-out decision rule, 16 Oct) | - | - |
| T-494 | Persist journal, alert timing, overrides, carry | STALE-RESET | Orchestrator journal on main (10 Oct); open: Tracker side + migration, user take/link. No commit since 10 Oct | M | yes |
| T-503 | Manual holdings + news tagging audit | STALE-RESET | Server store on main (`test_t503_manual_holdings_store.py`), but `PortfolioPage.jsx:850-892` still keeps holdings in localStorage (client migration = Codex lane); news-tagging audit not started. No commit since 10 Oct | M | yes |
| T-590 | Immediate feedback for Desk actions | STALE-RESET | Code present: `desk-v2.js:1890-1898` acknowledge shows at once and rolls back with "Acknowledge failed: <reason>"; missing: the e2e that a server error rolls it back (no test matches). Only S work left. No commit since 8 Oct | S | yes |
| T-820 | Corporate-action re-adjustment | STALE-RESET | Minute archive + Athena cache built 15 Oct; open: backtests read one consistent series or refuse, live recordings labelled never-adjusted, signal-engine warm-up | M | yes |
| T-824 | IV series from bhavcopy; exit efficiency | STALE-RESET | Part 2 live 16 Oct; part 1 (IV) not started: confirm from the NSE primary source that the F&O bhavcopy has no IV, then DERIVED Black-Scholes IV | M | yes (research) |
| T-368 | Replay evidence chronological / reproducible | STALE-RESET | Codex; last commit 13 Oct; open: frozen inputs, historical rule execution, parity. Overlaps T-827 (DONE) and T-831 | L | yes |
| T-286 | Runtime data in the Windows data root | OWNER | Data root live since 15 Oct (8/8 containers healthy on `local-data/docker`); open is the owner's acceptance and a decision: drop the WSL rollback drill (runtime retired) and allow deleting the WSL data copies | - | owner |
| T-757 | RECURRING personal figures | OWNER | Not "no commit": `trade_tracker/tests/test_personal_product_reconciliation.py` (6 tests) + `client/tests/e2e/t757-broker-risk.spec.ts` with 3 baselines on main (e384c9e3 14 Oct "partial", b9c69808 15 Oct), gated. Needs Claude review vs acceptance, then the owner checks a converted MIS->NRML trade on Trades live | S | review now |
| T-781 | Laptop blue screen (nvlddmkm) | OWNER | Owner updates the NVIDIA driver on the laptop (RTX 5070 Ti, driver 592.01) | - | owner |
| T-864 | Desk black content area in the pane | OWNER | Owner opens /orchestrator on a real screen (Desk since rebuilt by T-886); a defect only if it reproduces | - | owner |
| T-113 | Rotate the Kite API secret | OWNER | Owner rotates and pastes it in Settings > Zerodha; Claude verifies the login before the next open | - | owner |
| T-298 | Legal / terms review | OWNER | Owner arranges a professional review (BLOCKED) | - | owner |
| T-604 | Option-selling research | OWNER | Parked by the owner 9 Oct ("future"); stays TODO until the owner unparks it | L | owner |
| T-506 | Retire Insight copy + vasun WSL copy | OWNER | Insight part done (T-594, T-901 deleted both copies; WSL has no MarketMind units); left: runbook Part B on the laptop as administrator (`docs/handoffs/T-506-...md`, `scripts/Test-VasunWslCopy.ps1`) | S | owner |
| T-859 | Option stop slippage report | REAL (active) | Being built now (uncommitted `session_outcomes.py` + `test_t859_stop_slippage.py`) | M | yes |
| T-860 | Late triggers report | REAL (active) | Being built now (`test_t860_trigger_lag.py` untracked) | M | yes |
| T-829 | Paper ledger: nightly shadow ledger | REAL (active) | Started 17 Oct (87209d26) | M | yes |
| T-830 | Paper ledger: scoring + API | REAL (active) | Started 17 Oct, after T-829 | M | yes |
| T-933 | Unknown-symbol lookup speed | REAL (active) | Started 17 Oct | S | yes |
| T-936 | Old replay ideas show proper names | REAL (active) | Started 17 Oct | S | yes |
| T-935 | Small-sample backtest wording | REAL (active) | Confirmed open: `desk-format.js:153` btStats prints `n 1 · T1 100%` with no qualifier | S | yes |
| T-938 | Raw timestamps on Desk / old dashboard | REAL (active) | Confirmed open: `dashboard.js:44,68` print `row.timestamp` raw | S | yes |
| T-442 | Read-only idea requests write nothing | REAL (active) | Taken over 16:15; WIP only on `codex/queue-17oct` (e3247334, bf2e6ea4); `test_read_paths_no_write.py` not on main | M | yes |
| T-904 | One source of truth | REAL (active) | Audit done (b28de473), SSOT batches T-905/906 DONE, T-913/T-925 IN REVIEW; umbrella for the rest | L | yes |
| T-911 | One alert service | REAL (active) | Pipeline map done (1b83ab0a); design + steps next | L | yes |
| T-869 | Staged entries vs random walk | REAL (active) | Step 1 done, step 2 pre-registered 16 Oct; harness work (step 2a) not committed yet | L | yes (offline replay) |
| T-866 | Cold /monitor read | REAL (active) | Steps 1/2a built 16 Oct; step 2 fix. Overlaps T-927 (same build cost): merge into one ticket | M | yes (fixture) |
| T-867 | Gate skips signal-engine scanner tests | REAL | Confirmed: gate venv `/opt/marketmind/mia/.venv` has no pyarrow (`ModuleNotFoundError`); fix in `scripts/release-gate.sh` + venv requirements; unexpected skip of a listed file = FAIL | S | yes |
| T-877 | Citations re-cite / over-claims | REAL | Confirmed: `ideas/ban_gate.py:5-7` still cites the Dec 2024 master circular (no CIR/2025/79, no NSE/SURV/71090); 13 `citation_verified: false` in config. Needs primary-source reading (D-004) | M | yes |
| T-928 | Fixed 15-min opening block | REAL | `risk.py:229` uses `_OPENING_MINUTES = 15`; label CONVENTION or sourced data guard + replay study; no behaviour change before the study | M | yes (replay) |
| T-924 | Personal-budget leftovers | REAL | Confirmed: `dashboard.js:710,722` "Daily loss budget used", `desk-model.js:1838-1839` "your setting", `coach-content.json:59,284` "your risk percent", `risk_budget.py:68 your_setting` dead. Prereqs T-586 / T-920 are deployed | S | yes |
| T-367 | Desk login / write guard | REAL | Owner decided (b) desk passcode 9 Oct; ordered fix list in `docs/reviews/2026-10/t367-security-review.md`; flag-ON gate test | L | yes (weekend) |
| T-841 | SQLite on bind mount under load | REAL | Off-hours experiment on a COPY, bind mount vs named volume; proposal to the owner if confirmed | M | yes (weekend) |
| T-823 | FastAPI / Starlette upgrade | REAL | fastapi 0.111 -> latest, starlette 0.37 -> >= 1.3.1; guards re-checked; dev lock split; full gate + soak | L | yes (weekend, Sunday latest) |
| T-831 | Paper ledger REPLAY scoring | REAL | After T-830 | M | after T-830 |
| T-857 | Open-burst same-direction ideas | REAL | Pre-registered variants scored in T-831 REPLAY | M | after T-831 |
| T-832 | Paper ledger page (client) | REAL | Codex; after T-830 | M | after T-830 |
| T-833 | Desk Review links to ledger | REAL | Codex; after T-832 | S | after T-832 |
| T-880 | Indicator / data deviations | REAL | Confirmed at least `client/lib/chartIndicators.js` still on main; RSI flat window, early-exit EMA seed, Supertrend cite, etc. | M | yes |
| T-879 | Attribution sweep | REAL | Docs + settings_registry `decided_by`; test_settings_registry | M | yes |
| T-927 | Desk list rebuild < 0.5 s | REAL | Per-row risk-gate annotation; merge with T-866 | M | yes |
| T-937 | Desk phone layout shift 0.109 | REAL | Re-measure first: T-883 (71f55f15) fixed a late-stylesheet shift that may be the same cause; `tests/e2e/cls-check.cjs` already has 390x844 | S | yes |
| T-901 | Mandatory cleanup | REAL | Folders, caches, iron condor done (63b6bd30, e2d9254c); left: dead-code sweep (e.g. chartIndicators.js, risk_budget.your_setting) | S | yes |
| T-912 | One purpose, one component audit | REAL | After the T-911 design | M | after T-911 |
| T-921 | Flaky idea-lifecycle test | REAL | Not reproduced (44 runs); watch-only until the gate shows it again; nothing to build | - | watch |
| T-373 | Option card break-even (Codex, narrowed) | REAL | Confirmed open: the card's "Break-even" (`desk-model.js:1513`) is a hit rate, not premium points + round-trip cost | S | yes |
| T-376 | Console tradebook comparison | REAL | Codex builds the CSV diff tool; owner supplies a real tradebook for acceptance | M | yes (tool) |
| T-934 | Desk wording + long index picker | REAL | Codex; recheck on the rebuilt T-886 Desk with a populated fixture | S | yes |
| T-587 | Pages fit one screen | REAL | Narrow to Trades + Portfolio (Desk T-886, Insight T-895, Dashboard T-552 done); Next.js UI = Codex lane | M | yes |
| T-490 | Broker-login role checks, passcodes | REAL | Needs scoping into tested items (row has no item list) | M | yes (scope first) |
| T-499 | AI answer guard redesign | REAL | Design in `docs/backlog/2026-10-08-aiad-guard-redesign.md`; red-team review | L | yes |
| T-903 | Next.js 15 upgrade | REAL | Codex; planned after Mon 19 Oct session | L | after Monday |
| T-554 | Evening close-price rollover + AI warm-up | REAL | Re-scope to Docker (Ollama on the Windows host); needs a trading evening + next pre-open (Mon 19 / Tue 20 Oct) | S | trading day |
| T-496 | Option liquidity / slippage calibration | REAL | Builds on T-859 slippage data; replay + owner decision | M | replay + owner |
| T-561 | Opening-range breakout research | REAL | Pre-registered replay after T-869 step 2 (same harness); shadow only | M | replay study |
| T-294 | Rule-change candidates (BLOCKED) | REAL | Keep BLOCKED: underlying-first part moved into T-869 step 2, exit part answered by T-858; DTE / ablation / trailing wait for sessions | L | data |
| T-211 | Validate strategy research (BLOCKED) | REAL | Keep BLOCKED: 2 REAL recorded sessions (15-16 Oct) of the 20 needed | L | data |

## Ready-to-run lines

ALREADY-DONE
```
python scripts/tasks.py update T-492 --status "DONE; verified 17 Oct: orchestrator/tests/test_t492_session_time_literals.py on main (889d4343) ratchets every session-time literal outside session_schedule.yaml with a reason; gated"
python scripts/tasks.py update T-588 --status "DONE; verified 17 Oct: mia/tests/test_desk_pick_plain_2026_10_09.js:33 ladder Stop/Now/Trigger/Target 1 and test_t611_step_headlines.js:74 evidence n + expectancy + UNPROVEN, both in the gate (release-gate.sh runs every mia/tests/*.js); ladder refined by T-902"
```

SUPERSEDED
```
python scripts/tasks.py update T-518 --status "SUPERSEDED by the Docker runtime (CURRENT_STATE 16 Oct); verified 17 Oct: AIAD uses Windows-host Ollama (compose AIAD_OLLAMA_URL host.docker.internal:11434), WSL ollama.service inactive, no unit file"
python scripts/tasks.py update T-549 --status "SUPERSEDED by the Docker runtime; verified 17 Oct: WSL/systemd stack retired, Docker Desktop + MarketMind Docker watchdog task (2 min) replace the WSL keep-alive"
python scripts/tasks.py update T-530 --status "SUPERSEDED by T-564 / T-793 / T-841; verified 17 Oct: SQLite off the event loop (T-564), write-lock logging live (T-793 DONE 16 Oct), root-cause experiment is T-841"
python scripts/tasks.py update T-570 --status "SUPERSEDED by T-585 / T-586 / T-566; verified 17 Oct: ETag/304 on main, legacy polls removed (T-585), push events with 15 s poll fallback (T-586), /monitor diet (T-566 -> T-927)"
python scripts/tasks.py update T-592 --status "SUPERSEDED by T-612 / T-846 / T-886; verified 17 Oct: the Desk is stage columns; LAPSED/SKIPPED go to Ended with 'did not happen' (desk-model.js:508,517); a time-ordered single list is no longer the design"
python scripts/tasks.py update T-616 --status "SUPERSEDED by T-886 / T-895 / T-552 and the per-ticket e2e rule (CLAUDE.md); verified 17 Oct: only 00-baseline and 01-inventory exist; later phases ran as their own tickets"
python scripts/tasks.py update T-299 --status "SUPERSEDED by T-908; verified 17 Oct: task DB is the source and BOARD.md is generated (tests/ops/test_t908_board_from_db.py); open-ticket triage 17 Oct did the archive pass"
python scripts/tasks.py update T-305 --status "SUPERSEDED by T-869 step 2 (pre-registered entry candidates, D-18); verified 17 Oct: no RSI-reclaim family in config/ideas.yaml, strategies.yaml or family_basis.yaml"
python scripts/tasks.py update T-347 --status "SUPERSEDED by T-882 / T-874; verified 17 Oct: guardrails.yaml trades_per_day null (removed), personal rules advisory; the 1.5 reward:risk question goes to T-869 / T-294"
python scripts/tasks.py update T-414 --status "SUPERSEDED by T-886 / T-895 / R-108; verified 17 Oct: the 9 Oct canvases (T-393..T-404, no longer in the DB) are replaced by the owner's 16-17 Oct Desk and Insight redesigns"
python scripts/tasks.py update T-486 --status "SUPERSEDED by the Docker runtime; verified 17 Oct: the 12 Oct demo-check was the WSL marketmind demo-check (scripts/demo-readiness.sh); Docker health, watchdog and nightly snapshot replace it"
python scripts/tasks.py update T-505 --status "SUPERSEDED by T-908 / T-904; verified 17 Oct: board_summary no longer exists; DB board and the single-source audit carry the work"
python scripts/tasks.py update T-605 --status "SUPERSEDED by T-869 step 2; verified 17 Oct: 8 underlying-first candidates pre-registered 16 Oct with Holm and a held-out decision rule"
```

STALE-RESET
```
python scripts/tasks.py update T-494 --status "TODO; reset 17 Oct (stale since 10 Oct, no commits); open: Tracker side + migration, user take/link"
python scripts/tasks.py update T-503 --status "TODO; reset 17 Oct (stale since 10 Oct, no commits); open: PortfolioPage.jsx localStorage -> server store once (Codex), news-tagging audit"
python scripts/tasks.py update T-590 --status "TODO; reset 17 Oct (stale since 8 Oct, no commits); code present (desk-v2.js doAck rollback + message), only the server-error rollback e2e is missing"
python scripts/tasks.py update T-820 --status "TODO; reset 17 Oct (stale since 15 Oct, no commits); open: backtests one consistent series or refuse, live recordings labelled never-adjusted, signal-engine warm-up"
python scripts/tasks.py update T-824 --status "TODO; reset 17 Oct (stale since 16 Oct, part 2 live); open: part 1 IV series (confirm from NSE that the bhavcopy has no IV, then DERIVED IV)"
python scripts/tasks.py update T-368 --status "TODO; reset 17 Oct (stale since 13 Oct, no commits); open: frozen inputs, historical rule execution, parity (see T-827, T-831)"
```

OWNER / review (suggested)
```
python scripts/tasks.py update T-757 --status "IN REVIEW; 17 Oct triage: reconciliation tests + broker-risk e2e on main (e384c9e3, b9c69808), gated; needs Claude review vs acceptance, then the owner checks a converted MIS->NRML trade on Trades"
```

## Ranked build list (REAL, safe to build now)

Trading correctness first, then safety, data honesty, UI polish. The 13 active rows (T-859, T-860, T-829, T-830, T-933, T-936,
T-935, T-938, T-442, T-904, T-911, T-869, T-866) carry on as they are; this list is what to pick up next.

1. **T-867** (S) make the gate install pyarrow/duckdb and fail on an unexpected skip: the signal-engine regression tests (T-847 / T-862) never run in the gate today.
2. **T-877** (M) re-cite the F&O ban rule from SEBI CIR/2025/79 + NSE/SURV/71090 and check the gate's MWPL maths against it; verify the 13 unverified class citations.
3. **T-928** (M) the fixed 15-minute opening block: label it (CONVENTION or sourced guard) and replay-test it; no behaviour change before the study.
4. **T-924** (S) remove the last personal-budget wording (dashboard, Desk, coach) and the dead `your_setting`; guard test.
5. **T-367** (L) desk login / write guard per the owner's 9 Oct decision; weekend only.
6. **T-841** (M) SQLite bind-mount vs named-volume stall experiment on a copy; off-hours.
7. **T-823** (L) FastAPI / Starlette security upgrade with full gate + soak; this weekend (Sunday latest) or next.
8. **T-831** (M) paper-ledger REPLAY scoring, as soon as T-830 lands (unblocks T-857, T-832, T-833).
9. **T-880** (M) indicator / data deviations (RSI flat window, EMA seed, Supertrend cite, dead chartIndicators.js).
10. **T-879** (M) attribution sweep in DECISIONS.md and settings_registry.
11. **T-373** (S, Codex) option card break-even in premium points + round-trip cost.
12. **T-927 + T-866** (M) one ticket: /monitor build under 0.5 s (connections per build, per-row annotation).
13. **T-590** (S, after reset) the missing ack-rollback e2e.
14. **T-937** (S) re-measure phone CLS after T-883; fix only if still above 0.1.
15. **T-901** (S) dead-code sweep.
16. **T-490** (M) scope broker-login hardening into tested items, then build.
17. **T-499** (L) AIAD guard redesign.
18. **T-934** (S, Codex), **T-587** (M, Codex: Trades + Portfolio only), **T-376** (M, Codex tool; owner tradebook).

Not safe now: T-554 (needs a trading evening + pre-open), T-921 (watch), T-857 / T-832 / T-833 (after T-830 / T-831),
T-903 (after Monday), T-912 (after T-911), T-496 / T-561 / T-294 / T-211 (replay data or owner decision).
