# Current state — 7 Oct 2026, ~05:00 IST (update this file at the end of every working session)

## Branch and builds
- **Branch:** `product-review-2026-10`. `develop`, `main` and the branch are all at `5b3d17e` on GitHub, and the
  gate passed.
- **Live machine:** it last reported `8887192` deployed, with GO on the morning check. The user is updating to
  `5b3d17e`.
- **Parked work:** git stash `bb166d72be86`, "T-368-partial + unfinished T-372/T-375 tests". It holds the
  embargoed backtest split (T-368). Its two test files have since been restored and committed. Resume with
  `git stash apply bb166d72be86` on the dev machine. The stash is local only: see `MIGRATION_CHECKLIST.md`.
- **Uncommitted:** `mia/athena/app/client/app/orchestrator/page.jsx` holds a partial edit (embed flag) from an
  agent that hit its usage limit. Review it or discard it.

## Works (verified by tests and the user on the live machine)
- **Deploy:** WSL/systemd stack, `marketmind update` with verify and rollback, watchdog, morning go/no-go, the
  nightly batch chain (11 jobs green on 6 Oct) and the evening session bundle.
- **Core flows:** Kite login on the live machine, the Orchestrator desk (SHADOW mode) and the approval inbox.
  Personal trades are captured from fills: on 6 Oct the user thanked us for the trade capture.
- **LAN access:** read-only LAN access from other devices at `http://192.168.1.14:3010`. The user confirmed it on
  7 Oct.
- **Release gate:** full suites green at `69b7a0d` and later: orchestrator, trade_tracker, insight_data and
  signal_engine 3,172 passed; athena 452; client vitest 309; ops 305; e2e 9 of 9.

## Built, awaiting the user's acceptance on the live machine (IN REVIEW)
- **UI:**
  - layered header with one clock and one refresh
  - Orchestrator desk: two-row header, icon ack/snooze, alerts-per-day cap (own-trade alerts never capped),
    alert history with CSV
  - personal trades: "No stop set" plus a Set-my-stop form, fills-based charges, a compact KPI strip and a
    Performance section
  - dashboard: KPI strip, index table, movers, Kite index names, verified constituent lists, OLD/UNTIMED fix
  - live chart: ranges 1D–MAX, scroll-back, level groups and indicators
  - Settings opens on Zerodha API Connection
- **Audit fixes:** T-360, T-362, T-365, T-369, T-372, T-374, T-375, T-377 and the trader-review must-fixes
  (`docs/reviews/2026-10-07-orchestrator-desk-trader-review.md`).

## Partially done / broken / open
- **UI items the user re-raised on 7 Oct**, with agents stopped at the weekly limit before finishing:
  - a duplicated page title inside pages (the Orchestrator tab shows "Orchestrator" again)
  - the dashboard heatmap uses ~75% of the screen
  - Settings long text is not wrapped
  - Session control is read-only rows, not real toggles
  - the Market Insight native page is not built
  - the ManualTradeJournal has no page yet
  - the Kite symbol copy can still paste garbled text (likely the clipboard API on plain-HTTP pages)
- **Tailscale access:** likely broken on the mirrored-mode live machine (`:3000` proxy). It needs the
  same fix as LAN.
- **"Scan status unavailable":** seen by the user over LAN, cause not yet confirmed.
- **Option tracking vs label:** option cards now say INTRADAY, exit same session, but the outcome tracking still
  runs to targets, a stop or expiry week (B-001 follow-up).
- **Stale-price banner:** it reads the open-positions list. Not yet verified that every row is a taken trade.
- **Insight materiality:** the median-change threshold may leave early-session buildup classes sparse.
- **Expiry-holiday rule:** the T-377 rule came from search summaries. Verify it against the NSE page (D-004).
- **Old lists in `config/instruments.yaml`:** stale lists remain, ignored by the shipped config.
- **T-375 findings F1–F12:** real defects marked strict xfail, listed in `docs/designs/T-375-tests.md`. Examples:
  a zero or negative stop passes the live-price check, NaN `minutes_to_close` skips close rules, liquidity fails
  open on an unreadable limit, and risk_budget accepts NaN equity.
- **Device approval for remote devices:** deferred. Its half-built code was reverted to the `1e9bddd` state.
- **The two unexplained live-machine crashes of 6 Oct (T-350):** still unclassified. The next Crash Report includes
  a market-hours block.
- **After the costs change:** `backtest_run` must be re-run (delivery NSE charge 0.00307).

## Next priorities (also in `ROADMAP.md`)
1. **The user's 7 Oct UI list.**
   - Duplicate titles, heatmap, Settings text, Session toggles, Market Insight page, journal mount.
   - Kite symbol parser and copy fix.
2. **Tailscale in mirrored mode.**
3. **T-375 xfail defects** into the gates (fail closed).
4. **T-368** backtest split from the stash, and **T-376** personal tracking audit.
5. **Option tracking** aligned with the intraday labels; the bhavcopy calibration ticket (T-378, proposed).

## Known discrepancies between docs and code (do not trust the older doc)
| Doc | Says | Reality |
|---|---|---|
| `mia/CLAUDE.md`, `mia/AGENTS.md`, `mia/SKILL.md` | work in `Market Inteli Assist` on `enable-notification`; tracker `docs/PROJECT_TRACKER.md`; "AI explanation local only" | MarketMind repo, branch above, `docs/BOARD.md`; cloud CLIs allowed via `AIAD_ANALYSIS_PROVIDERS` on opted-in machines |
| `mia/SERVICE_RESPONSIBILITIES.md` (2 Oct) | Insight is Fyers-backed; Tracker "not built"; breadth stubbed | Insight is Kite-built (`insight_data`); Tracker live with personal trades and analytics |
| Old memory and early notes | Windows launcher `start-market-stack.ps1`, venv in `athena/app/ai/.venv` | WSL-only stack, `Launch-MarketMind.cmd`, venv `/opt/marketmind/mia/.venv` |
| `README.md` | from Windows use 127.0.0.1 | still true locally; LAN users use `http://<LAN-IP>:3010` |
| Morning check "YOUR LIMITS AT A GLANCE" | Rs 1,500 / 2,500 / 5 trades shown as limits | personal limits are advisory, not gates (D-006, T-362) |
