# T-1460 study: withdraw the older idea when the opposite direction posts on the same stock

REPLAY DATA and RECORDED LIVE DATA, research only. The rule (`core/config/ideas.yaml direction_arbiter.rule`) stays
`off`; no rule or behaviour changes in this study. Owner, 24 Oct 2026 ~13:20 IST: replay study first, then a reviewed
change. Earlier evidence (5 live, 4 replayed sessions): `docs/reviews/2026-10/t1353-direction-arbiter.md`.

## 1. Pre-registration (written 2026-10-24 13:30 IST, before any number below was computed)

Nothing in this section may change after the first scoring run.

### Question

When an idea posts (IDEA / NEW_IDEA) while an idea of the opposite direction on the same underlying is live the same
session, what happened to the OLDER idea afterwards, and would withdrawing it at that moment have been better or worse?

### Population (fixed)

- A pair = (older, newer) on one underlying and session, the newer one posting while the older is live: from the
  older one's first notice (APPROACHING / IDEA / NEW_IDEA) until its first end event (target, stop, trailing stop,
  time / expiry exit, expired, cancelled, withdrawn). Direction = `orchestrator.ideas.direction_arbiter.direction`
  (bought CE / stock BUY bullish, bought PE / stock SELL bearish). This is the arbiter's own definition.
- Older state at the post: PENDING (not yet entered) or ACTIVE (entered).

### Data (fixed)

- Live: every LIVE idea of 15, 16, 19, 21, 22, 23 Oct 2026, all lanes, from a read-only copy of the orchestrator
  database snapshot of 24 Oct 00:28 UTC, with its recorded events and `idea_outcomes`.
- Replay: the staged lane only, `replay_lab.tools.direction_rules_study` (unchanged tool) on the cached sessions 16,
  19, 21, 22, 23 Oct (data copy as the T-1342 pre-registration: underlying 1-minute bars, merged option minutes,
  catalogue snapshots before 09:15; shipped staged config; one lot; candle fills; costs `config/costs.yaml`; no idea
  budget). 15 Oct is left out (no usable recording, as T-1336).

### Metrics (fixed)

For each pair's older idea, two arms:

- KEPT (what happened): its recorded outcome. Never entered = no trade (0 R). Entered = its realised R
  (`idea_outcomes.realised_r`; live) or net rupees per lot (replay).
- WITHDRAWN at the newer post: PENDING older -> no trade (0 R, nothing later counts). ACTIVE older -> closed at the
  close of the 1-minute bar of its own contract that contains the post time (live: the cached option / stock minute
  bars; no bar = "no price", reported, never imputed), R = (exit - entry) / risk points x direction, before costs.

Reported: number of pairs per session and per older state; for PENDING older ideas, how many later entered after the
opposite post and their realised R (this is exactly what withdrawal would remove); for ACTIVE older ideas, KEPT R vs
WITHDRAWN R pair by pair; the sum and mean of WITHDRAWN - KEPT with a 95 % session bootstrap when n >= 10.

### Decision rule (fixed before looking)

1. If fewer than 10 pairs change a trade (a PENDING older idea that later entered, or an ACTIVE one with a price at the
   post), the result is "too small to decide"; the recommendation can then only be "keep off and keep collecting", or
   "safe to switch on as a hygiene rule" if no recorded withdrawal would have removed a winning trade.
2. "Withdrawal helps" needs >= 10 trade-changing pairs, a positive mean WITHDRAWN - KEPT, and a 95 % interval above 0.
3. The rule as built (`withdraw_older`) never withdraws an ACTIVE idea; the ACTIVE arm is reported for the owner's
   question only and is not a candidate rule here.

## 2. Results (run 2026-10-24 13:40-14:00 IST; commit of the pre-registration: 0be119f9)

Tools: `python -m replay_lab.studies.idea_rules_study --db <copy> --data-dir <copy> --out idea_rules.json` (live half,
new) and `python -m replay_lab.tools.direction_rules_study --data-dir <copy> --sessions 2026-10-16 2026-10-19
2026-10-21 2026-10-22 2026-10-23` (replay half, unchanged; 6 min 13 s, 0.45 GB peak). Both read copies in `/var/tmp`
only; Kite was never contacted; nothing was written to any live store.

### Live, 15-23 Oct (6 sessions, 655 ideas with a notice, 463 entries, all lanes)

| Session | Stock | Older idea (state at the post) | Newer idea posted | Older idea afterwards | KEPT R | WITHDRAWN R |
|---|---|---|---|---|---:|---:|
| 15 Oct | GMRAIRPORT | OCT 89 PE (PENDING) | OCT 91 CE, 10:33 | never entered | 0 | 0 |
| 16 Oct | BDL | OCT 1140 CE (PENDING) | OCT 1100 PE, 15:00 | never entered | 0 | 0 |
| 22 Oct | COFORGE | stock BREAKOUT (ACTIVE) | NOV 1900 PE, 12:28 | stopped | -1.00 | -0.73 (closed at 1,920.8) |
| 22 Oct | DRREDDY | NOV 1250 CE (PENDING) | NOV 1220 PE, 12:53 | never entered | 0 | 0 |

- 4 pairs in 6 sessions (3 PENDING, 1 ACTIVE). None on 19, 21 or 23 Oct.
- PENDING older ideas that entered after the opposite post: **0**. So withdrawal would have removed no trade, winning
  or losing; it would only have retired three notices that never traded.
- The only trade-changing pair is the ACTIVE COFORGE one: closing at the post would have lost 0.73 R instead of 1.00 R
  (+0.27 R, before costs). The rule as built never withdraws an ACTIVE idea, so this is shown for the question only.
- 23 Oct: the store recorded 2 LABEL_ONLY conflicts (NIFTY 3rd w NOV 22700 CE vs 22600 PE at 10:22; SBILIFE NOV 1660 CE
  vs 1600 PE at 12:25). By event time they are not pairs: the older APPROACHING notices carry IDEA_EXPIRED at 10:08 and
  10:17, but those expiries were detected only at 14:07 and 14:09 IST (`detected_at`), so at the post the store still
  saw them as APPROACHING. Either way the older notice never entered, so withdrawal changes no trade there either.

### Replay, staged lane, 16, 19, 21, 22, 23 Oct

468 staged ideas (344 breakdown, 124 breakout), 246 activations, CURRENT net +12,621 rupees (1 lot each, after costs;
T1 59.3 %, Wilson 95 % 53.0-65.3 %). **0 overlapping opposite-side pairs**: 22 stock-sessions had ideas on both sides,
but in each one the first side had ended before the other posted. Neither rule changes any replayed trade. (This is the
rerun, with the older side counted from its first notice, that failed for lack of memory on 23 Oct.)

### Against the decision rule

- Trade-changing pairs with a result: 1 (< 10): **too small to decide** whether withdrawal improves results.
- No recorded withdrawal would have removed a winning trade (no PENDING older idea ever entered later).

## 3. Recommendation for the owner

1. The data cannot show that withdrawing the older idea makes or saves money: in 6 live and 5 replayed sessions it
   would have changed no trade at all. That is the honest answer to "does it improve results": not measurable yet.
2. Under the pre-registered rule it qualifies as a **hygiene rule**: switching `direction_arbiter.rule` to
   `withdraw_older` would only have retired three older "approaching" notices that never traded (GMRAIRPORT, BDL, DRREDDY),
   so a trader no longer sees a bullish and a bearish card on the same stock. It never touches an entered trade. My
   recommendation: switch it on if you want the cleaner screen (low risk, no measured benefit); otherwise keep it off.
   Either way the conflict label stays on.
3. Re-run this study after 10 more recorded sessions (same tools, same rules); at the observed rate (~0.7 pairs per
   session, 0 trade-changing) reaching 10 trade-changing pairs is far away, so the hygiene argument, not a result
   argument, is what decides this rule.

Found along the way (not fixed here, needs a ticket in the ideas area): on 23 Oct two APPROACHING-only notices were
expired hours late (stamped 10:08 / 10:17, detected 14:07 / 14:09), so the conflict label fired against notices that
had already lapsed by bar time.

Limitations: one lot, candle fills in replay; the live WITHDRAWN price is the close of the post minute (no bid/ask);
the replay runs only the staged lane (the intraday option and equity lanes are not replayed); 6 live sessions.
