# T-949: why no NIFTY decision seemed to pass the old RiskEngine on 15-16 Oct

Run 17 Oct 2026 (Saturday, outside the change freeze) by Claude, offline. Kite was never contacted. The numbers come
from COPIES in `/dev/shm` of the live orchestrator database and its observability database. Both were taken with
`docker cp` from `marketmind-local-orchestrator-1` at about 16:50 IST and opened read-only. The live files were never
opened. No limit, rule or setting changed.

## Short answer

1. The "0 of 1,260 passed" figure in T-928 came from how the decisions were counted. **47 decisions did pass**
   (risk evaluation ALLOWED): 1 on 15 Oct and 46 on 16 Oct. `engine.py` stores
   `risk.reasons = analysis.risk.blocks or reasons[:2]`. When a cycle has no blocks, it stores two plain reason
   sentences ("CE bias: score 59 ...", "Market regime context: ..."). `opening_block_study.live_lens` counted those
   sentences as hard blocks. The T-928 conclusion still holds: the opening block was never the only blocker.
2. Most blocking is intended. On most cycles there was no direction, so there was no option side, no option evidence
   and no entry trigger.
3. **One defect has been fixed (b): option evidence was checked against the wrong clock.** It wrongly removed the
   option evidence on 213 cycles that had a clear direction and a fresh option chain.
4. **Two problems with data arriving in time are left for follow-up tickets.** Insight's option chain was slower than
   the orchestrator's 5 s HTTP timeout on 52 % of requests. Kite candle fetches also failed with ReadTimeout. Both
   fail closed correctly. Neither can be fixed safely inside this ticket.

## Decisions, 15-16 Oct (IST 09:00-15:15)

1,288 NIFTY decisions: 1,135 CONTEXT and 153 NO_TRADE. Of the NO_TRADE decisions, 147 say "Analysis unavailable: No
5m candles returned from Zerodha".

| Block code (CONTEXT cycles) | Count | When | Main input behind it | Class |
|---|---|---|---|---|
| OPTION_PREMIUM / SPREAD / VOLUME / OI_UNAVAILABLE | 1,088 each | all day | see the split below | mixed |
| WEAK_DIRECTION_SIGNAL | 700 | all day | bias NO_TRADE 362, NEUTRAL 291, CONFLICT 47 | (a) |
| ENTRY_TRIGGER_UNAVAILABLE | 600 | all day | only on WEAK bias: the forecast has no trigger without a side | (a) |
| DATA_INTEGRITY_OPTION_QUOTE_FRESH | 503 | all day | 491 chain missing (fetch timed out); 12 "-6..-16 s old" on 15 Oct before the integrity fix | timeout |
| DATA_INTEGRITY_OPTION_DEPTH_SANE | 491 | all day | the same missing chain ("ATM strike row missing") | timeout |
| PAST_ENTRY_CUTOFF | 102 | 14:45-15:15 | `entry.last_new_entry_time_ist: INDEX.close` = 15:15 (CAS era, `session_schedule.yaml` NSE-CAS-2026-08) | (a) |
| HIGHER_TIMEFRAME_UNAVAILABLE | 100 | all day | 15m Kite candle fetch failed (99 "candle fetch error ... 15m" warnings) | timeout |
| TOO_CLOSE_TO_MARKET_CLOSE | 55 | 14:45-15:00 | under 30 min to the 15:15 index close | (a) |
| OPENING_SESSION_NO_TRADE | 51 | 09:15-09:30 | CONVENTION, see T-928 | (a) |
| LAST_15_MINUTES | 47 | 15:00-15:15 | under 15 min to close | (a) |
| DATA_INTEGRITY_CANDLE_CONTINUITY | 37 | mostly 09:15-10:30 on 15 Oct | missing 5m bars (the same candle fetch failures) | timeout |
| MARKET_SESSION_UNAVAILABLE | 28 | 09:00-09:15 | pre-open: `minutes_to_close` is None outside continuous trading | (a) |

**The 1,088 option-unavailable cycles break down as follows:**

- 700: no option side. The bias was not CE or PE, so the pipeline raises "No directional option side selected" on
  purpose. Intended (a).
- 160: the chain fetch failed and no payload arrived (this is a timeout problem, see below).
- 15: the pre-open, 09:00-09:15.
- **213: a fresh chain arrived and was rejected. This is the defect.**

## The defect: option chain freshness was judged against the cycle's start

`pipeline.run_analysis` takes `now` once, at the start of the cycle. It then fetches the 5m and 15m candles and the
breadth, and only after that the option chain. It then called
`option_metrics(..., now=now, freshness_seconds=60)`. `option_metrics` accepts a stamp only if
`-5 <= now - stamp <= 60` (`insight_options.py:57`). Insight stamps the chain with the latest Kite quote time
(`insight_data/chain.py`, `timestamp = max(quote stamps)`). So a chain that arrived more than 5 s into the cycle was
rejected as "timestamp is missing, stale or invalid". All four OPTION_*_UNAVAILABLE codes fired, even though the chain
was fresh. The `OPTION_QUOTE_FRESH` integrity check passed on the same cycles, because the 15 Oct fix makes it judge
freshness when it runs. This is the same wrong reference time, left in a second place.

The evidence comes from the cycles with a CE bias and a chain that passed the integrity check. The chain stamp minus
the cycle start was estimated from the integrity check's age and the decision time:

| Cycles | Option evidence | Chain stamp after the cycle start |
|---|---|---|
| 213 | rejected | 5.0-20.4 s (median 10 s); 212 are over 5 s, and the one at about 5.0 s is the estimate's rounding |
| 47 | kept (ALLOWED) | 1.5-5.0 s (median 3.3 s) |

The two groups separate exactly at the 5 s allowance.

The old reference time also had the opposite effect. A chain up to 60 s plus the in-cycle delay old was accepted.

**Fix** (`mia/orchestrator/pipeline.py`): `chain_received_at = datetime.now(timezone.utc)` is taken right after
`fetch_insight_options` returns, and passed to `option_metrics`. The 60 s limit and the 5 s skew allowance are
unchanged, and no risk limit changed.

**Before and after on the 15-16 Oct copy:**

- Before: 47 ALLOWED out of 1,135 CONTEXT cycles.
- After: 213 cycles get real option metrics again. 189 of them had no other code. 24 keep
  HIGHER_TIMEFRAME_UNAVAILABLE or CANDLE_CONTINUITY.
- So ALLOWED rises to **at most 236**. The exact count cannot be replayed, because the chain payloads are not stored.
  Each of the 189 still has to meet `option_quality` (spread at most 2 %, volume at least 100, OI at least 500, all
  UNVALIDATED).

The NIFTY pipeline is an information-only context card (`NIFTY_ALERT_PATH_ENABLED = False`, U1/U5), so no alert,
entry or hand-off changes.

## Follow-ups (not fixed here; ticket them)

1. **Insight chain slower than the timeout.** Insight served 2,789 `/api/market/option-chain/NIFTY` requests on 15-16
   Oct: p50 5.2 s, p90 10.0 s, max 22 s. 52 % of them took over 5 s, and 13 returned 503. The orchestrator's
   `ORCHESTRATOR_HTTP_TIMEOUT` is 5.0 s (default, not set in the container). The direct Kite quote calls inside Insight
   are fast (p50 58 ms), so the time is spent queueing in Insight or its shared Kite limiter. The ideas engine sees
   the same thing: 131 `idea_quote_chain_failed ... ReadTimeout`.
   - This needs a latency study of Insight's chain build and cache. Raising the timeout is a setting change and is
     not the root fix.
2. **Kite candle fetch failures.** There were 145 "Kite candle fetch error ... 5m", 99 for 15m and many 1m
   ReadTimeouts. They match the 147 NO_TRADE cycles and the 100 HIGHER_TIMEFRAME_UNAVAILABLE codes. The 15m failure is
   logged only at debug level in `pipeline.py`.
   - Insight also logged 473 Kite HTTP 403 responses over the two days.
3. **Decision records.**
   - `engine.py` fills `risk.reasons` with plain reason sentences when there are no blocks. That misled T-928 and
     every reader of the table. It should store an empty list.
   - The `insight_option_evidence` reason is not stored in the decision, so the next investigation will again have to
     infer it.
4. `docs/reviews/2026-10/t928-opening-block.md` says "0 passed". The corrected figure is 47 (point 1 above).

## Tests

- New file `mia/orchestrator/tests/test_t949_option_chain_anchor.py`:
  - A chain stamped 14 s into a 20 s cycle keeps its option evidence. On the old code it was UNAVAILABLE with all
    four codes.
  - A 70 s old chain and a chain 10 s in the future are still rejected. On the old code the 70 s chain passed.
  - Against the committed `pipeline.py`, 2 of the 3 tests fail. Against the fixed one, all 3 pass.
- `pytest orchestrator/tests -k "risk or pipeline or option or t409 or contract_facts or t949"`: 757 passed,
  6 skipped.
- The full `pytest orchestrator/tests -x` run reached 67 % and then stopped at one failure unrelated to this change:
  `test_t229_dashboard::test_no_order_calls_and_lf_endings`. The cause is CRLF line endings in the working copy of
  the Desk file `ideas-view.js`, which another agent is editing.
