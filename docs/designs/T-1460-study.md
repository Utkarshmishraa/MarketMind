# T-1460 study: withdraw the older idea when the opposite direction posts on the same stock

REPLAY DATA and RECORDED LIVE DATA, research only. The rule (`mia/config/ideas.yaml direction_arbiter.rule`) stays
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
