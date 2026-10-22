# T-1354 current intraday regime: what is fixed, and the replay comparison for the owner's decision

Date: 23 Oct 2026 (night, before the open). Author: Claude (engine agent). Status: correctness fix ON, hold rule
OFF, owner decides. REPLAY DATA and RECORDED LIVE DATA, research only. No config was switched on by this work.

## What was wrong (root cause)

Live 22 Oct: 167 PE vs 32 CE ideas; every backtest-gate verdict said regime `RANGE|NORMAL_VOL`, as of the previous
close (21 Oct), all day, while the live regime snapshot at 14:54 said BREAKDOWN_FORMING (trend -2). Two causes:

1. The gate's regime is by design the daily classification of the previous close (`backtest_gate.regime_for`, from
   `replay_lab.selection.regime` on daily bars before the session): its backtest cells are built on that key. Nothing
   put the current intraday regime (`orchestrator/regime.py`, NIFTY 5-minute evidence) next to it, so a verdict could not
   say "the market today is doing something else", and no idea said it either.
2. `regime_vocab` mapped only TRENDING_BULLISH / TRENDING_BEARISH / RANGE_BOUND; BREAKDOWN_FORMING and
   BREAKOUT_FORMING (trend score -2 / +2, one point short of TRENDING_*) were UNMAPPED, so the entry evidence said
   UNMAPPED (the T-1343 REGIME_UNMAPPED flaw tag on HDFCBANK / TMPV, T-1342 c).

## What is built (always on: correctness and labels)

* `regime_vocab`: BREAKDOWN_FORMING -> TREND_DOWN and BREAKOUT_FORMING -> TREND_UP, with `qualifier: FORMING` kept on
  the block (never promoted to a stronger label). HIGH/LOW_VOLATILITY, UNCERTAIN, BREAKOUT, BREAKDOWN, EVENT_RISK stay
  UNMAPPED. This is a vocabulary rename for display and evidence; it feeds no gate decision.
* `orchestrator/ideas/intraday_regime.py`: the regime an idea is judged against now, with its capture time and age.
  Fresh (age <= `intraday_regime.max_age_minutes`, 15, UNCALIBRATED) = CURRENT_INTRADAY. Older, missing or unmapped =
  STALE, said so with the reason. On a gate verdict the previous close's daily regime is then named instead (basis
  PREVIOUS_CLOSE); on the idea itself the regime reads "unknown (reason)" and the previous close stays on the verdict
  shown with it (the idea must read the same with the gate off or in shadow, T-225 parity). Never guessed.
* Every entry event (IDEA / ACTIVATED / NEW_IDEA, every lane, including the staged lane) carries `intraday_regime`
  on its entry evidence and inbox payload: the regime, its age, the idea's alignment (AGAINST / WITH / NEUTRAL /
  UNKNOWN) and a plain label. An AGAINST entry's alert starts with e.g. "AGAINST the market now: NIFTY
  BREAKDOWN_FORMING (TREND_DOWN) at 14:54, 2 min old; this idea is bullish." and its title gets "· AGAINST MARKET".
* Every backtest-gate verdict now says `regime.basis: PREVIOUS_CLOSE` (what its cells were read with), carries
  `regime.intraday` (the current snapshot with age, or STALE with the reason) and `regime.intraday_disagrees`.
  The cells, the verdict and its routing are unchanged: re-keying cells built on the daily classification with an
  intraday label would read cells of a different meaning (that needs a rebuilt backtest, a separate decision).
* The staged engine itself still selects families from bars only; the current regime reaches its ideas at the store
  (labels) and, if the owner switches it on, the hold below.

## The rule (OFF): hold an entry that runs AGAINST the current regime

`mia/config/ideas.yaml intraday_regime.hold_against: false`. When true, an entry AGAINST a fresh (CURRENT_INTRADAY)
regime is shown as information, not approvable (inbox ALERT_ONLY). A stale or missing regime never holds. Routing only:
the block is left out of the backtest gate cache version.

## Evidence 1: recorded live entries, 15, 16, 19, 21, 22 Oct (all lanes)

Read-only copy of the orchestrator database: every LIVE ACTIVATED / NEW_IDEA entry, its direction against the live
regime stamped on it at detection (mapped as above), and its recorded realised R (`idea_outcomes`).

| Alignment at entry | Entries | With a result | Sum R | Mean R | First outcome |
|---|---:|---:|---:|---:|---|
| AGAINST | 81 | 58 | -10.89 | -0.19 | T1 20, stop 20, other exit 22, none 19 |
| WITH | 158 | 91 | +15.00 | +0.16 | T1 63, stop 41, none 53 |
| UNKNOWN (low vol, uncertain) | 72 | 50 | -8.10 | -0.16 | T1 19, stop 28 |

AGAINST entries by session: 16 Oct 35, 15 Oct 25, 22 Oct 15, 19 Oct 3, 21 Oct 3. The stamped snapshot's age was not
recorded before this change, so some of these may have been judged against a stale regime.

## Evidence 2: staged-lane replay, 16, 19, 21, 22 Oct

`python -m replay_lab.tools.direction_rules_study --data-dir /var/tmp/t1353data --sessions 2026-10-16 2026-10-19
2026-10-21 2026-10-22` (data as the T-1342 pre-registration; shipped staged config; one lot; candle fills; costs
`config/costs.yaml`; no idea budget). The regime at each activation is the live classifier on NIFTY 5-minute candles
rebuilt from the cached 1-minute bars (`staged_replay.intraday_regimes`); breadth is not cached, so it is INSUFFICIENT in
replay (the live snapshot had it).

Gate regime (previous close) vs the intraday regime through the day (5-minute bars):

| Session | Gate said (previous close) | Intraday bars |
|---|---|---|
| 16 Oct | TREND_DOWN | TRENDING_BULLISH 52, LOW_VOLATILITY 18, UNCERTAIN 2 |
| 19 Oct | RANGE | TRENDING_BEARISH 27, BREAKDOWN_FORMING 23, LOW_VOLATILITY 18, other 4 |
| 21 Oct | RANGE | TRENDING_BEARISH 46, LOW_VOLATILITY 16, TRENDING_BULLISH 6, other 4 |
| 22 Oct | RANGE | LOW_VOLATILITY 33, TRENDING_BEARISH 24, BREAKDOWN_FORMING 9, other 6 |

167 replayed activations: 96 WITH, 13 AGAINST, 58 UNKNOWN (low volatility / uncertain).

| | Activations | T1 before stop | T1 rate (Wilson 95 %) | Net after costs | Net per trade |
|---|---:|---:|---|---:|---:|
| CURRENT (all routed) | 167 | 85 | 50.9 % (43.4-58.4) | -60,493 | -362 |
| held by the rule (AGAINST) | 13 (small) | 6 | 46.2 % (23.2-70.9) | -14,014 | -1,078 |
| kept by the rule | 154 | 79 | 51.3 % (43.5-59.1) | -46,479 | -302 |

Per session (held: n, T1, net; kept net): 16 Oct 6, 3, -5,966 (kept -16,587); 19 Oct 3, 0, -11,965 (kept +5,940);
21 Oct 1, 1, +4,660 (kept +5,915); 22 Oct 3, 2, -743 (kept -41,747). Better on 16, 19 and 22 Oct, worse on 21 Oct.
Held trades: ALKEM, IDFCFIRSTB, INDIGO x2, NESTLEIND, VBL PE (16 Oct, regime TRENDING_BULLISH); ATHERENERG CE,
TVSMOTOR CE (19 Oct, BREAKDOWN_FORMING), FEDERALBNK PE (19 Oct, BREAKOUT_FORMING); RBLBANK PE (21 Oct); ADANIENSOL PE,
COFORGE CE, INDHOTEL CE (22 Oct).

## Reading

* Both data sets point the same way: entries against the current regime did worse (live mean -0.19 R vs +0.16 R for
  entries with it; replay -1,078 vs -302 per trade). The replay sample is small (13), the live one has no age check.
* Holding them would not make the staged lane profitable on these sessions (kept net still -46,479 in replay).
* PROVISIONAL: five live sessions, four replayed; thresholds (15-minute staleness, the regime classifier's bands) are
  UNCALIBRATED.

## Decision for the owner

1. The correctness fix is on (current regime with its age on every entry and verdict; FORMING mapped; AGAINST labelled).
2. Rule: switch `intraday_regime.hold_against` on (entries against a fresh current regime become information only) or
   keep it off and collect the new age-stamped labels for a few sessions first. My recommendation: keep it off for
   one to two weeks of age-stamped live evidence, then decide; the direction of the evidence favours switching it on.
3. Separate question, not done here: whether the backtest gate should be rebuilt on an intraday regime key.
