# T-1461 study: hold entries that go against the current market regime

REPLAY DATA and RECORDED LIVE DATA, research only. The rule (`mia/config/ideas.yaml intraday_regime.hold_against`)
stays `false`; no rule or behaviour changes in this study. Owner, 24 Oct 2026 ~13:20 IST: replay study first, then a
reviewed change. Earlier evidence (5 live, 4 replayed sessions): `docs/reviews/2026-10/t1354-intraday-regime.md`.

## 1. Pre-registration (written 2026-10-24 13:30 IST, before any number below was computed)

Nothing in this section may change after the first scoring run.

### Question

Do entries whose direction runs against the current NIFTY intraday regime do worse than entries with it, by enough and
on enough data to justify holding them (information only, not approvable)?

### Classification (fixed)

- Direction: `orchestrator.ideas.direction_arbiter.direction`. Regime: the live regime stamped on the entry in the
  backtest vocabulary (TREND_UP / TREND_DOWN / RANGE, FORMING mapped as T-1354); alignment AGAINST / WITH / NEUTRAL
  (range) / UNKNOWN (unmapped: low volatility, uncertain, missing) as `orchestrator.ideas.intraday_regime.alignment`.
- Live, two views: (A) all sessions, the regime stamped at detection (`idea_outcomes.regime_json`, no age before
  23 Oct); (B) 23 Oct only, the entry's own `intraday_regime` evidence with its age; FRESH = basis CURRENT_INTRADAY
  (age <= 15 min), which is exactly what the rule would act on.
- Replay: the regime the live classifier gives on NIFTY 5-minute bars rebuilt from 1-minute bars at the activation
  time (`staged_replay.intraday_regimes`; breadth INSUFFICIENT in replay).

### Data (fixed)

- Live: every LIVE entry (an `idea_outcomes` row with an entry) of 15, 16, 19, 21, 22, 23 Oct 2026, all lanes, read-only
  copy of the orchestrator database snapshot of 24 Oct 00:28 UTC.
- Replay: `replay_lab.tools.direction_rules_study` (unchanged) on 16, 19, 21, 22, 23 Oct, as T-1460.

### Metrics (fixed)

Per alignment: n entries, n with a realised result, T1-before-stop rate with a Wilson 95 % interval, mean realised R
with a 95 % session bootstrap (`replay_lab.baseline.expectancy_interval`); per session. Difference AGAINST - WITH in
mean R with a 95 % session bootstrap of the difference. Replay: held (AGAINST) vs kept, n, T1 rate, net per trade.

### Decision rule (fixed before looking)

Recommend switching `hold_against` on only if ALL hold: (1) live AGAINST mean R below WITH with the 95 % interval of
the difference below 0; (2) the replay held net per trade below kept; (3) at least 30 AGAINST entries with a result
in view A, and the 23 Oct FRESH view does not point the other way. Otherwise: keep it off and keep collecting the
age-stamped labels; state how many more sessions are needed at the observed rate to reach 30 FRESH AGAINST entries.
