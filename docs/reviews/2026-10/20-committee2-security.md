# Security Review — Committee Round 2
**Diff:** `d272289..118bcff` (branch `product-review-2026-10` / HEAD `118bcff`)
**Date:** 2026-10-06
**Reviewer:** Claude Sonnet 4.6 (independent, read-only)
**Verdict:** APPROVED WITH NOTES

---

## Safety checklist results

| Check | Result |
|---|---|
| No `place_order` / `modify_order` / `cancel_order` anywhere in diff | PASS — zero hits in all .py/.js/.ps1 files |
| No hardcoded credentials, API keys, or tokens | PASS — credentials come from `load_settings()` / env vars only |
| Live data does not flow into demo/mock/replay paths | PASS |
| Orchestrator does not import Athena Python packages | PASS |
| Dashboard JS does not call broker APIs | PASS — new JS (alerts-fx, coach, plan-panel) uses textContent only, polls existing endpoints |
| Telegram/Notifier does not make trading decisions | PASS — not touched in this diff |
| No auto-approval from observed/replay signals | PASS — `observed_signals.py` LABEL is "UNPROVEN · observe-only · not approvable"; no approve route |

---

## Findings

### [MINOR] `mia/orchestrator/ideas/liquidity.py:72–78` — SSRF via unvalidated `INSIGHT_OPTION_BASE_URL`

`_base()` reads `INSIGHT_OPTION_BASE_URL` from the environment with no enforcement that it resolves to loopback:

```python
def _base() -> str:
    return (os.getenv("INSIGHT_OPTION_BASE_URL") or "http://127.0.0.1:8004").rstrip("/")
```

If an operator (or a compromised `.env`) sets this to an external URL, the Orchestrator will make outbound GET requests to that URL on every option-chain fetch. No credentials are forwarded in these requests (the module explicitly holds none), and an attacker-controlled chain response can only produce a `NO_QUOTE` verdict (which blocks approvals), so financial impact is bounded. However the information-exfiltration surface (symbol names, expiry dates, request timing) is real.

Same pattern applies to `SIGNAL_ENGINE_URL` in `mia/orchestrator/premarket_plan_router.py` (engine_base lambda, line ~38) and `mia/orchestrator/observed_signals.py:230`.

**Suggested fix:** Validate that the configured host resolves to `127.0.0.1`/`::1` or `localhost` at startup (a one-line `urlparse` check), and reject other values with a loud error.

---

### [MINOR] `scripts/Update-MarketMind.ps1:23–31` — `git checkout main` without stashing uncommitted changes

When the current branch has no remote tracking branch (e.g., a local feature branch), the script switches to `main` without first checking for an unclean working tree:

```powershell
cmd /c "git -C `"$root`" checkout main >nul 2>&1"
if ($LASTEXITCODE -ne 0) { ... Done 1 }
```

A `git checkout` in PowerShell with no conflicts will silently carry unstaged modifications to the new branch. The failure path only fires on merge conflicts. Work in progress that is tracked but un-staged could be associated with `main` rather than the original branch.

**Suggested fix:** Run `git status --porcelain` before checkout and warn (or abort) if the tree is dirty. In this specific scenario (a prod machine on a review branch), the tree should always be clean, but the check makes the assumption explicit.

---

### [MINOR] `scripts/Update-MarketMind.ps1:49–57` — `main-backup-*` branches accumulate without cleanup

The `git branch -f main refs/remotes/origin/main` step creates a `main-backup-YYYYMMDD-HHmm` ref each time local `main` diverges. On a long-running machine that updates frequently these accumulate without bound. Not a security issue; operational housekeeping only.

**Suggested fix:** Prune backup branches older than 30 days, or keep only the last 3.

---

### [MINOR] `scripts/Set-RemoteAccess.ps1:90` — Windows Firewall rule uses `Profile = 'Any'`

The new firewall rule restricts `RemoteAddress` to `100.64.0.0/10` (Tailscale CGNAT) but sets `Profile = 'Any'`. In a corporate/domain environment where `100.64.0.0/10` is legitimately routed (CGNAT, some VPN providers), traffic from that range would be allowed on all network profiles. The port-proxy only listens on the actual Tailscale interface IP (not `0.0.0.0`), which limits this to near-zero practical risk, but `Profile = @('Private', 'Domain')` would be more conservative.

**Verified:** `Get-FirewallParams` sets `LocalAddress = $Address` (the tailnet IP), not `Any`, so the Windows kernel filter is doubly restricted.

---

### [NOTE] `mia/orchestrator/alert_acks_router.py` — POST endpoints have no authentication

`POST /api/orchestrator/alerts/ack` and `POST /api/orchestrator/alerts/snooze` accept unauthenticated requests from any caller that can reach `:8001`. These endpoints only update display bookkeeping (they do not touch decisions, alerts or orders), so the impact of a spurious POST is a suppressed notification badge. Consistent with the existing Orchestrator API design (no auth on any dashboard endpoint). Acceptable for a local-only service.

---

### [NOTE] `mia/market_events/sources.py` — no response size cap on `response.content`

`PoliteHttp.get()` stores the full response body (`paths[0].write_bytes(response.content)`) without checking Content-Length or body size. For NSE CSV/JSON endpoints this is bounded in practice (< 200 KB), but a misbehaving proxy or a BGP-hijacked response could return a very large payload. The `request_timeout` of 12 s (default) limits exposure. No change from the previous code; not introduced in this diff.

---

### [NOTE] `mia/orchestrator/dashboard/alerts-fx.js`, `coach.js`, `plan-panel.js` — localStorage contents

New files store the following in `localStorage`/`sessionStorage`:

| Key | Content | Sensitive? |
|---|---|---|
| `mia-fx-prefs` | `{muted, volume}` | No |
| `mia-fx-fired` | array of event IDs | No |
| `mia-fx-acked` | array of event IDs | No |
| `mia.tour.done` | boolean | No |
| `alert-acks` | array of alert IDs | No |

No broker tokens, session secrets or financial amounts. Compliant with the "no sensitive data in localStorage" rule.

---

### [NOTE] `mia/replay_lab/tools/vix_history.py:170–172` — credentials never logged

Auth headers are constructed from `settings.zerodha_api_key` and `settings.zerodha_access_token` and passed only as an HTTP header to `api.kite.trade`. The `print()` on line 190 outputs only counts and gap dates. No credentials in error paths or logs. PASS.

---

### [NOTE] `mia/market_events/sources.py:93–96` — `Retry-After` honoured but bounded

A large `Retry-After` header from NSE (e.g. 86 400 s) would be caught by the `max_total` budget check before the sleep call:

```python
if (self.monotonic() - started) + delay > self.max_total:
    break
```

No DoS via server-sent sleep directive.

---

## Service boundary check

| Boundary | Status |
|---|---|
| Orchestrator does not import Athena packages | PASS — `observed_signals.py` explicitly copies the T-300 evaluate function rather than importing it |
| Liquidity module does not call Kite directly | PASS — removed in this diff; now calls Insight loopback only |
| No order endpoints in new routers | PASS |
| Project Insight not modified | PASS — consumed read-only via HTTP |
| Trade Tracker not touched | N/A |

---

## Overall verdict

**APPROVED WITH NOTES**

No blockers. The three MINOR items (SSRF via unvalidated loopback env vars, missing dirty-tree check before branch switch, firewall profile breadth) each have narrow or negligible real-world impact in this deployment model but are worth addressing in the next pass. The NOTE items are informational and require no immediate action.
