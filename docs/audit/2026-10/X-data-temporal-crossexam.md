# X: Data/temporal cross-examination of C1 and C7 (final adversarial round, 6 Oct 2026)

Reviewer: X (data/temporal), independent of the earlier reports. Code audited at c2a4309 (`git show`). HEAD and the deployed /opt/marketmind/mia are now at 93f2df0 (WIP). `staged.py` is byte-identical in both (sha256 18f68014055e996d), and `git diff c2a4309 93f2df0` shows no change to ideas/, candles.py, pipeline.py or indicators.py, so the deployed-code runs below test the audited logic.
Data: the dev WSL stores, read-only. The 5070 Ti live machine is NOT reachable: every "live store" number below comes from the dev machine's LIVE-mode store.
Tools and outputs: `docs/audit/2026-10/tools/X-data/` (x1..x9 `*.py` and `*.out.txt`; NSE circular PDFs and their extracted text). Runner: `scripts/.tmp_Xdata*.sh`. `.tmp_X.sh` is in use by another agent and was left alone.

## Verdict summary

| Item | Verdict | One-line reason |
|---|---|---|
| E-001 closing auction | AGREE WITH CORRECTION | Primary NSE text confirms the CAS and the 15:40 derivatives close. Corrections: the cited P4 circulars only give mock-session times; the PDC defect existed before 3 Aug; the index close is written into the 15:29 bar after 15:30. |
| A-001/C-002 index volume | AGREE | Kite's WebSocket index packet has no volume field, so the zero volume is not a history-only artefact. No NIFTY FUT minute history exists for replay. |
| F-002/H-001 forming bar | AGREE | No closed-bucket guard exists. The 1m forming bar is dropped but the 5m bucket is not. Reproduced on 1 Oct. |
| F-013/K-011 staged whole-day | AGREE WITH CORRECTION | 1 Oct reproduced exactly (19 of 185). The 10.1% counts only replay-WATCH vs live-AT; all live-vs-replay first-stage differences are 47 of 405 (11.6%). |
| C-001/K-010 EMA200 | AGREE | Re-derived exactly: max 25.92, p95 15.77, 1.57% flips. The seed still carries 36.8% weight. |
| K-003/K-004 store contamination | AGREE WITH CORRECTION | `detected_at`/`bar_time` columns exist, but all 1,662 rows are NULL. There are 249 past-dated inbox items (not 245), and they sat PENDING for 1.1-6.9 h before the T-229 migration lapsed them. The root cause (the live slow pass re-simulates 15 past sessions) is still in c2a4309. |
| J-001 stale stats | AGREE (+ extra) | The file mtime (03:22:52 IST, 5 Oct) predates the rule commit 78f1889 (07:20 IST). The hold-out is also entirely post-CAS while development is mixed. |
| C7 replay parity | AGREE WITH CORRECTION | The 41/43 match is real for in-session detections. But 5 Oct ran pre-c2a4309 code mid-session, and the one future-stamped IDEA_EXPIRED (-281 min) is a separate bug that c2a4309 fixed. |

## (a) E-001: closing auction

**Primary sources read in full** (downloaded from nsearchives.nseindia.com; text in tools/X-data/*.txt):
- **NSE/CMTR/74466** (29 May 2026, Trading Modalities):
  - CAS is "a separate session of 20 minutes from 3:15 pm to 3:35 pm".
  - Phases: reference price/transition 15:15-15:20; order entry 15:20-15:25; limit-only 15:25-15:30 with random close in the last 2 min; matching and confirmation 15:30-15:35; transition 15:35-15:50; post-close 15:50-16:00.
  - Applies to stocks with derivatives "in any of the Exchanges". It is waived on a scheme-of-arrangement ex-date or an index circuit halt.
- **NSE/FAOP/74467** (29 May 2026): equity derivatives Normal Market close 15:40. The F&O close price is the VWAP of 15:10-15:40. Effective 3 Aug 2026.
- **NSE/CMTR/73362** (SOP, 18 Mar 2026):
  - The CAS reference price is the VWAP of 15:00-15:15. The CAS price band is ±3%. Stock-futures bands are re-anchored 15:15-15:40 and options are unchanged 09:00-15:40.
  - Index dissemination during CAS (sec 6.5): the "actual index value" uses "LTP of CTS" for CAS stocks, so an index made only of CAS stocks is frozen from 15:15. An "indicative index close" uses indicative equilibrium prices.
  - FAQ Q29: the ICP field is 0 for CAS tokens 15:00-15:15 and carries the indicative equilibrium price during CAS.
- **CMTR75479 / FAOP75472** (30 Jul 2026, the ledger's P4): these are mock-session timetables (1 Aug, three sessions). They only confirm the live go-live date of 3 Aug. Their CAS times (for example 15:20-15:30 in mock session 3) are NOT the live times. The ledger cites these two as the source of the live timings; the correct live sources are 74466/74467.

**Data re-derivation** (x1, seed 20261006: 10 random stocks + 5 indices, minute_history):
- 9 of 10 stocks have 375 bars on all 23 pre-CAS days. Their last bar moves from 15:29 to 15:14 with 360 bars on all 44 post-CAS days.
- SAGILITY has 375 bars on 17 post-CAS days and 360 on 27. Its CAS eligibility changed mid-period, probably when derivatives were introduced. **CAS membership is per symbol per day, not a static list.** Every proposed fix must key on a dated eligibility table.
- Sum of 1m volume divided by daily volume: pre-CAS median 0.997, post-CAS 0.957-0.992. The auction volume (about 1-4%) is absent from the minute data.
- NIFTY 50, BANK and FIN SERVICE have 597 of 616 bars flat at 15:15-15:28. METAL and PHARMA have 0 flat bars, because they have non-CAS constituents (SOP 6.5.2.1). This confirms the mechanism, not just the pattern.

**Correction 1 (anchoring):** the previous-close mismatch is not only a CAS effect.
- Daily close vs last 1m close >0.3%: 15.1% of symbol-days pre-CAS vs 38.9% post (E's own out_dayvsmin.txt).
- The pre-CAS NSE close was already the 30-minute VWAP, not the last trade.
- So any "PDC = last 1m close" logic was wrong before 3 Aug too; CAS made it about 2.5x worse.

**Correction 2 (new look-ahead):**
- Post-CAS, the NIFTY day close equals the 15:29 1m close exactly on 44 of 44 days (pre-CAS: 1 of 23; x8).
- Kite writes the official close, which is determined from the auction at 15:30-15:35, into the 15:29 bar. A historical replay that treats the 15:29 bar as known at 15:30 uses information published up to about 5 minutes later.
- A live tick consumer that drops ticks at or after 15:30 never sees it.
- The live and replay last-index-bar values therefore differ by construction.

**Unverified:** what Kite's live WebSocket sends for CAS stocks and indices during 15:15-15:35 (indicative price in LTP? no ticks?). There are no recorded ticks for that window.

## (b) A-001 / C-002: index volume

- Kite Connect WebSocket docs (https://kite.trade/docs/connect/v3/websocket/): the index packet is 28/32 bytes: token, LTP, high, low, open, close, change, exchange timestamp. **There is no volume field.** The zero volume is therefore structural in the live tick payload too, not a property of the history cache. The pipeline uses the historical API (pipeline.py fetch on token 256265), where the cache shows 0 volume.
- No NIFTY futures minute or 5m history exists in replay_lab/data. The only FUT data are the signal-engine tick partitions `market_minds/ticks/symbol=NIFTY_50__FUT` and `NIFTY_BANK__FUT`, which E counts at 1,953 tick rows in total. `signal_engine.yaml index_volume_from: FUT` cannot be replayed historically.
- **Implication for the recommended fix:** a FUT-VWAP for the pipeline and the staged NIFTY ideas also needs a FUT history backfill. Otherwise replay stays unable to test it.

## (c) F-002 / H-001: forming 5m bucket (c2a4309)

- `to_bars` (service.py:144-146) keeps `c.is_closed`, and `parse_zerodha_candles` (candles.py:123-141) marks the trailing candle open by wall clock. So the 1m bars are closed. That is the only guard.
- `find_breakout_at` (staged.py:31-61) groups the closed 1m bars into 09:15-anchored 5m buckets and evaluates every bucket including the last, partial one.
- It returns `end = start + 5 min`, which is a future time while the bucket is partial.
- There is no count==5 check and no `end <= now` check. `simulate_staged(now=)` only uses `now` for the expiry clock (staged.py:406).
- `_five_minute_highs` claims "completed" buckets in its docstring but returns the partial one too. Its caller `plan_idea` filters `end <= at`, which only coincidentally protects it.
- **Reproduction:** x5 on 1 Oct: 13 of 22 live-only AT first stages carry a future stamp (for example ADANIGREEN CE: stamped 09:45 at clock 09:44; PNBHOUSING: stamped 13:00 at 12:59).

## (d) F-013 / K-011

- staged.py:332-333 is as stated: `find_watch(full bars)` runs first, and `find_breakout_at` runs only when no watch exists anywhere in the day.
- My own minute-by-minute walk (x5, no skipping heuristics, 1 Oct, F&O stocks): 185 rows with a first stage, 163 the same. replay-WATCH vs live-AT: 19 (9 plain, 10 future-stamped). replay-NONE vs live-AT: 2. replay-AT vs live-AT at a different time: 1 (INFY).
- This matches K's 1 Oct numbers exactly. K's 186 includes the NIFTY index row.
- **Correction:** 41/405 = 10.1% counts only the replay-WATCH/live-AT class. All first-stage disagreement is 47/405 = 11.6% (k3 output: 30 Sep 15, 1 Oct 22, 5 Oct 10).
- Of the 41, 15 are pure F-013 (no F-002 involvement), so a causal 5m fix alone does not restore parity.

## (e) C-001 / K-010: EMA200

- pipeline.py:81 `latest_closed("5m", 300)` and indicators.ema (SMA seed on the window's first 200 bars, then 100 steps). The seed's residual weight is (1-2/201)^100 = **0.368**.
- x6 (NIFTY 5m, 4,025 bars 20 Jul-5 Oct, continuous EMA with 800+ bars of burn-in): median 6.45 pts, p95 15.77, max 25.92. close>EMA200 disagrees on 63 bars (**1.57%**).
- This is identical to C's figures, obtained independently.

## (f) K-003 / K-004: live store

The dev store (`orchestrator.sqlite3`, x2-x4, x9).

**Provenance fields the auditors may have overlooked:**
- `ideas.mode`, `idea_events.mode` and `idea_scans.mode`: every row is `LIVE`. Inbox `payload.mode` is `ALERT` for all 249 past-dated items. **None of these distinguishes a replayed item.**
- `idea_events.bar_time` and `idea_events.detected_at` exist (T-252, commit 757c173, 5 Oct 22:22, written by store.py:347-354 at c2a4309). **All 1,662 stored rows have both NULL**, because they predate the code.
- K-004's "events carry no detection time" is true for the data but false for the c2a4309 code.
- `notification_inbox.received_at` and `event_at` do suffice to identify past-dated inbox rows.

**Exact count:**
- 249 past-dated IDEAS inbox rows (event date earlier than the IST received date): 211 STOCK_IDEA + 38 OPTION_IDEA. By type: NEW_IDEA 122, TARGET_HIT 71, CONVERTED 25, other 31.
- 508 past-session ideas, all written on 5 Oct, the first at 09:38 IST. Opened sessions run 15 Sep-1 Oct.
- 39 same-day items.

**Did they reach the user?**
- They were received 09:24-15:12 IST on 5 Oct as `PENDING_APPROVAL`.
- They stayed actionable until the "T-229 migration" lapsed all 249 at 16:17 IST: 1.1 to 6.9 hours later (median 6.9 h).
- 0 forwarded and `delivery_outbox` is empty, so there was no Telegram delivery. They were visible in the approval inbox only.

**Root cause, still present at c2a4309:**
- `slow_pass` simulates `sessions[-15:]` of 15m equity bars and `[-5:]` of 5m option bars (service.py:480, 501).
- `save_ideas` routes every unseen event to the inbox with no session-date check (store.py:281-370; `inbox.accept_in`).
- So any symbol that newly enters the watch set, or any store reset, repeats the 5 Oct burst.
- c2a4309's `lapse_sweeper` (api.py:209) now lapses expired ones within one sweep interval. But `stock_cutoff` keeps STOCK_IDEAs inside their N-session window PENDING, so a past-dated NEW_IDEA can still appear as actionable. Not observed (no 6 Oct pass in this store); this is a code trace.

## (g) J-001

- `backtest/stats.json` and `trades.jsonl`: mtime 2026-10-05 03:22:52 IST, `generated_at` 2026-10-04T21:52:52Z, no `split` key, costs 8be40cf52ec9.
- `git log` of stats.py:
  - fe047ae, 03:25 IST: T-190, the producing code.
  - 78f1889, 07:20 IST: "holdout excludes calibration sessions".
  - 1a76eb5, 07:50 IST, and d272289, 6 Oct 01:04 IST.
- The file has not been regenerated since. **J-001 confirmed.**
- **Extra:**
  - The MODELLED split puts development 1 Jul-7 Sep (23 pre-CAS + 26 post-CAS sessions) against a hold-out 8 Sep-1 Oct that is entirely post-CAS. The hold-out therefore also tests a different session regime (E-001).
  - Of 10,495 post-CAS trades, 21 first-touch at or after 15:15. The direct CAS effect on outcome labels is small; the PDC/ATR effect is not quantified.
- **Limit:** this is the dev machine's file; the 5070 Ti copy is unverified.

## C7

- K-008's 41/43 match on 5 Oct holds for real in-session detections: 38 of 39 inbox lags are +5 to +22 min.
- One IDEA_EXPIRED event, stamped 15:00, was received at 10:19 (-281 min). That is the T-229 RC5 bug, and the c2a4309 docstring and code fix it (staged.py:319-321, 406).
- Two caveats:
  - The 5 Oct live code differed from c2a4309: commits landed during the session (K-002), and the T-252 stamping came at 22:22. So 5 Oct is parity for older code.
  - All 132 5 Oct ideas share one `updated_at` (15:26:51 IST), so the store cannot show when each idea was first created. Only the inbox can.
- "Replay cannot reproduce a live session": AGREE. Staged (F-013/F-002), the last index bar (15:29 look-ahead, above) and the PDC basis all diverge.

## What the auditors could not see because of a shared anchor

1. "PDC wrong since CAS" was anchored on the 3 Aug change. The last-1m-close-as-PDC was already wrong before it (NSE close = 30-min VWAP; 15.1% of days >0.3%).
2. The index 15:29 bar is the official close determined after 15:30. This is a look-ahead for any replay at 15:30 and a live/replay asymmetry.
3. CAS eligibility changes per symbol per day (SAGILITY). A static "F&O = CAS" list will mis-tag days.
4. The P4 circulars quoted as the source for 15:15-15:35 are mock timetables. The live timings come from 74466/74467 (now read and confirmed).
5. FUT-VWAP, the fix for A-001, has no historical FUT series to replay against.
6. The store has provenance columns (`detected_at`, `bar_time`) that are simply unpopulated for history. The quarantine can use `notification_inbox.received_at`/`event_at` today. The root cause (re-simulating 15 past sessions in the live pass) is unaddressed at c2a4309.
7. All "live store" evidence comes from the dev machine; the 5070 Ti stores were never examined.
8. OBSERVATION, not fully traced: `find_breakout_at` has no latest-entry cutoff (only `earliest`). Replay and live produce immediate-entry first stages at 15:15 (INFY 1 Oct replay; KEI/VEDL 30 Sep live), the minute the underlying enters CAS and after `idea_expiry` 15:00. Check whether `simulate_staged` rejects these.

## Decision items (proposed, not applied)

- **D-X1:** PDC/close basis. Use the official close (Kite day bar) as the previous close, never the last 1m bar, in all eras.
- **D-X2:** Never treat the post-CAS 15:29 index bar as known before 15:35. Cap replay at 15:14 for CAS-era decisions.
- **D-X3:** Dated CAS-eligibility table per symbol, plus the session-regime table (W4).
- **D-X4:** Backfill near-month FUT minute history before adopting FUT-VWAP.
- **D-X5:** The live slow pass must not route events whose session is before today to the inbox (store them as history only, flagged). Quarantine the 249 rows by `event_at < received_at` date.

## Component trust (only the ones re-examined)

| component | purpose | implementation | reference | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Session model | session timings | bars.py, candles.py, chain.py (15:30) | NSE 74466/74467/73362 | x1, x8, primary PDFs | none for CAS | n/a | missing 15:15-15:29, index 15:29 look-ahead, PDC basis | CRITICAL | T2 | D-X1..3 |
| Index VWAP | regime factor, staged filter | pipeline.py, staged.py:50,167 | Kite WS docs (no index volume) | x8, A/C oracles | fixtures hide it | no FUT history | vacuous filter | HIGH | T2 | D-X4 |
| Staged live first stage | entry trigger | staged.py:31-61, 332-333 | causal closed bars | x5, k3 | no prefix test | parity broken | future stamp, path flip | HIGH | T3 | closed-bucket + prefix test |
| Live EMA200 | regime/trend | pipeline.py:81, indicators.ema | continuous EMA | x6 | parity test at exactly 300 | differs 1.57% | seed weight 0.37 | HIGH | T3 | longer buffer or carried state |
| Live idea store | evidence/outcomes | service.py:480, store.py:281 | point-in-time provenance | x2-x4, x9 | none | n/a | past-dated PENDING items | HIGH | T2 | D-X5 |
| Backtest stats | approval-card evidence | backtest/stats.json | clean OOS split | x7, git log | n/a | stale | in-sample hold-out, regime shift | HIGH | T1 | regenerate |
