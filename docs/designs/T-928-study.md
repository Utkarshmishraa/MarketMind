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
