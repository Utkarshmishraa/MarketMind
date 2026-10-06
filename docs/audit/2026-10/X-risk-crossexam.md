# X-risk: risk reviewer cross-examination (final adversarial convergence round, 6 Oct 2026)

Reviewer: X-risk (independent; wrote no earlier report). Scope: C4, C8, C9, C10 and the D-006 plan.
Repo D:\Projects\MarketMind, branch product-review-2026-10, HEAD 93f2df0 (= c2a4309 + WIP; the WIP commit changes
only the R-004 files and dashboard UI among the files examined here: `git diff --stat c2a4309 HEAD`). Read-only on
production code; tools under `tools/X-risk/` (in-process TestClient on temp SQLite, no ports, no Kite, fake creds).

## 0 Scope and method
For each conclusion: "what evidence would prove this wrong?", then I looked for that evidence with my own scripts
(not re-runs of I/Q/R tools):
- `tools/X-risk/x1_gate_crossexam.py` (+ `x1.out.txt`): the REAL Trade Tracker app wired into the REAL Orchestrator
  approve endpoint (the Orchestrator's Tracker read is redirected to the in-process Tracker, so the gate sees exactly
  what production `risk_day` computes), with a positive control.
- `tools/X-risk/x2_mcp_allowlist_fuzz.py` (+ `x2.out.txt`): 45 URL tricks against the R-004 fix, at save time, at call
  time, httpx's own parse, and a real `call_tool()` through the module's `_TRANSPORT` seam recording where the
  `Authorization` header goes.
- `tools/X-risk/x3_browser_forgery.py` (+ `x3.out.txt`): header sets a browser actually sends (cross-site form,
  `Origin: null`, DNS rebinding, allowed sibling origin) against Tracker and Orchestrator mutating routes.

## 1 REFERENCE EXPECTATIONS
- A safety gate that cannot evaluate an input must refuse (fail closed) or require an explicit recorded override
  (NIST SP 800-53 SI-17 fail-safe procedures; OWASP "fail securely" principle). UNVERIFIED URL check skipped: standard
  principle.
- A daily loss limit must be computed from the account's actual realised (ideally also open) P&L for the IST day;
  an empty source must read UNKNOWN, not 0 (circuit-breaker logic; Zerodha Kite exposes positions `pnl/realised`
  per day, kite.trade/docs/connect/v3/portfolio, UNVERIFIED this session).
- "No LLM output reaches trading state": no code path where model text/JSON is parsed into a value that changes an
  idea, a verdict, routing, approval, a limit, a level, or config, directly or via an automated actor.
- Browser-origin forgery: per the Fetch standard browsers send `Origin` on every non-GET/HEAD request (fetch.spec.whatwg.org
  "append a request Origin header"); `Sec-Fetch-Site` is sent by Chromium/Firefox/Safari (current). DNS rebinding is
  defeated only by a Host allowlist (or auth), not by CORS.
- Credential egress allowlist: compare the parsed host exactly (no suffix/prefix match), refuse userinfo, IP
  literals, non-https, non-default ports, and redirects; validate at use time, not only at save time; and validate
  with the same parser the HTTP client uses (parser-differential, Orange Tsai, Black Hat 2017).

## 2 What I inspected
`orchestrator/ideas/router.py` (annotate_gate 378-458, approve 501-583), `ideas/risk_gate.py` (all),
`config/risk.yaml`, `config/ideas.yaml` notifications, `config/picks.yaml`, `trade_tracker/storage.py:187-234`,
`trade_tracker/api.py`, `trade_tracker/personal_trades.py`, `orchestrator/risk.py` (RiskEngine), `risk_budget.py`,
`premarket_plan.py`, `levels.py`, `option_guide.py`, dashboard JS consumers; `aiad_validation.py`, `aiad_text.py`,
`engine.py:385-392`, `ideas/store.py:384-387`, `api.py:1304`, `replay_lab/tools/session_review.py`, AIAD
`intelligence/connectors/mia.py`, `core/apply.py`, `tools/runner.py`, AIAD web (no HTML sinks);
`market_observability/web_guard.py`, `orchestrator/security_guards.py`, Athena client `middleware.js`,
`lib/web-access.mjs`, `scripts/lan-gateway.mjs`, `scripts/Set-PhoneAccess.ps1`, `Set-RemoteAccess.ps1`, systemd units;
`broker_config_service.py`, `mcp_sse_client.py`, `holdings_sync_service.py`, `candle_sync.py`.
UNVERIFIED: the live 5070 Ti `risk.yaml`/DBs (not reachable; a local edit of risk.yaml there cannot be excluded),
the real WSL network mode (mirrored vs NAT), real browsers (x3 replays headers; it does not drive a browser).

## 3 Verdicts

### C4 Gates: AGREE WITH CORRECTION
Tried to disprove: (a) maybe UNAVAILABLE is refused somewhere downstream; (b) maybe some config/env makes the Tracker
read personal trades; (c) maybe the limit works and only lacks data.
- I-001/Q-001 CONFIRMED independently (x1): approve returns **200 APPROVED** with no override for X2 Tracker down
  (gate UNAVAILABLE), X3 SBIN option with ban list not loaded (fo_ban UNAVAILABLE), X5 event time missing (time,
  trade-count, cooldown, opening-window all UNAVAILABLE). Only `verdict == "BLOCK"` is refused (router.py:554).
- NEW detail (X4, extends Q-011): a malformed `contract` (string) makes annotate_gate raise before the quote fetch,
  so `item["liquidity"]` is absent, `liquidity.block_reason(None)` returns None, and the card is **approved with
  Insight down (no live quote at all)**; the link creation then fails (`link_create_failed AttributeError`) but the
  approval stands. The "no approval without a live quote" rule is therefore fail-open on any exception.
- I-002/Q-004 CONFIRMED, with a correction to the wording "never binds": positive control P1 shows the mechanism
  DOES bind when `tracked_setups` has the loss (risk-day Rs 2,600 -> BLOCK, 409). X1: the user's own losses
  (Rs 2,600 paper trade + Rs 2,600 closed `personal_positions` row) leave risk-day at **Rs 0**, gate **PASS**, text
  "realised loss Rs 0, Trade Tracker", approve **200**. So: the limit never binds on any real or approved trade
  (no production writer of tracked_setups: only `POST /api/trades` from the unreachable E1 ALERT hand-off,
  api.py:238), but it can be made to bind or be reset by an unauthenticated local `POST /api/trades` (R-002).
- Config switch search: `daily_loss_source` accepts only TRACKER | IDEAS (router.py:386-438); risk.yaml path is
  fixed (`orchestrator/risk.py:18`, no env override); `TRACKER_DB_PATH` only moves the file; settings registry is
  display-only. No configuration makes risk-day read personal tables. The 5070 Ti could only differ by a local
  risk.yaml edit (`daily_loss_source.live: IDEAS` would count MIA's own idea exits, still not the user's trades).
- Premium chase (B-004/I-004): confirmed nothing writes `context["quote"]` (grep), and `premium_chase`,
  `bid_ask_spread`, `option_volume`, `option_oi` are in `advisory_checks` (risk.yaml:87), so they can never block.
  Q-002: the quote fetched by `liquidity.option_quote` is used only for liquidity, never compared with stop/T2.

### C8 No LLM output reaches trading state: AGREE WITH CORRECTION
Tried to disprove by finding any consumer of AIAD results or `ai_validations` that writes trading state.
- Python: `aiad_validation.submit` is called after the decision/idea is saved (engine.py:389-392, store.py:384-387);
  `ai_validations` is read only by `GET /api/orchestrator/ai-validations` (api.py:1304) and `session_review.py`
  (report). JS: the only AI text is the review narrative rendered via `el()`/textContent (ideas-view.js:864); no JS
  reads an AI status to change a button, verdict or route. AIAD's MIA connector is GET-only (`_get`, connectors/mia.py:75);
  AIAD POSTs only to Ollama. Athena no longer calls an LLM (AI moved to AIAD). No automatic path found.
- Correction 1 (human-mediated path): AIAD's dev assistant can apply an LLM-proposed patch on a human click
  (O-008); its PathScope excludes only secrets (`tools/runner.py:36-48`), so if MIA is an attached repository a model
  can propose edits to `mia/config/risk.yaml` or gate code. Not automatic, but "AI explains only" is not literally
  true; risk.yaml and `orchestrator/**` should be excluded from AIAD apply.
- Correction 2: `http://127.0.0.1:3100` (AIAD web) is in MIA's allowed Origins (web_guard.py DEFAULT_PORTS), so
  script running in the AIAD UI origin can POST approvals (x3 case F: 200). I found no HTML injection sink in
  aiad/apps/web, so this is latent, not exploitable today.

### C9 Security: AGREE WITH CORRECTION
- R-004 fix HOLDS (x2): 45 tricks, **0 credential leaks**. Refused: trailing dot, `mcp.kite.trade.evil.com`,
  `evil.mcp.kite.trade`, userinfo both ways, `%40`, `#@`/`?@` before the host, backslashes, tab/newline, IPv4/IPv6
  literals, decimal/hex IPs, localhost, `[host]`, http, wss, port 8443, Cyrillic homoglyph, ideographic/fullwidth
  dots. Accepted ones all reach `mcp.kite.trade:443` only (upper case, `:0443`, Kelvin-sign K which both parsers fold
  to `k`, `#@evil` / `?x=@evil` after the host). Redirects off; the server-sent message endpoint is re-checked
  (`@evil.com/m`, `.evil.com/m` refused; `//evil.com/m` stays on mcp.kite.trade). Residual LOW: a plain name with
  dots (`evil.com`) is accepted at save and routed to the legacy `mcp call <name>` subprocess (holdings_sync_service.py:79-84),
  which has no allowlist and inherits the environment; the installed `mcp` 1.30 CLI has no `call` command, so it is
  inert today. `is_sse_url` is case-sensitive, so `HTTPS://...` also goes to that subprocess path.
- R-001/R-002 from a BROWSER: not forgeable by a normal web page (x3): cross-site form POST, `Origin: null`, DNS
  rebinding POST (browser sends `Origin: http://attacker:port`) all 403 on Tracker and Orchestrator. Forgeable by:
  any local non-browser process (200, as R found), a page from an allowed sibling origin (3000/3100/8000-8003),
  and a rebinding page in a browser that omits Origin on same-origin POST (case E: 200; modern browsers send it).
  NEW (MEDIUM, confidentiality): with `MIA_HOST_GUARD` off, DNS rebinding **reads** every GET (x3 G: inbox,
  tracker risk-day 200; by the same guard personal positions and Athena portfolio). Phone/Tailscale: services bind
  127.0.0.1 (systemd units); remote traffic enters only via the gateway (3001), which enforces Host allowlist,
  login with an HttpOnly SameSite=Strict cookie, Origin check, read-only over plain HTTP; `tailscale serve` targets
  the gateway (Set-RemoteAccess.ps1:96). I found no remote path to R-001/R-002 without a session. UNVERIFIED: WSL
  mirrored networking exposure.
- Link to D-006: R-001 can POST an empty ban list marked `source: NSE` (x3 A: `set 0`), which makes the list
  "loaded" and every stock "not banned": a fail-closed ban gate is defeated by forgery unless mutating routes are
  authenticated.

### C10 Observability: AGREE
Looked for a commit stamp anywhere persisted: only `build_info` on `/status` and `/version` (api.py:794); the
settings snapshots store config hashes only (settings_overview.py:226-241); `decision_snapshot` stores the risk.yaml
hash but no code version (router.py:586-597); signals carry the hand-set `ENGINE_VERSION = "T-240.1"` (P-001 already
says so). Not disproved.

## 4 D-006 plan review (remove personal limits as gates; alert-quality gates fail CLOSED)

### Remove as gates (personal)
`per_trade_risk`, `daily_loss_remaining`, `trades_per_day`, `cooldown_after_stop` (idea gate); RiskEngine E1
`MAX_TRADES_PER_DAY_REACHED`, `MAX_CONSECUTIVE_LOSSES_REACHED`, `MAX_DAILY_LOSS_REACHED`, `COOLDOWN_ACTIVE`,
`DAILY_RISK_STATE_UNAVAILABLE`, `DAILY_LOSS_LIMIT_UNCONFIGURED`, the rupee per-trade check (risk.py:247-288, 364-430);
`picks.yaml board.max_triggered_per_day` (the user's "at most 5 trades a day"; it labels evidence CAP_REACHED).

### Keep, and flip to fail-closed
| Gate | Today | Flip needed |
|---|---|---|
| Live quote / liquidity (spread, volume, OI, age) | blocks only when annotate reaches it; exception -> no quote needed (X4); equity has no quote (Q-012); future timestamp OK (I-008) | missing `liquidity` on an OPTION entry -> 409; equity needs a live price; negative age -> STALE |
| Quote vs card (stop already breached, T2 reached, premium chase) | never compared (Q-002, B-004) | put the approval quote in `context["quote"]`, remove these from `advisory_checks`, refuse on FAIL or UNAVAILABLE |
| Valid levels (INVALID_LEVELS, R:R) | INVALID_LEVELS skipped when annotate raises; R:R passes by construction (I-011) | annotate failure -> blocking verdict; keep R:R as a sanity check only |
| F&O ban | UNAVAILABLE approvable (X3); engine gateway treats unloaded as not banned (I-009) | UNAVAILABLE -> 409; same rule in the gateway; authenticate `POST ban-list` (R-001) |
| Session time (last entry, opening window, lapse) | judged at EVENT time (I-004b); missing time approvable (X5) | judge at approval time; missing time -> 409 |
| risk.yaml unreadable | no gate, no liquidity (Q-003) | refuse approvals |
| Signal gateway data quality, OHLC, failed conditions, duplicates (Q-005/Q-006) | accepted | refuse |
| APPROACHING notices (I-003) | approvable with N/A | not approvable |

### What breaks when the limits stop gating (dependencies found)
1. ORDER OF CHANGES: deleting the `trading.*` keys while the check names stay in `idea_gate.checks.OPTION`
   makes each check `_missing` -> UNAVAILABLE (non-advisory) -> every option card UNAVAILABLE; once I-001 is fixed
   (UNAVAILABLE -> block) **every card would be blocked**. Remove the names from `checks` (or move to
   `non_blocking_checks`) first.
2. RiskEngine silent defaults: `trading.get("max_trades_per_day", 2)`, `max_consecutive_losses` default 2,
   `cooldown_after_stop_minutes` default 30 (risk.py:247-277). Deleting the keys re-imposes STRICTER limits (2 trades)
   on E1; deleting `max_daily_loss_rupees` adds `DAILY_LOSS_LIMIT_UNCONFIGURED` (a block). Remove the code, not the keys.
3. Displays fed by the same keys: risk-today meter (dashboard.js:613-617 trades_taken/max), ideas-view.js:1226,
   coach.js:42-43 stop_risk "warn", premarket_plan.py:108-133 ("trades allowed", "pause after N stops"),
   option_guide.py:196-197, levels.py:141-162, risk_budget.py:79-83 (effective budget = min(1R, cap): removing the cap
   changes the shown sizing), personal_trades `entries_label` and `PERSONAL_DAILY_LIMIT_ALERT` (default ON today;
   D-006 says advisory guardrails default OFF), backtest_gate `max_drawdown_rupees: 7500` whose rationale is "3 x daily
   loss" (keep the value, restate the rationale).
4. Cooldown and consecutive losses: E1 reads them from the Tracker (always 0 today, so removal changes nothing in
   practice). Re-entry after a stop stays controlled by strategy rules (`ideas.yaml max_ideas_per_side: 2`, fresh
   session extreme): keep those, they are strategy, not personal.
5. Alert load: `ideas.yaml notifications` (options_per_session 3, staged 4/6, equity 5 per side) is first-come within
   the session and is now the only volume cap; it is alert-load control, not a personal limit, but it selects by
   arrival time, not quality. `count_only_notified` only matters for the removed checks.
6. Tests asserting BLOCK for daily loss / trades / cooldown must be rewritten to assert the advisory output, not deleted.
7. Positive side effect: R-002 forged tracker setups can no longer block or unblock approvals once risk-day is not a gate.

## 5 Findings (new or corrected in this round)
X-R-001 | X-risk | approval / liquidity | HIGH | Any exception in annotate_gate before the quote fetch removes the
live-quote requirement: malformed `contract` + Insight down -> 200 APPROVED. | router.py:396-451, 545-547,
liquidity.py:180-184 | fail closed on own errors | x1 X4 | run x1 | approval of a card nobody priced | approval inbox,
links | CONF high | treat missing `liquidity` on OPTION entry as 409 | - | none | x1 X4 -> 409 | VERIFIED.
X-R-002 | X-risk | risk-day semantics | CORRECTION to I-002/Q-004 | the limit binds when tracked_setups has the
loss (P1 409); it never sees real trades (X1 PASS/200). | storage.py:187-233 | - | x1 P1/X1 | VERIFIED.
X-R-003 | X-risk | web guard | MEDIUM | DNS rebinding can read every GET API (host guard off by default); forged
POST needs a non-browser process, an allowed sibling origin, or a browser that omits Origin. | web_guard.py:97-110,
security_guards.py:6 | Host allowlist on | x3 G, E, F | turn MIA_HOST_GUARD on after the live check; drop 3100 from
default allowed origins unless needed | VERIFIED (headers replay).
X-R-004 | X-risk | AIAD apply scope | MEDIUM | AIAD can apply model-proposed edits to MIA risk config/code on a human
click; exclusions cover secrets only. | aiad tools/runner.py:36-48, core/apply.py | trading config outside AI write
scope | code read | exclude `mia/config/**`, `orchestrator/**` from AIAD apply | OPEN.
X-R-005 | X-risk | R-004 residual | LOW | plain names with dots and `HTTPS://` (upper case) route to the legacy
`mcp call` subprocess with the inherited environment and no allowlist; inert with mcp 1.30 CLI. |
holdings_sync_service.py:69-90, mcp_sse_client.py:43-45 | x2 | make `is_sse_url` case-insensitive; drop the legacy
path or pass an empty env | VERIFIED (inert).
X-R-006 | X-risk | D-006 migration | HIGH (process) | removing `trading.*` keys before removing checks blocks every
card (after I-001 fix) and re-imposes E1 defaults of 2 trades. | risk_gate.py:81-82,151-152; risk.py:247-277 |
code read | change code first, keys last; tests for both | OPEN.

## 6 Component trust table
| component | purpose | file | reference | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Approve endpoint gate routing | refuse unsafe approvals | ideas/router.py:501-583 | fail closed | x1 X2-X5 200 | x1 | - | UNAVAILABLE and exceptions approvable | HIGH | T4 (verified defective) | fail closed |
| Tracker risk-day | day loss/trades | trade_tracker/storage.py:187 | real P&L | x1 P1 binds, X1 0 | x1 | - | never sees real trades | HIGH | T4 (verified defective) | remove as gate (D-006) |
| R-004 allowlist | credential egress | broker_config_service.py, mcp_sse_client.py | exact host, https, no redirects | x2 0 leaks / 45 | x2 | - | legacy subprocess path | LOW | T4 | close legacy path |
| Web cross-site guard | browser forgery | market_observability/web_guard.py | Origin + Host | x3 | x3 | - | rebinding reads; local callers | MEDIUM | T4 | host guard + auth |
| Phone/Tailscale gateway | remote access | client/middleware.js, lib/web-access.mjs | auth + Host + SameSite | code read | not run | - | WSL mirrored mode (unverified) | LOW | T2 | verify live |
| AI isolation | AI explains only | aiad_validation.py, AIAD connectors | no write path | grep + read | - | - | human-click patch apply | MEDIUM | T2 | exclude trading paths |
| Decision versioning | reproducibility | P-001 files | commit per record | grep | - | - | none stored | HIGH | T2 | stamp commit |
