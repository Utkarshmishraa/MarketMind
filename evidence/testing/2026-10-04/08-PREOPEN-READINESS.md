# MarketMind pre-open recovery — 4 October 2026

Scoped result: technical preparation for Monday 5 October SHADOW observation is ready subject to daily broker login, market-time data verification and starting the recorder. ALERT release is NO-GO until genuine independently reviewed strategy evidence exists. This is not the ten-area committee GO decision.

## Installed fixes

- Orchestrator reads the current atomic Athena credential file across quotes, analysis, historical charts and replay. Persisted credentials override stale startup state; disconnect cannot resurrect the old pair. Health reports credential presence as configured, not connected.
- Embedded Orchestrator has one Athena page identity and a compact workspace control bar. Visible provider label is Insight, retaining upstream provenance.
- Hidden charts fit when revealed. Related timeframe failures no longer discard successful sibling charts. Failed/empty replay clears old results. Chart locale is explicitly en-IN to avoid blank canvases caused by en-US@posix.
- Operations separates SHADOW observation from alert release without bypassing any financial gate.
- Insight option consumer now calls the published symbol route and reads strikes/openInterest/totalTradedVolume. It rejects wrong/duplicate ATM, conflicting nested strike/expiry, closed/unverified/untimed/stale/future responses and invalid numeric metrics; zero values are preserved. The previous first-strike substitution is removed. Unavailable evidence is retained in analysis.
- Monday checklist replaces obsolete Windows stack and manual-token-copy steps with installed WSL Settings reconnect and actual candle/quote checks.

## Objective verification

| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |
|---|---|---|---|---|---|
| 01 | Saved session validity | Broker accepts current session | Profile, quote and historical GET each HTTP 200; no tokens/account bodies printed | PASS | probe_saved_session.py |
| 02 | Reconnect/disconnect consumers | Current pair used without restart; no stale fallback | Fake-session regression tests cover provider, pipeline, replay and chart gateway | PASS | orchestrator/tests/test_credential_refresh.py |
| 03 | Backend regression | Risk, release, approvals and consumer tests pass | Full suite 200 passed before final expiry-identifier fix; final affected Insight suite 23 passed after it. These counts overlap and are not summed | PASS | WSL pytest runs, exit 0 |
| 04 | Chart lifecycle regression | Visible fitting, independent frames, empty replay, valid locale | Four Node VM tests pass | PASS | mia/tests/test_orchestrator_chart_ui.js |
| 05 | Existing integration checks | Orchestrator/Insight desktop and mobile render without unavailable endpoints | 4/4 passed after credential installation | PASS | playwright-after-fix |
| 06 | Populated contract UI | All four default frames render with indicators | Real listed ATM NIFTY CE: 5m/15m/1h/day; desktop/mobile each four closed-candle status cards; no page errors | PASS | chart-workspaces.json; desktop/mobile-market-contracts.png; final harness exit 0 |
| 07 | Replay UI | Real session chart and timeframe switch | 1 Oct 75 candles; download enabled, 15m selector works; desktop/mobile no page errors | PASS | desktop/mobile-replay.png |
| 08 | Windows localhost identity | Updated header reachable across WSL boundary | In-app Windows browser renders compact Orchestrator header and SHADOW. Browser action bridge could not click controls; interactive chart checks used WSL Playwright | PASS (header only) | Windows preview in current visualization directory; charts not independently interacted with in Windows |
| 09 | Core services | Seven health checks pass | Athena, Orchestrator, Tracker, Dashboard, AIAD API, AIAD Web, Ollama pass after final restart | PASS | marketmind health |
| 10 | Independent live provider agreement | Fresh genuinely independent source evidence | Sunday: Zerodha STALE and Insight DELAYED; index data source NSE_LIVE does not establish FYERS backing | BLOCKED | Runtime provider labels, source review |
| 11 | Live option evidence | Real source time and dated contract | Published Insight chain HTTP 200, 41 rows, source MARKET_CLOSED, missing timestamp, symbolic CURRENT expiry; safely rejected | BLOCKED | probe_saved_session.py and strict metric tests |
| 12 | ALERT strategy approval | Independently reviewed historical option outcomes, costs, no-lookahead and matching configuration | STRATEGY_VALIDATION_REPORT_MISSING | BLOCKED | Operations release response |
| 13 | Recorder active for Monday | Real session recorded from pre-open | No recorder process active on Sunday; Monday start command supplied in checklist | BLOCKED until started | docs/MONDAY_LIVE_CHECKLIST.md |

The chart harness observes one HTTP 422 from automatic replay selection of the 2 Oct holiday before the page tries the previous session. Explicit 1 Oct replay succeeds. The 422 is retained in the evidence rather than hidden. Early populated QA exposed RangeError; the final run has no page errors. Broad tests do not establish strategy performance, all symbols/options, or full financial acceptance.

## Actual Project Insight usage

Configured integration talks to the existing remote Insight API, not its local static :4173 frontend. The local frontend returning 404 for /api endpoints is expected. Read-only schema inspection confirmed:

- /api/market/indices: 200, four index rows plus VIX/breadth; consumed by Athena dashboard proxy and NIFTY provider comparison. Current upstream source NSE_LIVE.
- /api/market/option-chain/NIFTY: published working chain route; optional risk OI/volume consumer repaired. Current closed/untimed response is not live evidence.
- /api/option-chart/candles/{symbol} and /api/option-chart/active-strikes/{symbol}: available in upstream schema but not used by Orchestrator. Orchestrator chart/replay candles remain Kite-backed. No arbitrary fallback or modification of Insight introduced.

The canonical internal FYERS provider key is legacy; it is not proof that Insight's NSE_LIVE data is FYERS-backed or independent of the Kite data. Provider independence needs actual upstream evidence before financial acceptance.

## Monday execution

1. After 06:00 IST, reconnect through MIA Settings. Kite daily expiration: https://www.kite.trade/docs/connect/v3/user/.
2. Before 09:10, run marketmind health; confirm SHADOW, forwarding OFF, TEST/replay data separate; verify candles and proper provider statuses.
3. Before 09:15, start the existing recorder from /opt/mia: `.venv/bin/python -m replay_lab.tools.live_session_recorder --date 2026-10-05 --stop 15:35`.
4. At 09:15–09:30 verify genuine fresh exchange timestamps, independent provider provenance/agreement, exact option expiry/strike/premium/spread and current plan/risk. WAIT/NO_TRADE is the correct outcome when evidence fails.
5. After close, archive minute bars and compare recorded outcomes/replay. This evidence supports later review; a single session does not manufacture the missing strategy validation.

NSE 2026 holiday source: https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf. Sunday 4 Oct is not a normal market session; the planned observation date is Monday 5 Oct.

## Scope, review and rollback

T-074/T-075/T-076/T-077 recorded in the MIA tracker; user-scoped bundled-checkout takeover, no branch switch. Independent Codex review approved after stale-readiness and nested option-identifier corrections; named Claude acceptance remains pending, so tasks remain IN REVIEW rather than DONE.

Installed only reviewed Orchestrator files and the checklist. Backups retained under /var/backups/marketmind/orchestrator-20261004-054234, chart-locale-20261004-054719 and insight-consumer-20261004-055148. One service restarted: mia-orchestrator. Local runtime/checkout changes are uncommitted; a future marketmind update must not overwrite them before reviewed integration. No broker orders, trade approvals, forwarding changes or notifications performed. Project Insight source remains untouched. git diff --check passes.
