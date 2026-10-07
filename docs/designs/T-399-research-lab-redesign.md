# T-399: Research lab redesign (/backtesting)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/research-lab/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data.

## 0. Summary

1. **A result is read in honest order:**
   1. sample (trades, sessions, window, candles);
   2. **after-cost** expectancy per lot with its interval, in ₹ and trade R (the headline);
   3. shape (profit factor, drawdown, win rate **beside its break-even**, longest losing streak).

   Today "Win rate" leads (`ResearchWorkspace.jsx:23`).
2. **A verdict line from the numbers, never a recommendation:**
   - "NO EDGE SHOWN" when net is at or below zero or the interval spans zero;
   - "SAMPLE TOO SMALL" under 30 trades, with no headline number shown;
   - "POSITIVE, UNVALIDATED" when the development interval is above zero but nothing is out of sample yet.
3. **A structured form** (symbol, strategy, window, candles, costs version). The JSON config moves under "Advanced".
4. **A Gate evidence view** shows the backtest gate's cells (family, regime, n, T1 rate vs break-even, expectancy
   interval, ELIGIBLE/HOLD) read-only, labelled "shadow mode: holds nothing" (`risk.yaml backtest_gate`).
5. **Charts on demand:** the equity curve opens in a drawer. Knowledge publishing to AIAD stays, and its status poll
   pauses while the tab is hidden.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | Win rate as a top-level metric (D-008 spirit; R-087 needs n and a baseline beside any accuracy figure) | `ResearchWorkspace.jsx:23`; `DECISIONS.md` D-008; BOARD R-087 |
| P2 | Results are raw JSON blocks; cost coverage is "not verified here" | inventory 8 Oct |
| P3 | The symbol box refetches runs on every keystroke (after 250 ms) | inventory |
| P4 | The publish status polls every 2 s for up to 3 min, also while hidden | inventory |
| P5 | `initialFocus` is passed but ignored | `app/backtesting/page.jsx` |
| P6 | The backtest gate's evidence (what decides HOLD) is not visible anywhere in the UI | `risk.yaml backtest_gate`; T-225 |

## 2. Layout

```
┌ strip: "nothing here approves a trade" · [Backtests | Gate evidence | Knowledge] · Learn ────────────────┐
├ Run a backtest (5/12) ────────────────────────┬ Result (7/12) ──────────────────────────────────────────┤
│ symbol · strategy · from · to · candles · costs│ VERDICT: NO EDGE SHOWN + one sentence                  │
│ Advanced (JSON) · [Run backtest]               │ 1 Sample   2 After costs (headline)   3 Shape           │
├ Saved runs: run · symbol·strategy · n · net · verdict (select two to compare)                           │
│                                                │ [Open equity chart] (drawer) · Full JSON (collapsed)    │
└────────────────────────────────────────────────┴─────────────────────────────────────────────────────────┘
```

Phone: the saved runs with their verdicts, read-only.

## 3. Data

`GET /api/backtest/runs` (on blur or Enter, no longer on every keystroke), `POST /api/backtest/run`,
`GET /api/backtest/runs/{id}`, `POST /api/knowledge/sync` + status (every 2 s, **paused while hidden**, stops after
3 min). New read: backtest gate cells (a read-only endpoint over the gate cache, `replay_lab/backtest/gate_store.py`).

## 4. States

Running, failed (reason), proxy error, no runs, costs missing (no net figure), small sample (no headline), publish
running, phone read-only. See `States.dc.html`.

## 5. Teaching

"why?" on the verdict shows the rule that produced it. The glossary covers expectancy, bootstrap interval, profit
factor, drawdown, break-even hit rate after costs, development vs out-of-sample, and trade R. A 5-step tour.

## 6. Honest wording

| Today | Instead |
|---|---|
| "Win rate" first | after-cost expectancy with its interval first; win rate beside its break-even |
| "Reported simulation metrics; cost coverage … not verified here" | the costs version used, or "costs missing: no net figure" |
| Raw JSON as the result | sections 1-3, JSON collapsed |

## 7. Performance

No polling except the publish status (bounded, hidden-pause). Runs list fetched on demand. The equity chart loads only on request.

## 8. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Loading / error states | States (kept) |
| Header title, purpose, meta, "Evidence in AIAD" | shell page name; strip; Knowledge view |
| Form: symbol, strategy label, dates, Run configuration JSON, Run, AIAD link, hint | Run a backtest (JSON → Advanced) |
| Result: title, range, metrics (Win rate, Trades, Profit factor), hint, full JSON, settings JSON | Result sections 1-3 + collapsed JSON |
| Saved runs: refresh, history limit, cards with metrics and "Open run" | Saved runs table (limit in a menu) + compare |
| Knowledge pane: explanation, Open AIAD, Publish, status | Knowledge view |

## 9. Trader's checklist

- Can the trader see in 10 seconds whether a setup shows an edge? Yes: the verdict line.
- n, costs and interval always beside the number? Yes.
- Certainty: none. Win rate never appears alone.
- Market-hours moments do not apply; it is a review page.

## 10. Open questions (5)

1. Should the replay-lab intraday backtests (option families) appear here, beside the daily-candle engine?
2. Is a "compare two runs" view wanted?
3. Should the gate evidence view link each HOLD to the ideas it held?
4. Keep the AIAD Knowledge publish here, or move it to System → Batch jobs?
5. What minimum n should hide a headline: 30 (validation.yaml) or another value?

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-399.1 | Result sections and verdict line | `components/ResearchWorkspace.jsx` | no headline below n 30; win rate beside break-even | vitest |
| T-399.2 | Structured form; JSON under Advanced; fetch on blur *Codex* | `ResearchWorkspace.jsx` | no request per keystroke | vitest |
| T-399.3 | Gate evidence read endpoint + view | `replay_lab/backtest/gate_store.py` (read), new client view | cells match the cache | pytest + vitest |
| T-399.4 | Publish status paused while hidden *Codex* | `ResearchWorkspace.jsx` | zero polls while hidden | vitest |
| T-399.5 | Equity drawer on demand | `ResearchWorkspace.jsx` | no chart before request | vitest |
