# T-857 pre-registration: a burst of same-direction ideas is one market bet

Written 2026-10-17 16:39 IST, BEFORE any REPLAY run of these variants (T-831 engine, `orchestrator/paper_replay.py`).
Nothing below may be changed after the first run; a changed variant is a new id and a new pre-registration.
The replay engine refuses a variant whose line below is missing or differs (`paper_replay.check_preregistration`).

REPLAY / SIMULATED, report only. No live rule change, no new live config key (the optional `config/ideas.yaml` key of
T-857 is added only if the owner approves a variant from these scores, and then OFF by default). No order is placed,
modified or cancelled anywhere.

## Question

16 Oct 2026: 26 option ideas fired 09:44-09:56, 21 of them PE. That is one bet that the market falls, not 26
independent trades. Would limiting same-direction new ideas, or requiring the NIFTY context to agree, have scored
better than the current rules on the recorded sessions?

## Variants (fixed)

Exact lines the engine checks:

- `current: rule=all params={}` (comparison, not a candidate: every recorded entered idea)
- `t857-cap2-15m: rule=cap_same_direction params={"max_new": 2, "window_minutes": 15}`
- `t857-cap4-15m: rule=cap_same_direction params={"max_new": 4, "window_minutes": 15}`
- `t857-nifty-agrees: rule=nifty_agrees params={"stale_after_seconds": 60.0}`

Definitions:

- **Direction** of an entered idea: a long CE (or short PE) is BULLISH, a long PE (or short CE) is BEARISH; a
  non-option idea follows its side (BUY bullish, SELL bearish). Unknown direction is not entered (fail closed).
- **cap_same_direction**: ideas are taken in entry-time order (the recorded entry event; ties by idea id). An idea is
  entered only if fewer than `max_new` already-entered ideas of the same direction, across all families, kinds and
  symbols of the session, have an entry time in the rolling window (t - `window_minutes`, t]. Ideas the cap rejects
  do not use up capacity. N = 2 and N = 4 are both tested (two variants).
- **nifty_agrees**: an idea is entered only if the latest NIFTY market-context card published at or before its entry
  time (recorded NIFTY decisions, `nifty_context.as_of`) is at most `stale_after_seconds` old (the live card's
  freshness rule, 60 s), its data integrity is PASS and its bias (BULLISH / BEARISH) equals the idea's direction:
  exactly the live card's label (`orchestrator.nifty_context.label`). NEUTRAL, stale, missing or failed-integrity
  context means not entered (fail closed).

## Data and method (fixed)

- Sessions: every recorded LIVE session with entered ideas in the trading database copy, 2026-10-15..2026-10-16.
  Only LIVE source ideas are replayed. 16 Oct is the session that suggested these variants: it is LOOKED AT, so any
  result on it is in-sample and cannot support a verdict on its own.
- Engine: selection replay. The admitted ideas keep their recorded lifecycle (levels, exits). An idea the variant
  would have allowed but the live rules never generated cannot appear (stated limitation).
- Fills: entry = the recorded ask on the quote tape within 60 s of the entry, else the card entry (candle trigger),
  labelled TAPE / CANDLE; exit = the recorded bid at a stop exit (T-859) else the idea's own exit price (CANDLE).
  Costs: `config/costs.yaml` exactly as the LIVE paper ledger (1 lot, option BUY ideas; other ideas carry R only).
- Statistics: per family x source rule version x backtest-gate verdict x split (validation.yaml chronological split),
  the T-830 block (n decided, T1 before stop, Wilson interval, break-even after costs, net expectancy in R with a
  session-clustered bootstrap interval). Below `reporting.min_n` (30 decided) a cell is INSUFFICIENT SAMPLE: counts
  only, no rate, no test.
- Test: per candidate cell with n >= min_n, the one-sided session-clustered bootstrap p of "net expectancy <= 0";
  Holm step-down at alpha 0.05 across the three candidates within the same family x source version x verdict x split.
  `current` is reported unadjusted as the comparison.
- Report: per variant n entered, T1 before stop, stop first, net R and net rupees (1 lot), labelled REPLAY, plus the
  difference to `current` (descriptive only).
- Decision rule: no live rule change from this report. A variant can be proposed to the owner only when it is better
  than `current` in net R AND Holm-rejected on sessions that are not looked at (future sessions), with min_n met.
