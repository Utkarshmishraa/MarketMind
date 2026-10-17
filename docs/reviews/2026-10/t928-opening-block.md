# T-928: the 15-minute opening block in the NIFTY decision engine (REPORT ONLY, no rule change)

Run 17 Oct 2026 (Saturday, outside the change freeze) by Claude, offline. Kite was never contacted. Live numbers come
from a COPY (in `/dev/shm`) of the 17 Oct 06:13 snapshot of the orchestrator database; the live file was never opened.
Replay numbers come from `replay_lab/tools/opening_block_study.py` on a copy of the recorded NIFTY 50 5-minute bars
in the backtest cache. No live rule, idea, setting value or database changed.

## What the block is

- The legacy NIFTY RiskEngine (`orchestrator/risk.py`) adds the hard block `OPENING_SESSION_NO_TRADE` while the
  market session is OPENING. OPENING lasted a fixed 15 minutes after the 09:15 open: the literal
  `_OPENING_MINUTES = 15` in `orchestrator/session.py`. No setting controlled it. Settings showed the related row
  `limits.no_trade_opening` (risk.yaml `opening_session_no_trade_minutes`, null since T-874) as NOT_ENFORCED, and that
  is true of that key, so the page did not show this block at all.
- Stock and option ideas are not affected. Their own rules start later: the staged engine's `earliest 09:45`, and an
  options opening range of 30 minutes. The idea-gate `opening_window` check was retired in T-874.

## Classification: CONVENTION (a house rule), not a market-structure rule

- NSE's opening price discovery is the pre-open call auction, and it ends before the 09:15 continuous open. The
  09:00-09:15 pre-open and the 09:15 open are verified rows of `config/session_schedule.yaml`, from the NSE circulars
  listed there. The split inside the pre-open (order entry 09:00-09:08, matching 09:08-09:12, buffer 09:12-09:15) and
  the F&O pre-open for futures from 8 Dec 2025 are confirmed by search only: NSE circular CMTR37202
  (https://nsearchives.nseindia.com/content/circulars/CMTR37202.pdf) and the NSE FAQ "PreOpen Session in Equity
  Derivatives" of 2 Dec 2025. The NSE pages timed out on 17 Oct 2026, so I could not read them directly. Index options
  have no pre-open; they start trading continuously at 09:15.
- I found no NSE or SEBI rule that restricts trading in 09:15-09:30 or flags its prices as unreliable. The only
  written sources for the rule are practitioner advice (docs/reviews/2026-10/18-market-expert-guidance.md: spreads are
  wide and moves are false) and the owner's own rule ("no entries in the first 15 minutes"). risk.yaml records the
  owner's rule under T-874 as "no exchange rule".
- D-006 and T-874 say personal timing rules are not gates. So this is a CONVENTION, and it is labelled that way. It
  stays ON with the value unchanged (15). The owner decides from the evidence below.

## Changes (labels only, behaviour unchanged)

- `config/risk.yaml` gets the new key `session_rules.opening_phase_minutes: 15`, labelled CONVENTION, with notes for
  T-874, D-006 and T-928. `orchestrator/session.py` reads it through `opening_phase_minutes()`, so the literal is
  gone. Allowed values are whole minutes from 0 to 60, and 0 means no OPENING phase. A missing or invalid value makes
  the session UNKNOWN, which fails closed in the same way as a day with no schedule era.
- `orchestrator/risk.py`: the block message names the convention and its setting. It no longer reads the removed
  `opening_session_no_trade_minutes`.
- `config/settings_registry.yaml` gets the new row `limits.opening_phase` (ENFORCED, UNVALIDATED, evidence that names
  `session.py`, `pipeline.py`, `risk.py` and `OPENING_SESSION_NO_TRADE`). `limits.no_trade_opening` stays NOT_ENFORCED
  and now points to the new row, so the two rows no longer contradict each other.

## Live: what the block stops today (15 and 16 Oct)

| Session | Decisions | Passed the RiskEngine (no hard block) | In 09:15-09:30 | With OPENING_SESSION_NO_TRADE | ... as the ONLY hard block |
|---|---|---|---|---|---|
| 15 Oct | 558 | 0 | 27 | 25 | 0 |
| 16 Oct | 702 | 0 | 30 | 27 | 0 |

Every decision in the window also had other hard blocks: no option premium, spread, volume, OI or entry trigger, and
a weak direction signal. All day, no NIFTY decision passed the RiskEngine. The block alone stopped nothing on these
two sessions. The decisions run in CONTEXT (information) mode.

## Replay: NIFTY 50, 18 Oct 2016 .. 16 Oct 2026 (2,467 sessions; held-out 19 Apr 2024 .. 16 Oct 2026)

The method is the T-634 frame (`user_conditions_study`): entry at a 5-minute open, stop 1 x ATR(14, 15m), T1 1 x ATR,
stop counted first when one bar touches both, exit at the 15:15 plan exit, futures costs from `config/costs.yaml` for
1 lot (65). The hit rate is T1 before stop with a Wilson 95 % interval. Net R is the mean after costs, with a 95 %
session bootstrap. Costs come to about 0.37 R per trade, because a 1 x ATR15 stop is small next to futures STT. That
is why every row loses money.

**(a) Every-bar baseline** (a long and a short at every 5-minute open, no signal):

| Entry | Side | n | T1 before stop | Gross R | Net R (95 %) |
|---|---|---|---|---|---|
| 09:15-09:30 (blocked) | long | 7,398 | 44.4 % (43.3-45.6) | -0.108 | -0.493 (-0.523 to -0.464) |
| 09:30-09:45 | long | 7,398 | 46.5 % (45.3-47.6) | -0.058 | -0.389 (-0.421 to -0.355) |
| 09:45 onwards | long | 162,779 | 44.2 % (44.0-44.5) | -0.008 | -0.375 (-0.394 to -0.357) |
| 09:15-09:30 (blocked) | short | 7,398 | 54.4 % (53.3-55.6) | +0.091 | -0.294 (-0.323 to -0.264) |
| 09:30-09:45 | short | 7,398 | 52.3 % (51.2-53.4) | +0.057 | -0.273 (-0.307 to -0.240) |
| 09:45 onwards | short | 162,779 | 45.0 % (44.8-45.3) | +0.007 | -0.361 (-0.379 to -0.341) |
| 09:15-09:30 (blocked) | both | 14,796 | 49.4 % (48.6-50.2) | -0.009 | -0.393 |
| 09:45 onwards | both | 325,558 | 44.6 % (44.5-44.8) | -0.000 | -0.368 |

Held-out only, both sides: blocked window -0.426 R (n 3,678) and 09:45 onwards -0.375 R (n 80,916). Longs in the
window are worse than later longs, and shorts are better, in both parts. The "both" interval is left out because
pairing the long and the short in one session cancels most of the variance, so that interval would look much tighter
than the evidence supports.

**(b) The pre-declared T-634 signals, block OFF vs ON (long only):**

- C1 (a 15-minute candle) cannot enter before 09:30, so the block changes none of its 8 variants (n 201-1,174, the
  same with or without the block).
- C2 (Supertrend 5m + 15m) has 182-188 trades inside 09:15-09:30 across the variants.

| Variant | Arm | n | T1 before stop | Net R (95 %) |
|---|---|---|---|---|
| C2 ST10x3 ii (primary) | block OFF | 1,634 | 46.6 % (44.2-49.1) | -0.321 (-0.366 to -0.273) |
| | block ON (live) | 1,446 | 45.2 % (42.6-47.7) | -0.329 (-0.378 to -0.278) |
| | removed by the block | 188 | 58.0 % (50.8-64.8) | -0.255 (-0.412 to -0.111) |
| | removed, held-out | 47 | 61.7 % (47.4-74.2) | -0.184 (-0.461 to +0.106) |
| C2 ST7x3 ii | removed by the block | 182 | 58.8 % (51.5-65.7) | -0.238 (-0.381 to -0.091) |

Every variant and its JSON are in the tool output (`opening_block_study --json`).

## Reading (Claude, report only)

1. This is a convention, not a market rule. NSE handles opening price discovery before 09:15, and no primary source
   supports a 15-minute ban after it. Under D-006 the block needs evidence to stay a gate, and it is now labelled
   CONVENTION and shown as ENFORCED in Settings.
2. On the live system the block is redundant today. On 15 and 16 Oct every decision it hit had other hard blocks, and
   no NIFTY decision passed the RiskEngine at any time of day.
3. The replay does not show that the opening minutes are worse in general. Fixed-ATR longs in 09:15-09:30 do worse
   than later longs (-0.49 vs -0.38 R), and shorts do better (-0.29 vs -0.36 R). For the only signal the block
   touches (C2), the removed trades lose less per trade than the ones kept (-0.26 vs -0.33 R). In total they still
   lose money, so the block saves about 48 R over ten years by removing losers. Every arm loses money after costs.
   Neither keeping nor removing the block adds an edge.
4. Recommendation: no change. Keep the block ON at 15 minutes as a labelled CONVENTION. If the owner wants it removed
   (0) or changed, the evidence says it makes little difference. Any change goes through this tool on the then-current
   engine, with held-out sessions.

Limitations: the replay uses the T-634 frame and signals as a proxy. The live NIFTY pipeline (option-chain evidence,
regime, direction score) cannot be replayed point-in-time, and it never passed the RiskEngine on the recorded
sessions. Index bars carry no volume. Costs are futures costs for 1 lot, not option premiums. In
`user_conditions_study.context` the "time of day" bucket labels entries before 09:30 as "09:30-10:30" (seen here, not
changed).
