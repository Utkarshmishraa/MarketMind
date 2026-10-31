# T-1461 study: hold entries that go against the current market regime

REPLAY DATA and RECORDED LIVE DATA, research only. The rule (`core/config/ideas.yaml intraday_regime.hold_against`)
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

## 2. Results (run 2026-10-24 13:40-14:00 IST; commit of the pre-registration: 0be119f9)

Tools: `python -m replay_lab.studies.idea_rules_study --db <copy> --data-dir <copy> --out idea_rules.json` (live, new)
and `python -m replay_lab.tools.direction_rules_study --data-dir <copy> --sessions 2026-10-16 2026-10-19 2026-10-21
2026-10-22 2026-10-23` (replay, unchanged; 6 min 13 s, 0.45 GB peak). Copies in `/var/tmp` only; Kite never contacted.

### Live, view A: the regime stamped at detection (15-23 Oct, 6 sessions, 463 entries, all lanes)

| Alignment | Entries | With a result | T1 before stop (Wilson 95 %) | Sum R | Mean R (95 %, session bootstrap) |
|---|---:|---:|---|---:|---|
| AGAINST | 83 | 60 | 51 % (37-65 %) | -9.7 | -0.16 (-0.43 to +0.70) |
| WITH | 271 | 165 | 64 % (57-71 %) | +22.9 | +0.14 (-0.01 to +0.45) |
| UNKNOWN (low volatility, uncertain) | 109 | 81 | 57 % (46-67 %) | +16.8 | +0.21 (-0.34 to +0.69) |

AGAINST minus WITH, mean R: **-0.30 R, 95 % interval -0.73 to +0.52** (whole sessions resampled, 6 sessions).

| Session | AGAINST entries / with result / sum R | WITH entries / with result / sum R |
|---|---|---|
| 15 Oct | 25 / 22 / -2.1 | 44 / 30 / +7.4 |
| 16 Oct | 35 / 27 / -11.3 | 33 / 19 / +5.2 |
| 19 Oct | 3 / 2 / -3.0 | 8 / 6 / +5.0 |
| 21 Oct | 3 / 3 / +4.7 | 8 / 6 / +5.4 |
| 22 Oct | 15 / 5 / -0.2 | 65 / 36 / -6.3 |
| 23 Oct | 2 / 1 / +2.2 | 113 / 68 / +6.1 |

Against-regime entries did worse per trade on 3 of 6 sessions (15, 16, 19 Oct) and better on 3 (21, 22, 23 Oct,
all with few AGAINST entries); most of the gap comes from 16 Oct. The interval of the
difference includes 0: with whole-day resampling, six sessions are not enough to rule out chance.

### Live, view B: 23 Oct, the entry's own age-stamped regime (the exact input the rule would use)

153 entries carry the `intraday_regime` evidence: 115 judged against a FRESH regime (age <= 15 min), 38 with no usable
regime (low volatility). Fresh AGAINST: **2 entries** (1 with a result, +2.2 R); fresh WITH: 113 (68 with a result,
mean +0.09 R). 23 Oct was a one-direction day, so the rule would have held almost nothing. Too small to read.

### Replay, staged lane, 16, 19, 21, 22, 23 Oct (current engine; 1 lot; candle fills; after costs)

| | Activations | Labelled | T1 before stop (Wilson 95 %) | Net rupees | Net per trade |
|---|---:|---:|---|---:|---:|
| CURRENT (all routed) | 246 | 243 | 59 % (53-65 %) | +12,621 | +52 |
| AGAINST (held by the rule) | 24 | 22 (small) | 64 % (43-80 %) | +8,193 | +372 |
| WITH | 144 | 143 | 57 % (48-64 %) | -28,300 | -198 |
| UNKNOWN | 78 | 78 | 63 % (52-73 %) | +32,729 | +420 |
| kept by the rule | 222 | 221 | 59 % (52-65 %) | +4,428 | +20 |

Per session, held trades (n, T1, net): 16 Oct 7, 4, -3,726; 19 Oct 3, 0, -11,965; 21 Oct 9, 9, +23,977; 22 Oct 2, no
option data; 23 Oct 3, 1, -93. AGAINST minus WITH per trade: **+570 rupees, 95 % interval -2,764 to +2,460**.

In this replay the held trades did **better** than the rest, entirely because of 21 Oct: nine PE entries taken while the
5-minute regime briefly read TRENDING_BULLISH on a mostly bearish day all reached T1. Not pre-registered, shown only as a
sensitivity check: without 21 Oct the difference is -891 rupees per trade (-3,616 to +573). The 23 Oct replay of the
older engine (docs/reviews/2026-10/t1354-intraday-regime.md: held -1,078 vs kept -302 per trade, 13 held) pointed the
other way; the staged engine has changed since, and the replayed result flipped with it. It is not stable.

### Against the decision rule

1. Live AGAINST below WITH with the interval of the difference below 0: **not met** (-0.30 R, -0.73 to +0.52).
2. Replay held net per trade below kept: **not met** (+372 vs +20).
3. At least 30 AGAINST entries with a result in view A: met (60); the 23 Oct FRESH view has 2 entries, too few to point
   either way.

## 3. Recommendation for the owner

Keep `intraday_regime.hold_against` **off** and keep collecting the age-stamped labels. The live entries against the
market regime did worse on average (-0.16 R vs +0.14 R, mostly from 16 Oct), but the gap is within chance on six
sessions, and the replay of the current staged engine shows the opposite on its own small sample (24 held trades, one
day decides it). Holding these entries today would be a rule built on noise.

What would decide it: 30 entries judged AGAINST a fresh (age-stamped) regime. At 23 Oct's rate (2 per session) that is
about 14 more sessions; at the 15-22 Oct rate of the older stamp (81 AGAINST entries in 5 sessions, about 16 per session) it is about 2
sessions. Re-run this
study, same tools and rules, when the count reaches 30, and use view B (fresh regime) as the primary input then.

Limitations: the realised R of live ideas comes from their own exits (lane rules differ); before 23 Oct the regime
stamp had no age, so some view-A AGAINST entries may have been judged against a stale regime; the replay runs only
the staged lane, with breadth INSUFFICIENT and candle fills.
