# Roadmap (7 Oct 2026). Ticket details in `docs/BOARD.md`

## Immediate (next release window, 15:45–20:00 IST)
- **User UI list of 7 Oct:**
  - one page name only, both in the shell and inside the embedded Orchestrator desk
  - compact dashboard heatmap (25–30% height)
  - Settings text in label/value rows
  - Session control toggles, only where safe endpoints exist
  - mount the ManualTradeJournal on Personal trades
  - native Market Insight page that keeps every original detail
- **Kite symbol parser and plain label;** copy must work on plain-HTTP pages (clipboard fallback).
- **Tailscale access in WSL mirrored mode:** same topology as the LAN fix.
- **T-375 defects F1–F12:** fix them in the gates, since they fail open on invalid numbers.
- **Verify the expiry-holiday rule** against the NSE primary source.
- **Re-run `backtest_run`** after the costs change.

## Short term (this month)
- **T-368:** embargoed chronological backtest split; honest evidence line; point-in-time option catalogue for
  replay. The partial work is in stash `bb166d72be86`.
- **T-376:** personal trade tracking audit (charges oracle, FIFO vs average, Console reconciliation).
- **T-353:** personal analytics page, including MCP KPIs.
- **Option outcome tracking aligned with the intraday rule:** exit labels at the 15:15 / same-session exit (B-001).
- **T-378 (proposed):** NSE F&O bhavcopy download to calibrate modelled option premiums against real daily settle
  prices. Then re-run the index-options test (`docs/audit/2026-10/W6-index-options-10y.md`).
- **Recorder:** collect index-option minute bars and bid/ask for 60–120 sessions for a proper index-option test.
- **Remaining audit P1/P2 items:** T-363 wording leftovers, T-367 security (local API token for mutating routes,
  AIAD protected paths), T-373 options mechanics, T-370 dead code.
- **Update script:** add `safe.directory` automatically for the second Windows user.

## Later
- **AI migration phases 2–5** (`AI_MIGRATION_PLAN.md`): MIA explanations via AIAD, knowledge/RAG in AIAD, MIA
  chat removed.
- **Personal model:** trained on the user's trades and on reference-app alerts. Only after enough labelled
  sessions and a promotion gate with the user's approval.
- **Provider-neutral data layer** before or after the Kite renewal (T-150).
- **Futures VWAP** for index context (D-002 follow-up).
- **Reusable UI component refactor** (user backlog, 6 Oct).

## Explicitly deferred (do not start without the user)
- Device approval with pairing codes for remote devices (T-381 phase 2).
- HTTPS for remote write access (read-only until then).
- Telegram forwarding, which needs the user's explicit enable.
- Any live-trading-mode change away from SHADOW, and signal-engine forwarding.
- Paid data vendors or paid tunnels.
