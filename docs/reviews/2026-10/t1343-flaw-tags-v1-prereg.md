# T-1343 flaw tags v1: pre-registration (22 Oct 2026, written before any scoring)

Definitions version `flaw_tags/1`. Cuts live in `mia/config/alert_review.yaml` (`tags`), all **UNCALIBRATED**: no
primary source. They were chosen before any tag was scored. Changing a cut changes the tag version
(`flaw_tags/1@<hash of the cuts>`), and rows of the old version are kept, never rewritten. The definitions describe
how each alert is labelled for review. They are not trading values and gate nothing. No rule changes from a tag
until the owner approves a change through a ticket (phase 2, T-1346).

Unit: one LIVE entered idea of the session, taken from the paper ledger (`provenance = LIVE`). Its entry event is the
first `ACTIVATED` / `NEW_IDEA` event that is not void. Its exit event is the first terminal event (`store.TERMINAL`) at
or after the entry. Status per tag:
- **TAGGED**: the flaw is present.
- **CLEAR**: checked and absent.
- **UNAVAILABLE**: an input is missing, and the reason names it. A missing input is never CLEAR.

Bars: the archived 1-minute bars of the underlying (`minute_history`), resampled to 5 minutes from 09:15 IST.
Which 5-minute bar is the entry bar:
- A staged idea's event time is the trigger minute, so its entry bar is the 5-minute bar that holds that minute.
- Every other family stamps its entry at the 5-minute bar's close, so its entry bar is the bar that ends then.
- Direction: a long PE or short CE is bearish (`paper_replay.direction`).

| Tag | Definition | Cut |
|---|---|---|
| WICK_ACTIVATION | The entry bar's extreme broke the range of the `wick_range_bars` completed 5m bars before it (the low for bearish, the high for bullish), and a 5m close came back inside that range on the entry bar or within `wick_reclaim_bars` bars after it (`underlying_reclaim`). | 10 bars, 2 bars |
| PREMIUM_ONLY_TRIGGER | The entry rule is a premium trigger (`level_inputs.entry_rule = last_5m_high`, or a "premium high" reason), and the entry bar made no new session extreme beyond everything before it. | none |
| LEVELS_OUT_OF_SCALE | Ratio = (`stop_atr` x stored daily `atr`) / ATR(`atr_period`) of the 5m bars before the entry bar (Wilder, `market_contracts.indicators.atr`). The ratio is stored. | ratio > 3.0 |
| RR_FAIL_SHOWN | The entry event's stored `risk_gate_at_entry.failed` contains `risk_reward`, and its notify-log row has `shown = 1`. | none |
| REGIME_UNMAPPED | The entry event's regime `canonical` is `UNMAPPED`. | none |
| LATE | The entry event carries MIA's own `late_detection` (seen after the 90 s target). | none (MIA's own label) |
| VERY_OLD_ENTRY | The entry was seen more than the cut after its bar (`late_detection.seconds`, else detected_at - bar_time). | 15 min |
| REPEAT_ALERT | The idea is a later member of a successor chain (`store.successor_id`), an earlier member's entry was shown, and this member's entry was shown too. | none |
| STALE_INPUT | Any of: backtest-gate data stale (`REGIME_STALE` / `VIX_STALE`); the regime snapshot older than the cut at detection; the first-shown quote older than the cut or missing a quote. UNAVAILABLE while the first-shown snapshot is never written (T-1345). | 300 s |
| CHASED_FILL | The owner's trade matched to the shown idea (`personal_match`, SESSION_MATCH: same contract and side, opened in the session after the alert, exactly one each; the stored links are broken, T-1044) filled more than the cut past MIA's entry. The reward:risk from the fill is stored. | 5 % |
| EXIT_DETECTED_LATE (HARD_TO_EXIT) | The exit event was seen more than the cut after its bar. | 10 min |
| EXIT_ILLIQUID (HARD_TO_EXIT) | The recorded two-sided quote nearest the exit's detection (within 60 s) had a spread above the cut, as a percentage of the mid. | 5 % |

Outcomes (board only): the paper ledger's LIVE rows, counted once per successor chain. The chain's outcome is its
newest member that has a ledger row. A chain is TAGGED if any member is TAGGED. Statistics come from
`paper_scores.score_cell`, with `validation.yaml reporting.min_n` (30). Below that, the board shows counts only: no
rate, no interval, no rupees. The board shows 12 tags (13 from `flaw_tags/2`) side by side and does not adjust its intervals for multiple
comparisons. A tag's association with an outcome is not its cause.

Known gaps (UNAVAILABLE, never CLEAR):
- The first-shown quote snapshot is never written (T-1345).
- Intraday families store no `stop_atr`, so LEVELS_OUT_OF_SCALE cannot be checked for them.
- The 5-minute ATR is not stored at entry.
- An open idea has no exit yet.
- The Tracker read lists closed trades only, so an open position is not matched until it closes.

## Addendum 22 Oct 2026: definitions `flaw_tags/2` (T-1351)

Written before any scoring of the new tag. Version 2 adds one tag; the 12 v1 definitions and every cut are unchanged.
Rows stored under `flaw_tags/1` are kept, never rewritten. The board shows the current version only, so a session
shows on it again once the batch job has re-tagged it under v2.

| Tag | Definition | Cut |
|---|---|---|
| REENTRY_AFTER_STOP (REPEATS, SELECTION) | An earlier idea of the same session on the same contract (an option: the same underlying, side and CE / PE; a stock: the same symbol and side) had a `STOP_HIT` or `TRAILING_STOP_HIT` at or before this idea's first event. The latest such idea, its stop time, entry and exit are stored. UNAVAILABLE when the idea's payload or events were not stored. | none |
