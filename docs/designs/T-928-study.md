# T-928 study: the first 15 minutes after the open (09:15-09:30) vs the rest of the session

REPLAY DATA and RECORDED LIVE DATA, research only. No rule, setting value or behaviour changes in this study. The
owner decided on 24 Oct 2026 (~13:20 IST): keep the 15-minute opening block, label it CONVENTION, study it by replay.

## 1. Pre-registration (written 2026-10-24 13:25 IST, before any number below was computed)

Nothing in this section may change after the first scoring run; a changed question, metric, bucket or rule is a new
pre-registration with a new timestamp.

### Question

Would setups that start in the first 15 minutes of the continuous session (09:15:00-09:29:59 IST) have done worse than
setups later in the session, and is the opening tape measurably worse to trade (cost) or to read (data quality)?

### Windows (fixed)

- OPEN15 = 09:15-09:30 (the blocked window, `limits.opening_phase` = 15).
- NEXT15 = 09:30-09:45 (shown so the reader can tell an "opening" effect from a plain "morning" effect).
- REST = 09:45 to the last bar of the session in the data.

### Data (fixed)

- Recorded live sessions 15, 16, 19, 21, 22, 23 Oct 2026 (20 Oct has no session data): a read-only copy of the
  orchestrator database snapshot of 24 Oct 00:28 UTC (`backups/orchestrator.sqlite3.v4.*.bak`, copied to `/var/tmp`).
- Recorded option quote tapes `replay-data/live_sessions/<day>/option_quotes.ndjson` (bid / ask from Kite, 16, 19, 21,
  22, 23 Oct; 15 Oct has no tape).
- Cash-stock 1-minute bars `replay-data/minute_history/minute/<SYMBOL>.json`, 31 Aug - 23 Oct 2026 (37 sessions, the
  archived F&O underlyings; indices left out of the stock rows), copied read-only.
- The 10-year NIFTY 50 replay of `docs/reviews/2026-10/t928-opening-block.md` (17 Oct) is cited, not re-run.

### Metrics (fixed)

M1. Live setups: every recorded LIVE idea with an entry (`idea_outcomes` row with an entry bar time), bucketed by the
    entry bar time (IST). Per bucket: n, T1-before-stop rate (first outcome TARGET_1 before STOP) with a Wilson 95 %
    interval, mean realised R with a 95 % session bootstrap (`replay_lab.baseline.expectancy_interval`), and how many
    sessions contribute. Expectation: OPEN15 is small or empty, because the staged lane starts at 09:45 and the NIFTY
    engine blocks it; a near-empty bucket is reported as "no evidence", never as a result.
M2. Every-bar stock baseline (no signal, the T-634 frame scaled to 1-minute data): at every 5-minute boundary open of
    each stock, a long and a short; stop = 1 x the mean 1-minute true range of the previous session x sqrt(15)
    (a 15-minute ATR proxy, no look-ahead); target T1 = 1 x the same distance; exit at the session's last bar if neither
    is hit; stop counted first when one bar touches both. Per bucket and side: n, T1-before-stop rate (Wilson 95 %),
    gross mean R with a 95 % session bootstrap. No costs (the cost question is M3), so this measures direction and
    noise only.
M3. Cost proxy (slippage): option quote spread = (ask - bid) / mid, quotes with bid > 0 and ask >= bid only, one quote
    per contract per minute (the latest). Per bucket: n quotes, median and 90th percentile spread %, per session and
    pooled. Bucketed by the quote's own timestamp.
M4. Data quality of the first candles (stock 1-minute bars): per bucket, (a) the share of expected minutes missing,
    (b) the share of bars with zero volume, (c) the median ratio of a bar's high-low range to that stock's median
    1-minute range over the same session (the noise ratio; 1.0 = a typical minute), (d) the opening gap: |09:15 open -
    previous close| / previous session's mean daily range, reported once per stock-session.

### Decision rule (fixed before looking)

1. A bucket with n < 30 (M1) is flagged "too small to decide" (`config/validation.yaml reporting.min_n` = 30).
2. "The data supports keeping the block" if any of: (i) M2 OPEN15 gross mean R is below REST for both sides with
   non-overlapping 95 % intervals; (ii) M3 OPEN15 median spread is >= 1.5 x the REST median on at least 4 of the 5 tape
   sessions; (iii) M4 noise ratio in OPEN15 >= 1.5 x REST.
3. "The data argues for revisiting the block" only if M1 OPEN15 has n >= 30 with mean R above REST and non-overlapping
   intervals AND M3 shows OPEN15 spreads within 1.2 x REST. Anything else: "no change; the block is a CONVENTION with no
   measured edge either way".
4. The block stays a CONVENTION in any case: a replay of a few weeks is not a primary source. The owner decides.

## 2. Results (run 2026-10-24 14:05 IST; commit of the pre-registration: 0be119f9)

Tool: `python -m replay_lab.studies.opening_window_study --db <copy> --data-dir <copy> --out opening.json` (new,
`core/replay_lab/studies/opening_window_study.py`; 23 s, 0.36 GB peak). It read copies in `/var/tmp` only; Kite was
never contacted; nothing was written to any live store.

### M1: live setups by entry time (15-23 Oct, 6 sessions, 463 entries, all lanes)

| Entry | Entries | With a result | Lanes | T1 before stop (Wilson 95 %) | Mean realised R (95 %, session bootstrap) |
|---|---:|---:|---|---|---|
| 09:15-09:30 | **0** | 0 | - | - | - |
| 09:30-09:45 | 26 | 25 (small) | stock BREAKOUT 19, PULLBACK 7 | 23 % (8-50 %) | -0.36 (-0.71 to -0.07) |
| 09:45 onwards | 437 | 281 | staged, intraday option, stock | 62 % (56-67 %) | +0.14 (-0.09 to +0.39) |

No live idea of any lane entered in 09:15-09:30, so the recorded live data has **no evidence** about setups in the
blocked window (the staged lane starts at 09:45 and the NIFTY engine blocks it). The 09:30-09:45 row is below the
30-trade minimum and is shown only as a lead (see section 3).

### M2: every-bar stock baseline (213 F&O stocks, 36 sessions 1 Sep - 23 Oct, no costs)

| Entry | Side | n | T1 before stop (Wilson 95 %) | Gross mean R (95 %, session bootstrap) |
|---|---|---:|---|---|
| 09:15-09:30 | long | 22,893 | 44.7 % (44.1-45.3) | -0.106 (-0.192 to -0.028) |
| 09:30-09:45 | long | 22,893 | 49.7 % (49.1-50.4) | -0.004 (-0.117 to +0.105) |
| 09:45 onwards | long | 503,826 | 39.2 % (39.1-39.4) | -0.099 (-0.164 to -0.032) |
| 09:15-09:30 | short | 22,893 | 53.0 % (52.4-53.7) | +0.061 (-0.017 to +0.146) |
| 09:30-09:45 | short | 22,893 | 50.2 % (49.6-50.9) | +0.004 (-0.105 to +0.117) |
| 09:45 onwards | short | 503,826 | 48.9 % (48.8-49.0) | +0.098 (+0.031 to +0.163) |

The longs lose and the shorts gain in every window: the sample is a falling market, and that drift is the whole
signal. The opening window is not worse than the rest of the day for either side (the intervals overlap; longs
-0.106 vs -0.099, shorts +0.061 vs +0.098). What does differ is how fast a trade resolves: in 09:15-09:30 a 15-minute-ATR
stop or target is hit far more often within the day (a long's target is the short's stop at the same entry, so long T1 + short T1 is about 1 minus the share of time
exits: about 98 %, so about 2 % time exits, vs about 88 %, so about 12 %, later), because the
opening minutes move much more (M4).

### M3: option quote spreads, (ask - bid) / mid, one quote per contract per minute

| Session | 09:15-09:30 n / median / p90 | 09:30-09:45 n / median / p90 | 09:45 onwards n / median / p90 | Open / rest |
|---|---|---|---|---:|
| 16 Oct | 0 | 9 / 1.2 % / 47.9 % | 4,711 / 2.1 % / 4.6 % | - |
| 19 Oct | 0 | 0 | 657 / 2.6 % / 4.9 % | - |
| 21 Oct | 4 / 1.5 % / 1.6 % | 24 / 1.7 % / 2.3 % | 2,569 / 2.2 % / 4.0 % | 0.68 |
| 22 Oct | 4 / 2.4 % / 2.7 % | 25 / 3.1 % / 7.6 % | 39,297 / 2.5 % / 24.6 % | 0.95 |
| 23 Oct | 32 / 6.9 % / 31.5 % | 113 / 3.9 % / 12.7 % | 36,436 / 2.0 % / 4.8 % | 3.51 |
| pooled | 40 / 4.5 % / 31.5 % | 171 / 3.5 % / 9.9 % | 83,670 / 2.2 % / 8.8 % | 2.03 |

The quote tapes record only the contracts of live ideas, and almost none are quoted before 09:30 (40 quotes in five
sessions), so the spread evidence for the window is thin. Where it exists the opening spread is about twice the rest of
the day pooled (4.5 % vs 2.2 %), driven by 23 Oct (3.5 x); 21 and 22 Oct had 4 quotes each.

### M4: first-candle data quality (stock 1-minute bars, 213 stocks, 36 sessions)

| Window | Missing minutes | Zero-volume bars | Bar range / the stock's median minute (median, p90) |
|---|---:|---:|---|
| 09:15-09:30 | 0.0 % | 0.01 % | **2.42**, 6.40 |
| 09:30-09:45 | 0.0 % | 0.06 % | 1.53, 3.17 |
| 09:45 onwards | 0.0 % | 0.14 % | 1.00, 2.00 |

Opening gap, |09:15 open - previous close| / previous session's high-low range: median 0.15, p90 0.47 (7,631
stock-sessions). The archived bars are complete (no missing minutes, almost no zero-volume bars), so "bad data" is not
the issue; the issue is that a typical opening minute moves 2.4 times as much as a typical minute of the day.

### Against the decision rule

- (i) M2 OPEN15 below REST for both sides with non-overlapping intervals: **not met**.
- (ii) M3 OPEN15 median spread >= 1.5 x REST on at least 4 of 5 tape sessions: **not met** (met on 1 of the 3
  sessions that had any opening quote; 2 sessions had none). Too few quotes to decide.
- (iii) M4 noise ratio in OPEN15 >= 1.5 x REST: **met** (2.42 vs 1.00).
- Rule 3 (revisit the block) needs >= 30 live OPEN15 setups: there are 0.

Verdict under the pre-registered rule: **the data supports keeping the block**, on the noise criterion alone. The
setups themselves are not shown to be worse in the window (no live setups there; the every-bar baseline is no worse).

## 3. Recommendation for the owner

1. Keep the 15-minute block as it is, labelled a house CONVENTION (done: `limits.opening_phase` in
   `core/config/settings_registry.yaml` records your 24 Oct decision and this study). What supports it is that the first
   15 minutes are about 2.4 times as jumpy per minute as the rest of the day, and option spreads look wider then (thin
   evidence). What does not support it: there is no evidence that trades started in those minutes lose more, and the
   17 Oct 10-year NIFTY replay found the same (opening longs worse, opening shorts better, no overall edge either way).
2. The block costs nothing today: no live idea of any lane wanted to enter before 09:30 on the recorded sessions.
3. Worth a separate look, not a rule change (below 30 trades): the 26 stock ideas that entered 09:30-09:45 did poorly
   (mean -0.36 R, T1 23 %), while ideas after 09:45 averaged +0.14 R. If this holds as more sessions are recorded, the
   question is about the stock lane's first half hour, not about this block.
4. Re-run (same tool, same rules) when the quote tapes cover at least 10 sessions with opening quotes, to settle the
   spread criterion.

Limitations: the every-bar baseline is a no-signal proxy on a 36-session falling market, without costs; the stop is a
15-minute ATR proxy from the previous session's 1-minute bars; the quote tapes cover only live ideas' contracts; the
live sample is 6 sessions. The NIFTY index engine itself cannot be replayed point-in-time (as in the 17 Oct report).
