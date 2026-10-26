# Today's idea alerts and what happened after (Mon 26 Oct 2026, READ-ONLY, ONE DAY)

**One session, in-sample.** Every number below comes from one trading day, and the same day was used to pick the
patterns. Nothing here is a validated rule. Each proposal needs a pre-registered replay (R-111 / R-112 method) before
any code. Decision support only: nothing places, modifies or cancels an order. No Kite call, no secret read, no write.

## 0. Sources and method

- Ideas and their events: `GET /mia-backend/orchestrator/api/orchestrator/ideas?mode=live&session=2026-10-26&events=full`
  (122 ideas; every event with time and price). Outcomes: `GET .../session-outcomes?date=2026-10-26` (system exit,
  MFE / MAE over the idea's life).
- Price path after the alert: the recorded Kite quote tape, `GET .../quote-tape/book?session=2026-10-26&symbol=&at=`,
  sampled every 30 s from the entry alert to +60 min (about 9,400 reads, one worker, 14:55-15:20 IST). LTP for the
  excursions, bid / ask for the spread, OI at the alert. Today's underlying 1-minute bars are not archived yet, and the
  decisions / live-signals containers could not be read (docker exec was refused as a production read). Underlying-side
  checks therefore use the spot and level stored on the idea events.
- Owner / tester trades: `GET /mia-backend/tracker/api/tracker/personal/trades?from=2026-10-26&to=2026-10-26`
  (24 closed legs at 15:20; no open leg left). Each is joined to the idea on the same contract whose first card came
  before the fill.
- Paper outcome per lot: the idea's own system exit (trailing plan), or the tape bid at 15:15 (the plan exit) when the
  idea was still open. Costs: statutory charges per `config/costs.yaml`, plus the R-111 measured half-spread per side
  (stock options 0.87-1.35 % by premium bucket, index 0.12-0.24 %), on entry and on exit.
- "NIFTY at alert" is the intraday regime the gate recorded on the alert (live NIFTY 5-minute snapshot) and how it
  aligns with the idea. "First 0.25R move" says whether the premium touched +0.25R or -0.25R first after the alert.
  R = idea entry - idea stop (premium).

## 1. Totals

| | Count | Result |
|---|---|---|
| Ideas raised | 122 (119 option, 3 cash PULLBACK) | events: IDEA 78, WATCHLIST 63, ACTIVATED 55, APPROACHING 42, NEW_IDEA 6 |
| Entered (ACTIVATED / NEW_IDEA) | 61 (58 option, 3 cash) | the backtest gate HELD 52 of the 58 option entries (negative expectancy); 6 UNPROVEN; the 17 after 12:27 were also PAPER ONLY |
| Option entries, paper, measured costs | 58 | **25 win / 33 lose. +21,162 Rs over 58 one-lot trades = +2.25 R in total (+0.04 R per idea); median idea -0.10 R** |
| ... closed by the system | 26 | +17,772 Rs |
| ... marked at the 15:15 bid | 32 | +3,390 Rs |
| Top 5 winners | 5 | +43,400 Rs. The day's total rests on five large-lot winners (LAURUSLABS CE, ZYDUSLIFE PE, ATHERENERG CE, DRREDDY CE, GLENMARK CE) |
| Not entered | 61 | 35 were APPROACHING-only notices (29 expired); 23 IDEA cards were cancelled or expired before they triggered |
| Owner / tester trades | 24 closed | **+2,186 Rs net.** NIFTY 12 legs +4,358 (calls +13,930, puts -9,572; none followed an MIA idea). Stock options 12 legs -2,172 |
| ... entered after an ACTIVATED idea | 8 | +891 Rs. The plan for the same 8 ideas lost -8,924 Rs per lot, so the owner's quick exits beat the plan |
| ... bought an IDEA card BEFORE its trigger | 4 | **-3,064 Rs** (ASIANPAINT, KOTAKBANK, LT, HDFCBANK, each bought 4-9 % below the "buy above" price; 2 of the 4 never triggered) |

On the system's own paper the alerts were about break-even today. The size of the result was lot-size luck. The owner
lost money in three places:
- NIFTY puts while NIFTY was rising: -9,572.
- Stock-option cards bought before they triggered: -3,064.
- Stock entries that reversed at once: BANKINDIA -3,838, plus POWERGRID and IREDA.

## 2. Patterns (one day)

| Pattern | Ideas | Win | Paper Rs | R |
|---|---|---|---|---|
| **Premium went -0.25R before +0.25R after the alert** ("enters, then reverses") | 29 of 55 with tape | 8 | **-33,429** | -9.08 |
| Premium went +0.25R first | 26 | 17 | +59,545 | |
| Below the entry 3 minutes after the alert | 26 of 55 | 10 | -20,079 | -5.64 |
| Reversed within 15 min (MAE >= 0.3R, MFE < 0.3R) | 16 | 5 | -21,662 | |
| **PE ideas** (NIFTY rose from about 22,410 at 09:25 to about 22,700; previous close 22,600) | 21 | 5 | **-23,061** | -7.33 |
| CE ideas | 37 | 20 | +44,223 | +9.58 |
| Gate-recorded NIFTY regime AGAINST the idea | 13 | 5 | -1,864 | -0.36 |
| **Premium under Rs 10** (cost and tick trap) | 14 | 3 | **-16,407** | -5.61 |
| Premium Rs 10 or more | 44 | 22 | +37,569 | +7.86 |
| Entry 10:00-10:30 | 11 | 3 | -4,278 | -2.34 |
| Ask more than 2 % above the entry at the alert ("late") | 17 | 10 | +28,631 | |
| Underlying more than 1 % past the broken level at the alert | 11 | 4 | +462 | |
| Spread > 2 % at the alert | 27 | 14 | +20,538 | |
| OI under 250 lots at the alert | 33 | 19 | +39,045 | |
| STAGED_BREAKDOWN family | 19 | 5 | -19,919 | |
| STAGED_BREAKOUT family | 36 | 20 | +46,382 | |
| INTRADAY_BREAKOUT / BREAKDOWN | 3 | 0 | -5,301 | |

How to read it:

1. **The owner's complaint is real and shows in the numbers.** In 29 of the 55 entries with tape, the premium moved a
   quarter-R against the buyer before it moved a quarter-R in favour. Those 29 lost 9 R together. 26 were below the
   entry three minutes after the alert. The entry fires when the premium touches "last 5-minute premium high + 1 tick"
   (staged `entry_rule: last_5m_high`). So the alert fires on a premium spike to a local high, and the spike often
   fades. The underlying side is a close-based hold (15 minutes beyond the previous-day extreme). The "spike into the
   level" is therefore on the premium, not on the underlying.
2. **Ideas on the wrong side of the day's market lost.** NIFTY trended up all day after 09:30. Puts lost 7.3 R and calls
   made 9.6 R. The gate's own "against the regime" label caught little (13 ideas, -0.4 R), because the 5-minute regime
   flipped three times today. On this day a session-level reference (NIFTY vs its open or VWAP) separates winners from
   losers better.
3. **Cheap premiums lose to costs.** Under Rs 10: 3 wins out of 14, -5.6 R. Measured stock-option costs are about
   2-2.7 % of the premium per round trip, plus fixed brokerage. On a Rs 2-6 premium one tick is 0.2-2.5 %.
4. **Late entries and thin books did NOT explain today's losers.** Late entries (ask > entry + 2 %) and thin contracts
   (OI < 250 lots, spread > 2 %) did better on paper. Caution: paper fills at the recorded bid / LTP plus a median
   half-spread. A real order in a thin book fills worse (7 of 9 traded contracts failed the OI / spread check within
   seconds, T-2001). Do not loosen the liquidity rules on this evidence.
5. **The owner's real stock-option losses came from buying before the trigger and from very late entries, not from the
   alert itself.** The 8 entries made after ACTIVATED netted +891 Rs, while the plan for those same ideas lost -8,924
   per lot. IREDA was bought 44 minutes after the alert, 12 % below the idea entry, while the premium fell toward the
   stop.
6. **The NIFTY trades were the owner's own** (no NIFTY idea was entered today). They used the 27 Oct weekly, one
   session before expiry. MIA's index rule would have picked the 3 Nov weekly (`index_min_sessions_to_expiry: 3`).

## 3. Proposed rule changes (counterfactual on today's 58 option entries; ONE DAY, in-sample, needs replay)

| # | Rule | Removed | Losers / winners removed | Kept: n, Rs, R | vs all 58 (+21,162 Rs, +2.25 R) |
|---|---|---|---|---|---|
| 1 | **Premium floor Rs 10** for stock-option ideas: no idea when the chosen contract trades under Rs 10 (try the next strike towards the money instead) | 14, -16,407 Rs, -5.61 R | 11 / 3 | 44, **+37,569, +7.86 R** | +16.4k, +5.6 R |
| 2 | **Session-direction gate**: CE only while NIFTY is above its session open (or VWAP) at the alert minute, PE only below (R-111 lever O; replay-tested so far only as a worst-day cap). Today's proxy: CE only | 21, -23,061, -7.33 R | 16 / 5 | 37, **+44,223, +9.58 R** | +23.1k, +7.3 R |
| 3 | **Activation confirmation**: enter only if the premium is still at or above the entry 3 minutes after the trigger (or after a closed 1-minute premium bar above it), at that later price | 29 skipped (-25,033, -7.23 R) | 19 / 10 | 29, +20,607, +2.80 R | Same rupees, +0.55 R, **half the alerts and 19 fewer losers**. The later entry cost about 25k on fast winners. R-111 found 5- and 15-minute *underlying* confirmations worse on MODELLED, so this is the most uncertain rule |
| 4 | **No entry before the trigger, none long after it** (owner process, advisory, D-006): the IDEA card says plainly "not triggered: do not buy below X"; a trade 10+ minutes after the alert or below the idea entry gets a "late / below entry" warning | owner trades: the 4 pre-trigger legs + IREDA | 5 losers / 0 | owner stock legs -2,172 -> about +1,900 | +4.1k on the owner's own day |
| 5 | Rule 1 + the gate-recorded "not AGAINST" label (no new data needed) | 27, -18,271, -5.97 R | 19 / 8 | 31, +39,433, +8.22 R | +18.3k, +6.0 R |

Rules 1 and 2 together have the strongest one-day evidence, and they are the cheapest to replay (the replay already has
both inputs). None of them makes the historically negative families positive on its own (R-111: no variant passed its
holdout). What they decide is which of today's ideas reach the owner. Thresholds are UNCALIBRATED.

## 4. Index ideas: why NIFTY / BANKNIFTY ideas are rare

Index ideas per session (ideas store):

| Session | Index ideas |
|---|---|
| 16 Oct | 0 |
| 19 Oct | 0 |
| 20 Oct | 0 (no ideas at all that day) |
| 21 Oct | 0 |
| 22 Oct | 2: NIFTY 22700PE stopped; BANKNIFTY 54700PE cancelled |
| 23 Oct | 3: BANKNIFTY 54300PE trailed; NIFTY 22600PE stopped; NIFTY 22700CE approach expired |
| 26 Oct | 1: NIFTY 22500PE, APPROACHING at 09:25 only, expired 14:23 |

The staged rule for an index (`config/ideas.yaml staged`, `staged.find_watch` / `first_stage`):
- A 1-minute close beyond the **previous-day high (CE) or low (PE)**.
- Held for **15 minutes**.
- Between **09:45 and 14:30**.
- Then a 6 % premium pullback and a touch of the last 5-minute premium high.

An index has **no "at" (volume) path** (it has no volume) and no VWAP check.

What blocked them today (Desk `GET .../desk/watch` `index_why_none`, read at 15:05):
- **BANKNIFTY**: the previous-day (23 Oct) range was 53,942-54,991 (1.9 % wide). Today it traded 53,778-54,390. It
  closed below the 23 Oct low (state BROKEN) but no watchlist formed, so either the 15-minute hold or the 09:45 start
  failed. The break was early and recovered (BANKNIFTY ended flat at about 54,282). Telling which of the two failed
  needs today's index bars.
- **NIFTY**: the trigger low was 22,372 (the 23 Oct low). The 09:25 APPROACHING notice was 0.14 ATR away from it, but
  that was before the 09:45 start. NIFTY then rallied about 300 points to about 22,700, which is still inside the
  23 Oct range (23 Oct opened near 22,726, under a 22,785 level). After 09:45 it never closed beyond either
  previous-day extreme.
- **Per-condition counts are not recorded.** No read API or store row keeps how often each condition failed (previous-day
  extreme not closed beyond / hold < 15 min / outside 09:45-14:30 / no pullback / contract), and the decisions log
  could not be read here. That gap is worth a ticket: write a per-index, per-condition near-miss row on each pass, so
  "why no index idea" can be counted.

The structural reason: an index's previous-day range is usually wider than a normal day's move. Today NIFTY moved about
1.4 % and stayed inside a range it never left. So a previous-day breakout fires only on index trend days, roughly once
in 3-4 sessions.

Would a looser rule have produced profitable index ideas today? **Probably yes on the call side, but this cannot be
proven here.** An opening-range (09:15-09:45) breakout on NIFTY would have pointed to calls on a day NIFTY rose about
300 points. The owner's own NIFTY calls made +13,930 Rs (8 legs) while the puts lost -9,572. The exact trigger time,
entry and stop cannot be rebuilt without today's NIFTY 1-minute bars (not readable without Kite or the live-signals
container). R-112 also found NIFTY rules about zero after costs (holdout +266 Rs on 26 trades, not proven). This is one
day with the owner's trades as a proxy, not evidence. Recommended: a pre-registered NIFTY / BANKNIFTY opening-range
variant in the R-112 study, plus the near-miss record above.

## 5. Limits

- One day, and the patterns were found on the same day they are scored on. Rupee totals are dominated by lot size, so
  read the R column.
- Paper fills use the tape LTP / bid plus the median half-spread; real fills in thin books are worse. Three ideas
  (CIPLA 1360CE, CONCOR, 360ONE) had no tape samples. Their paper result is the system exit with measured costs.
- Open ideas are marked at the 15:15 bid (49 of the 59 marks were fresh; 10 were up to 3 minutes old).
- The regime label is the gate's 5-minute NIFTY snapshot at the alert. NIFTY's session series was not available.
- The owner-trade join is by contract and time (the first card before the fill). Most trades had no explicit link.

## 6. Every alert, one row each

Entered ideas first (option and cash), then the ideas that were never entered, then the owner / tester trades.

| # | Alert (entry) IST | Contract | Family | Side | Entry / Stop / T1 | R:R T1 | Gate | Spread % / OI lots at entry | Ask vs entry % | NIFTY at alert | First 0.25R move | MFE/MAE 30m R | MFE/MAE 60m R | T1 or stop first (60m) | Idea outcome (system) | Paper net Rs/lot, measured costs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 09:45 (card 09:45) | BSE26NOV3350CE | S_BREAKOUT | CE | 139.15 / 117.15 / 154.35 | 0.69 | HELD neg. | 1.21 / 246 | -1.01 | TREND_DOWN (against) | UP 2m | 1.48 / -0.05 | 1.51 / -0.05 | T1 8m | T1_BEFORE_STOP TRAILING_STOP_HIT | +4,102 |
| 2 | 09:45 (card 09:45) | GRWRHITECH | PULLBACK | BUY cash | 7256.00 / 6736.50 / 7515.50 | 0.50 | unproven family | - / - | - | TREND_DOWN (against) | no tape (cash) | - / - | - / - | no tape (cash) | OPEN | - |
| 3 | 09:48 (card 09:46) | BANKINDIA26NOV125PE | S_BREAKDOWN | PE | 4.41 / 3.69 / 4.91 | 0.69 | HELD neg. | 2.47 / 261 | 2.04 | TREND_DOWN (with) | DOWN 4m | 0.21 / 1.36 | 0.21 / 1.36 | STOP 6m | STOP_FIRST STOP_HIT | -4,369 |
| 4 | 09:55 (card 09:54) | CIPLA26NOV1350CE | S_BREAKOUT | CE | 43.55 / 37.80 / 47.45 | 0.68 | HELD neg. | 2.45 / 228 | 4.36 | TREND_DOWN (against) | UP 0m | 1.38 / -0.25 | 1.38 / -0.25 | T1 11m | T1_BEFORE_STOP TRAILING_STOP_HIT | +1,180 |
| 5 | 09:55 (card 09:55) | JUBLFOOD26NOV410CE | S_BREAKOUT | CE | 13.90 / 11.10 / 15.85 | 0.70 | HELD neg. | 2.19 / 251 | -0.36 | TREND_DOWN (against) | UP 5m | 1.39 / 0.00 | 1.39 / 0.00 | T1 8m | T1_BEFORE_STOP TRAILING_STOP_HIT | +1,958 |
| 6 | 09:55 (card 09:55) | ZYDUSLIFE26NOV1160CE | S_BREAKOUT | CE | 43.25 / 36.70 / 47.75 | 0.69 | HELD neg. | 2.47 / 12 | -0.46 | TREND_DOWN (against) | DOWN 7m | 0.24 / 0.28 | 0.24 / 0.95 | neither | STOP_FIRST STOP_HIT | -6,736 |
| 7 | 09:57 (card 09:45) | DRREDDY26NOV1270CE | S_BREAKOUT | CE | 41.15 / 35.25 / 45.15 | 0.68 | HELD neg. | 1.33 / 211 | 0.97 | TREND_DOWN (against) | DOWN 2m | 0.19 / 0.67 | 0.33 / 0.67 | neither | T1_BEFORE_STOP TARGET_3_HIT | +6,377 |
| 8 | 10:00 (card 10:00) | SUPREMEIND26NOV3500CE | S_BREAKOUT | CE | 121.50 / 99.60 / 136.80 | 0.70 | HELD neg. | 4.13 / 95 | 1.65 | RANGE (unknown) | UP 7m | 0.58 / 0.03 | 0.58 / 0.03 | neither | STOP_FIRST TRAILING_STOP_HIT | -1,134 |
| 9 | 10:00 (card 10:00) | JINDALSTEL26NOV1040CE | S_BREAKOUT | CE | 34.85 / 28.00 / 39.65 | 0.70 | HELD neg. | 2.64 / 182 | -1.00 | RANGE (unknown) | DOWN 3m | 0.26 / 0.55 | 0.55 / 0.69 | neither | STOP_FIRST TRAILING_STOP_HIT | -1,920 |
| 10 | 10:00 (card 10:00) | IREDA26NOV105CE | S_BREAKOUT | CE | 1.80 / 1.23 / 2.23 | 0.75 | HELD neg. | 1.65 / 571 | 1.67 | RANGE (unknown) | DOWN 4m | 0.09 / 0.58 | 0.09 / 0.60 | neither | STOP_FIRST STOP_HIT | -2,814 |
| 11 | 10:06 (card 10:05) | TATACONSUM26NOV920PE | S_BREAKDOWN | PE | 23.00 / 19.75 / 25.25 | 0.69 | HELD neg. | 1.69 / 258 | 3.91 | TREND_UP (against) | UP 12m | 1.02 / 0.25 | 1.68 / 0.25 | T1 20m | T1_BEFORE_STOP TRAILING_STOP_HIT | +895 |
| 12 | 10:10 (card 10:10) | ONGC26NOV230CE | S_BREAKOUT | CE | 5.77 / 4.99 / 6.30 | 0.68 | unproven family | 1.23 / 1087 | -0.87 | TREND_UP (with) | DOWN 1m | 0.90 / 0.26 | 0.90 / 0.38 | T1 22m | T1_BEFORE_STOP TRAILING_STOP_HIT | -348 |
| 13 | 10:10 (card 10:10) | CIPLA26NOV1360CE | I_BREAKOUT | CE | 45.85 / 36.80 / 54.90 | 1.00 | unproven family | - / - | - | TREND_UP (with) | neither | - / - | - / - | neither | OPEN | -2,159 (mark 15:15) |
| 14 | 10:10 (card 10:10) | POWERGRID26NOV250CE | S_BREAKOUT | CE | 5.85 / 4.65 / 6.65 | 0.67 | HELD neg. | 1.72 / 1266 | 0.00 | TREND_UP (with) | DOWN 30m | 0.13 / 0.33 | 0.13 / 0.79 | neither | STOP_FIRST STOP_HIT | -2,576 |
| 15 | 10:15 (card 10:14) | BPCL26NOV290CE | S_BREAKOUT | CE | 9.00 / 7.30 / 10.15 | 0.68 | HELD neg. | 2.74 / 237 | 2.78 | TREND_UP (with) | DOWN 58m | 0.24 / 0.24 | 0.24 / 0.53 | neither | OPEN | -362 (mark 15:15) |
| 16 | 10:15 (card 10:15) | GLENMARK26NOV2220CE | S_BREAKOUT | CE | 71.55 / 57.35 / 81.55 | 0.70 | HELD neg. | 1.68 / 9 | 17.40 | TREND_UP (with) | UP 1m | 0.82 / -0.36 | 0.82 / -0.36 | T1 1m | T1_BEFORE_STOP | +6,240 (mark 15:15) |
| 17 | 10:15 (card 10:11) | KOTAKBANK26NOV445CE | S_BREAKOUT | CE | 10.50 / 8.55 / 11.85 | 0.69 | HELD neg. | 1.44 / 721 | 0.00 | TREND_UP (with) | DOWN 6m | 0.23 / 0.79 | 0.23 / 0.79 | neither | OPEN | -2,805 (mark 15:15) |
| 18 | 10:24 (card 10:17) | ETERNAL26NOV325CE | S_BREAKOUT | CE | 10.70 / 8.65 / 12.10 | 0.68 | HELD neg. | 0.96 / 712 | -1.87 | TREND_UP (with) | DOWN 8m | 0.24 / 0.29 | 0.27 / 0.29 | neither | T1_BEFORE_STOP TRAILING_STOP_HIT | +2,705 |
| 19 | 10:36 (card 10:35) | AUBANK26NOV870PE | S_BREAKDOWN | PE | 27.00 / 22.00 / 30.55 | 0.71 | HELD neg. | 1.95 / 280 | 5.74 | TREND_UP (against) | UP 2m | 0.90 / 0.06 | 1.00 / 0.06 | T1 20m | T1_BEFORE_STOP TRAILING_STOP_HIT | -646 |
| 20 | 10:43 (card 10:40) | GVT&D26NOV3800CE | S_BREAKOUT | CE | 155.05 / 126.45 / 175.10 | 0.70 | HELD neg. | 1.30 / 189 | 2.68 | RANGE (unknown) | UP 38m | 0.23 / 0.00 | 0.28 / 0.04 | neither | T1_BEFORE_STOP | +1,709 (mark 15:15) |
| 21 | 10:44 (card 10:36) | IDEA26NOV12CE | S_BREAKOUT | CE | 0.58 / 0.48 / 0.64 | 0.60 | HELD neg. | 3.51 / 1641 | 0.00 | RANGE (unknown) | DOWN 4m | 0.00 / 0.40 | 0.00 / 0.80 | neither | T1_BEFORE_STOP TRAILING_STOP_HIT | -1,190 |
| 22 | 10:45 (card 10:45) | SGMART | PULLBACK | BUY cash | 808.70 / 749.10 / 838.50 | 0.50 | unproven family | - / - | - | TREND_UP (with) | no tape (cash) | - / - | - / - | no tape (cash) | OPEN | - |
| 23 | 10:55 (card 10:40) | LUPIN26NOV1940CE | S_BREAKOUT | CE | 64.30 / 55.45 / 70.30 | 0.68 | HELD neg. | 3.48 / 76 | 0.08 | TREND_UP (with) | DOWN 6m | 0.07 / 0.69 | 0.07 / 0.69 | neither | OPEN | +822 (mark 15:15) |
| 24 | 10:56 (card 10:49) | CGPOWER26NOV830CE | S_BREAKOUT | CE | 33.30 / 26.75 / 37.90 | 0.70 | HELD neg. | 1.07 / 191 | -1.05 | TREND_UP (with) | DOWN 6m | 0.00 / 0.37 | 0.00 / 0.49 | neither | OPEN | +417 (mark 15:15) |
| 25 | 11:05 (card 11:05) | GODREJCP26NOV830PE | S_BREAKDOWN | PE | 24.75 / 21.25 / 27.15 | 0.69 | HELD neg. | 1.62 / 8 | 0.61 | RANGE (unknown) | UP 22m | 0.43 / 0.07 | 1.24 / 0.07 | T1 42m | T1_BEFORE_STOP TRAILING_STOP_HIT | +864 |
| 26 | 11:05 (card 11:05) | ADANIPOWER26NOV187.5CE | S_BREAKOUT | CE | 8.19 / 6.75 / 9.19 | 0.69 | HELD neg. | 1.97 / 58 | 0.12 | RANGE (unknown) | UP 5m | 0.25 / 0.18 | 0.25 / 0.48 | neither | OPEN | -405 (mark 15:15) |
| 27 | 11:10 (card 11:10) | ZYDUSLIFE26NOV1110PE | S_BREAKDOWN | PE | 33.90 / 28.35 / 37.80 | 0.70 | HELD neg. | 3.90 / 12 | 19.62 | RANGE (unknown) | UP 6m | 3.08 / 0.00 | 3.08 / 1.36 | T1 6m | T1_BEFORE_STOP TARGET_3_HIT | +9,326 |
| 28 | 11:16 (card 11:15) | SHRIRAMFIN26NOV820PE | S_BREAKDOWN | PE | 31.85 / 25.85 / 36.10 | 0.71 | HELD neg. | 1.11 / 892 | -0.78 | RANGE (unknown) | UP 14m | 0.45 / 0.17 | 0.45 / 0.17 | neither | OPEN | -1,649 (mark 15:15) |
| 29 | 11:25 (card 11:25) | VBL26NOV410CE | S_BREAKOUT | CE | 15.10 / 12.70 / 16.75 | 0.69 | HELD neg. | 1.31 / 521 | 1.66 | RANGE (unknown) | UP 34m | 0.17 / 0.23 | 0.52 / 0.23 | neither | T1_BEFORE_STOP | +955 (mark 15:15) |
| 30 | 11:32 (card 11:06) | INDIANB26NOV820PE | S_BREAKDOWN | PE | 18.55 / 14.75 / 21.30 | 0.72 | HELD neg. | 3.48 / 78 | 2.43 | RANGE (unknown) | DOWN 58m | 0.07 / 0.01 | 0.07 / 0.46 | neither | OPEN | -1,662 (mark 15:15) |
| 31 | 11:34 (card 11:33) | LTF26NOV230PE | S_BREAKDOWN | PE | 8.90 / 7.35 / 10.00 | 0.71 | HELD neg. | 1.67 / 169 | 1.69 | RANGE (unknown) | DOWN 10m | 0.10 / 0.48 | 0.10 / 1.13 | STOP 59m | STOP_FIRST STOP_HIT | -3,956 |
| 32 | 11:37 (card 10:05) | BANKBARODA26NOV227.5PE | S_BREAKDOWN | PE | 7.07 / 6.16 / 7.70 | 0.69 | HELD neg. | 1.12 / 78 | 1.98 | RANGE (unknown) | DOWN 0m | 0.27 / 0.68 | 0.27 / 0.68 | neither | STOP_FIRST STOP_HIT | -3,155 |
| 33 | 11:45 (card 10:26) | MAXHEALTH26NOV830CE | S_BREAKOUT | CE | 32.05 / 26.50 / 35.90 | 0.69 | HELD neg. | 2.68 / 175 | 0.47 | RANGE (unknown) | UP 10m | 0.86 / -0.03 | 0.86 / -0.03 | T1 25m | T1_BEFORE_STOP TARGET_3_HIT | +5,312 |
| 34 | 11:46 (card 11:38) | INDIGO26NOV4650CE | S_BREAKOUT | CE | 161.55 / 137.40 / 178.20 | 0.69 | HELD neg. | 2.02 / 55 | 0.74 | RANGE (unknown) | DOWN 4m | 0.00 / 0.27 | 0.10 / 0.35 | neither | OPEN | +809 (mark 15:15) |
| 35 | 11:48 (card 11:47) | TECHM26NOV1760PE | S_BREAKDOWN | PE | 47.60 / 38.45 / 54.15 | 0.72 | HELD neg. | 1.05 / 354 | 0.84 | RANGE (unknown) | DOWN 8m | 0.03 / 0.32 | 0.16 / 0.32 | neither | OPEN | -6,046 (mark 15:15) |
| 36 | 11:50 (card 11:50) | GMRAIRPORT26NOV88CE | S_BREAKOUT | CE | 3.31 / 2.74 / 3.70 | 0.68 | HELD neg. | 2.97 / 42 | 3.32 | RANGE (unknown) | UP 4m | 1.11 / 0.00 | 1.11 / 0.00 | T1 24m | T1_BEFORE_STOP | +3,372 (mark 15:15) |
| 37 | 11:55 (card 11:54) | KPITTECH26NOV520PE | S_BREAKDOWN | PE | 21.45 / 18.20 / 23.70 | 0.69 | unproven family | 2.94 / 106 | 4.66 | RANGE (unknown) | UP 28m | 0.35 / 0.06 | 0.35 / 0.06 | neither | OPEN | -3,065 (mark 15:15) |
| 38 | 11:55 (card 11:55) | TATAPOWER26NOV335PE | S_BREAKDOWN | PE | 7.85 / 6.55 / 8.75 | 0.69 | HELD neg. | 7.95 / 100 | 0.00 | RANGE (unknown) | DOWN 10m | 0.00 / 0.54 | 0.58 / 0.54 | neither | T1_BEFORE_STOP TRAILING_STOP_HIT | +835 |
| 39 | 11:57 (card 11:47) | UJJIVANSFB26NOV55PE | S_BREAKDOWN | PE | 2.26 / 1.79 / 2.60 | 0.72 | HELD neg. | 5.33 / 511 | 2.21 | RANGE (unknown) | DOWN 6m | 0.11 / 0.34 | 0.11 / 0.34 | neither | T1_BEFORE_STOP | +1,819 (mark 15:15) |
| 40 | 12:05 (card 12:05) | LAURUSLABS26NOV2040CE | S_BREAKOUT | CE | 80.50 / 68.95 / 88.40 | 0.68 | unproven family | 1.37 / 143 | 0.43 | RANGE (unknown) | UP 10m | 0.59 / 0.00 | 0.60 / 0.00 | neither | T1_BEFORE_STOP | +12,755 (mark 15:15) |
| 41 | 12:05 (card 11:27) | POWERINDIA26NOV27000CE | S_BREAKOUT | CE | 1437.05 / 1203.20 / 1598.35 | 0.69 | HELD neg. | 0.66 / 491 | 0.87 | RANGE (unknown) | DOWN 14m | 0.01 / 0.37 | 0.01 / 0.37 | neither | OPEN | -2,764 (mark 15:15) |
| 42 | 12:17 (card 11:47) | ASHOKLEY26NOV140PE | S_BREAKDOWN | PE | 5.34 / 4.65 / 5.82 | 0.70 | HELD neg. | 1.32 / 364 | 0.19 | RANGE (unknown) | DOWN 16m | 0.13 / 0.32 | 0.70 / 0.32 | T1 39m | T1_BEFORE_STOP TRAILING_STOP_HIT | -666 |
| 43 | 12:25 (card 11:17) | GRASIM26NOV2920CE | S_BREAKOUT | CE | 74.70 / 62.15 / 83.45 | 0.70 | HELD neg. | 2.55 / 30 | 0.94 | RANGE (unknown) | DOWN 20m | 0.10 / 0.27 | 0.17 / 0.27 | neither | T1_BEFORE_STOP | +3,939 (mark 15:15) |
| 44 | 12:50 (card 12:50) | SUZLON26NOV36PE | S_BREAKDOWN | PE | 1.55 / 1.33 / 1.70 | 0.68 | HELD neg. +PAPER ONLY | - / - | - | RANGE (unknown) | neither | 0.18 / 0.00 | 0.18 / 0.14 | neither | OPEN | -2,592 (mark 15:15) |
| 45 | 13:18 (card 13:17) | SHREECEM26NOV23250CE | S_BREAKOUT | CE | 658.85 / 534.90 / 746.00 | 0.70 | HELD neg. +PAPER ONLY | 6.53 / 32 | 10.78 | TREND_UP (with) | UP 2m | 1.38 / -0.12 | 2.23 / -0.12 | T1 20m | T1_BEFORE_STOP TARGET_3_HIT | +5,650 |
| 46 | 13:25 (card 13:25) | BOSCHLTD26NOV45000CE | S_BREAKOUT | CE | 1320.10 / 1088.70 / 1481.65 | 0.70 | HELD neg. +PAPER ONLY | 5.37 / 94 | 12.32 | TREND_UP (with) | UP 11m | 0.47 / 0.00 | 0.56 / 0.00 | neither | T1_BEFORE_STOP | +1,392 (mark 15:15) |
| 47 | 13:25 (card 13:25) | SUPREMEIND26NOV3300PE | S_BREAKDOWN | PE | 107.95 / 89.05 / 121.35 | 0.71 | HELD neg. +PAPER ONLY | 3.49 / 228 | -2.87 | TREND_UP (against) | DOWN 0m | 1.03 / 0.74 | 1.03 / 0.74 | T1 7m | T1_BEFORE_STOP TRAILING_STOP_HIT | -421 |
| 48 | 13:30 (card 13:30) | CONCOR26NOV400PE | I_BREAKDOWN | PE | 12.45 / 10.25 / 14.65 | 1.00 | unproven family +PAPER ONLY | 2.85 / 81 | 0.00 | TREND_UP (against) | DOWN 9m | 0.00 / 0.43 | 0.00 / 0.91 | neither | OPEN | -2,939 (mark 15:15) |
| 49 | 13:30 (card 13:30) | CONCOR26NOV400PE | S_BREAKDOWN | PE | 12.45 / 10.40 / 13.90 | 0.71 | HELD neg. +PAPER ONLY | 2.85 / 81 | 0.00 | TREND_UP (against) | DOWN 9m | 0.00 / 0.46 | 0.00 / 0.98 | neither | OPEN | -2,939 (mark 15:15) |
| 50 | 13:36 (card 10:38) | ULTRACEMCO26NOV11100CE | S_BREAKOUT | CE | 277.45 / 225.25 / 314.20 | 0.70 | HELD neg. +PAPER ONLY | 1.18 / 131 | -1.96 | TREND_UP (with) | UP 12m | 0.43 / 0.05 | 0.61 / 0.05 | neither | T1_BEFORE_STOP | +1,303 (mark 15:15) |
| 51 | 13:42 (card 13:30) | CHOLAFIN26NOV1440PE | S_BREAKDOWN | PE | 51.00 / 41.75 / 57.55 | 0.71 | unproven family +PAPER ONLY | 2.07 / 101 | 5.20 | TREND_UP (against) | UP 0m | 0.39 / -0.17 | 0.39 / -0.17 | neither | OPEN | -1,306 (mark 15:15) |
| 52 | 13:44 (card 12:54) | VOLTAS26NOV920PE | S_BREAKDOWN | PE | 29.95 / 24.90 / 33.55 | 0.71 | HELD neg. +PAPER ONLY | 1.66 / 223 | 1.67 | TREND_UP (against) | UP 22m | 0.27 / -0.09 | 0.27 / 0.01 | neither | OPEN | -1,186 (mark 15:15) |
| 53 | 13:45 (card 13:45) | JSWSTEEL26NOV1230CE | S_BREAKOUT | CE | 37.50 / 30.70 / 42.25 | 0.70 | HELD neg. +PAPER ONLY | 2.27 / 193 | 0.93 | TREND_UP (with) | UP 19m | 0.66 / 0.18 | 1.10 / 0.18 | T1 34m | T1_BEFORE_STOP | +3,827 (mark 15:15) |
| 54 | 13:47 (card 10:41) | NATIONALUM26NOV310CE | S_BREAKOUT | CE | 13.65 / 11.25 / 15.30 | 0.69 | HELD neg. +PAPER ONLY | 2.18 / 391 | 1.83 | TREND_UP (with) | UP 30m | 0.27 / 0.04 | 0.27 / 0.10 | neither | OPEN | -362 (mark 15:15) |
| 55 | 14:09 (card 10:41) | HINDALCO26NOV890CE | S_BREAKOUT | CE | 32.75 / 27.70 / 36.20 | 0.68 | HELD neg. +PAPER ONLY | 1.50 / 347 | 2.44 | TREND_UP (with) | UP 28m | 0.45 / 0.13 | 0.60 / 0.19 | neither | OPEN | -244 (mark 15:15) |
| 56 | 14:10 (card 10:27) | LT26NOV3700CE | S_BREAKOUT | CE | 113.95 / 98.55 / 124.45 | 0.68 | HELD neg. +PAPER ONLY | 0.97 / 2906 | 0.26 | TREND_UP (with) | DOWN 15m | 0.00 / 0.29 | 0.04 / 0.36 | neither | OPEN | -996 (mark 15:15) |
| 57 | 14:30 (card 14:30) | SHREEJISPG | PULLBACK | BUY cash | 801.60 / 763.20 / 821.65 | 0.52 | unproven family | - / - | - | TREND_UP (with) | no tape (cash) | - / - | - / - | no tape (cash) | OPEN | - |
| 58 | 14:30 (card 14:30) | ATHERENERG26NOV1500CE | S_BREAKOUT | CE | 76.05 / 63.25 / 84.90 | 0.69 | HELD neg. +PAPER ONLY | 3.14 / 639 | 10.72 | TREND_UP (with) | UP 1m | 3.45 / -0.60 | 4.51 / -0.60 | T1 2m | T1_BEFORE_STOP TARGET_3_HIT | +8,702 |
| 59 | 14:32 (card 14:21) | MCX26NOV3150CE | S_BREAKOUT | CE | 135.65 / 113.05 / 151.30 | 0.69 | HELD neg. +PAPER ONLY | 1.03 / 368 | 1.07 | TREND_UP (with) | DOWN 36m | 0.06 / 0.20 | 0.06 / 0.40 | neither | OPEN | -1,497 (mark 15:15) |
| 60 | 14:35 (card 14:35) | 360ONE26NOV960PE | I_BREAKDOWN | PE | 23.00 / 18.85 / 27.15 | 1.00 | HELD neg. +PAPER ONLY | - / - | - | TREND_UP (against) | neither | - / - | - / - | neither | STOP_FIRST TRAILING_STOP_HIT | -203 |
| 61 | 14:50 (card 14:32) | MARUTI26NOV11300CE | S_BREAKOUT | CE | 394.70 / 338.85 / 432.90 | 0.68 | HELD neg. +PAPER ONLY | 1.13 / 709 | -0.52 | TREND_UP (with) | DOWN 6m | 0.01 / 0.45 | 0.01 / 0.45 | neither | OPEN | -991 (mark 15:15) |

Not entered (card or notice only, no trade to score):

| Time IST | Contract / symbol | Family | Alerts raised | Ended as |
|---|---|---|---|---|
| 09:25 | NIFTY26N0322500PE | STAGED_BREAKDOWN | APPROACHING 09:25, IDEA_EXPIRED 14:23 | IDEA_EXPIRED |
| 09:45 | SBIN26NOV940PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:47, IDEA_CANCELLED 10:07 | IDEA_CANCELLED |
| 09:45 | MAHABANK26NOV73PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:45, IDEA_CANCELLED 10:02 | IDEA_CANCELLED |
| 09:45 | HCLTECH26NOV1400PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:45, IDEA_CANCELLED 11:18 | IDEA_CANCELLED |
| 09:45 | ASIANPAINT26NOV2240PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:51, IDEA_CANCELLED 09:58 | IDEA_CANCELLED |
| 09:45 | IDFCFIRSTB26NOV70PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:45, IDEA_CANCELLED 10:15 | IDEA_CANCELLED |
| 09:45 | WIPRO26NOV185PE | STAGED_BREAKDOWN | WATCHLIST 09:45, IDEA 09:45, IDEA_CANCELLED 10:28 | IDEA_CANCELLED |
| 09:47 | ADANIENT26NOV2450PE | STAGED_BREAKDOWN | WATCHLIST 09:47, IDEA 09:47, IDEA_CANCELLED 10:12 | IDEA_CANCELLED |
| 09:49 | HYUNDAI26NOV1820PE | STAGED_BREAKDOWN | WATCHLIST 09:49 | WATCHLIST |
| 09:49 | UNITDSPR26NOV1220PE | STAGED_BREAKDOWN | WATCHLIST 09:49, IDEA 09:49, IDEA_CANCELLED 10:34 | IDEA_CANCELLED |
| 09:50 | MFSL26NOV1260CE | STAGED_BREAKOUT | APPROACHING 09:50, WATCHLIST 10:10 | WATCHLIST |
| 09:50 | SRF26NOV2260PE | STAGED_BREAKDOWN | WATCHLIST 09:50, IDEA 09:53, IDEA_CANCELLED 14:31 | IDEA_CANCELLED |
| 09:55 | POLICYBZR26NOV1040CE | STAGED_BREAKOUT | APPROACHING 09:55, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:00 | RADICO26NOV4250CE | STAGED_BREAKOUT | APPROACHING 10:00 | APPROACHING |
| 10:00 | PIDILITIND26NOV1500CE | STAGED_BREAKOUT | APPROACHING 10:00, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:00 | EICHERMOT26NOV7100CE | STAGED_BREAKOUT | APPROACHING 10:00, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:00 | SUNPHARMA26NOV1760CE | STAGED_BREAKOUT | APPROACHING 10:00, IDEA_EXPIRED 14:32 | IDEA_EXPIRED |
| 10:05 | CUMMINSIND26NOV4400CE | STAGED_BREAKOUT | APPROACHING 10:05, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:05 | INDUSTOWER26NOV385CE | STAGED_BREAKOUT | APPROACHING 10:05, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:08 | APLAPOLLO26NOV2080CE | STAGED_BREAKOUT | WATCHLIST 10:08, IDEA 11:46, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:08 | TIINDIA26NOV2150CE | STAGED_BREAKOUT | WATCHLIST 10:08, IDEA 10:35, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:09 | SONACOMS26NOV780CE | STAGED_BREAKOUT | WATCHLIST 10:09, IDEA 10:14, IDEA_CANCELLED 11:55 | IDEA_CANCELLED |
| 10:10 | BAJAJ-AUTO26NOV10200CE | STAGED_BREAKOUT | APPROACHING 10:10, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:10 | ADANIPORTS26NOV1760CE | STAGED_BREAKOUT | APPROACHING 10:10, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:10 | RELIANCE26NOV1200CE | STAGED_BREAKOUT | APPROACHING 10:10, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:15 | UNOMINDA26NOV1080CE | STAGED_BREAKOUT | APPROACHING 10:15, WATCHLIST 13:33 | WATCHLIST |
| 10:16 | M&M26NOV2900CE | STAGED_BREAKOUT | WATCHLIST 10:16, IDEA 10:27, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:40 | DABUR26NOV355PE | STAGED_BREAKDOWN | APPROACHING 10:40, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:40 | POLICYBZR26NOV1000PE | STAGED_BREAKDOWN | APPROACHING 10:40, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 10:55 | NYKAA26NOV325CE | STAGED_BREAKOUT | APPROACHING 10:55, WATCHLIST 11:32 | WATCHLIST |
| 11:07 | PNB26NOV118PE | STAGED_BREAKDOWN | WATCHLIST 11:07, IDEA 11:07, IDEA_CANCELLED 14:09 | IDEA_CANCELLED |
| 11:15 | PIDILITIND26NOV1460PE | STAGED_BREAKDOWN | APPROACHING 11:15, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 11:25 | PIIND26NOV2020PE | STAGED_BREAKDOWN | APPROACHING 11:25, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 11:40 | ICICIBANK26NOV1380PE | STAGED_BREAKDOWN | APPROACHING 11:40, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 11:45 | AMBER26NOV5800PE | STAGED_BREAKDOWN | WATCHLIST 11:45 | WATCHLIST |
| 11:52 | BAJFINANCE26NOV910PE | STAGED_BREAKDOWN | WATCHLIST 11:52, IDEA 11:52, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 11:57 | HINDZINC26NOV490PE | STAGED_BREAKDOWN | WATCHLIST 11:57, IDEA 13:03, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:02 | GODFRYPHLP26NOV1640PE | STAGED_BREAKDOWN | WATCHLIST 12:02, IDEA 13:02, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:15 | FORTIS26NOV730CE | STAGED_BREAKOUT | APPROACHING 12:15 | APPROACHING |
| 12:20 | NESTLEIND26NOV1160PE | STAGED_BREAKDOWN | APPROACHING 12:20, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:20 | HAVELLS26NOV1000PE | STAGED_BREAKDOWN | APPROACHING 12:20, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:20 | PREMIERENE26NOV840PE | STAGED_BREAKDOWN | APPROACHING 12:20, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:30 | ANANDRATHI26NOV2240CE | STAGED_BREAKOUT | APPROACHING 12:30, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:35 | PRESTIGE26NOV1360PE | STAGED_BREAKDOWN | APPROACHING 12:35, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:40 | WAAREEENER26NOV2300PE | STAGED_BREAKDOWN | APPROACHING 12:40, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:45 | PHOENIXLTD26NOV1920CE | STAGED_BREAKOUT | APPROACHING 12:45, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:50 | IEX26NOV105CE | STAGED_BREAKOUT | APPROACHING 12:50, WATCHLIST 13:21, IDEA 14:38, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:50 | LICI26NOV375PE | STAGED_BREAKDOWN | APPROACHING 12:50, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:51 | LTM26NOV4000PE | STAGED_BREAKDOWN | WATCHLIST 12:51, IDEA 12:51, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:53 | TCS26NOV2500PE | STAGED_BREAKDOWN | WATCHLIST 12:53, IDEA 12:53, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 12:58 | CANBK26NOV115PE | STAGED_BREAKDOWN | WATCHLIST 12:58, IDEA 12:58, IDEA_CANCELLED 14:09 | IDEA_CANCELLED |
| 13:08 | APOLLOHOSP26NOV7800CE | STAGED_BREAKOUT | WATCHLIST 13:08 | WATCHLIST |
| 13:10 | INDHOTEL26NOV800CE | STAGED_BREAKOUT | APPROACHING 13:10, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:15 | ITC26NOV260CE | STAGED_BREAKOUT | APPROACHING 13:15, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:17 | POLYCAB26NOV7700CE | STAGED_BREAKOUT | WATCHLIST 13:17 | WATCHLIST |
| 13:20 | TRENT26NOV2800CE | STAGED_BREAKOUT | APPROACHING 13:20, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:25 | VMM26NOV88CE | STAGED_BREAKOUT | APPROACHING 13:25, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:40 | GAIL26NOV167.5CE | STAGED_BREAKOUT | APPROACHING 13:40, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:53 | ICICIGI26NOV1560PE | STAGED_BREAKDOWN | WATCHLIST 13:53, IDEA 13:53, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 13:55 | HDFCBANK26NOV680PE | STAGED_BREAKDOWN | WATCHLIST 13:55, IDEA 13:55, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |
| 14:00 | ALKEM26NOV5000CE | STAGED_BREAKOUT | APPROACHING 14:00, IDEA_EXPIRED 15:00 | IDEA_EXPIRED |

| Owner/tester trade | Entry-exit IST | Entry / exit | Qty | Net Rs | Followed alert | State at entry | Delay min | Entry vs idea entry % | MFE/MAE 15m R | MFE/MAE 60m R | Idea outcome / paper net |
|---|---|---|---|---|---|---|---|---|---|---|---|
| NIFTY26OCT22700PE | 09:22-09:42 | 286.0 / 252.35 | 130 | -4,501 | none (own trade) | - | - | - | 0.08 / 0.42 | 0.08 / 0.42 | - / - |
| BANKINDIA26NOV125PE | 09:49-09:53 | 4.41 / 3.69 | 5200 | -3,838 | idea 042a89 | ACTIVATED | 1.9 | 0.00 | -0.04 / 1.10 | -0.04 / 1.36 | STOP_FIRST / -4369 |
| ASIANPAINT26NOV2240PE | 09:52-09:54 | 69.4 / 64.6 | 250 | -1,286 | idea 608279 | BEFORE_TRIGGER | 1.4 | -5.45 | -0.07 / 2.82 | -0.07 / 4.15 | NOT_ENTERED / - |
| NIFTY26OCT22600CE | 09:55-09:58 | 141.6 / 188.25 | 130 | +5,962 | none (own trade) | - | - | - | 1.29 / -0.01 | 1.29 / -0.01 | - / - |
| NIFTY26OCT22600CE | 09:58-10:01 | 195.35 / 190.0 | 65 | -424 | none (own trade) | - | - | - | 0.25 / 0.02 | 0.25 / 0.45 | - / - |
| TATACONSUM26NOV920PE | 10:08-10:32 | 22.65 / 24.8 | 550 | +1,104 | idea cc4840 | ACTIVATED | 2.2 | -1.52 | 0.50 / 0.16 | 1.84 / 0.16 | T1_BEFORE_STOP / 895 |
| POWERGRID26NOV250CE | 10:11-10:38 | 5.85 / 5.5 | 1900 | -737 | idea f211bf | ACTIVATED | 1.5 | 0.00 | 0.13 / 0.21 | 0.13 / 0.92 | STOP_FIRST / -2576 |
| KOTAKBANK26NOV445CE | 10:12-10:26 | 10.05 / 9.8 | 2000 | -594 | idea b077fc | BEFORE_TRIGGER | 1.8 | -4.29 | 0.60 / 0.17 | 0.60 / 0.73 | OPEN / -2805 |
| LT26NOV3700CE | 10:33-11:17 | 108.3 / 102.55 | 175 | -1,096 | idea 137175 | BEFORE_TRIGGER | 6.9 | -4.96 | 0.00 / 0.70 | 0.00 / 0.75 | OPEN / -996 |
| AUBANK26NOV870PE | 10:40-10:52 | 28.05 / 28.95 | 1000 | +785 | idea 19abf9 | ACTIVATED | 4.0 | 3.89 | 0.87 / 0.59 | 1.87 / 0.59 | T1_BEFORE_STOP / -646 |
| IREDA26NOV105CE | 10:44-11:31 | 1.58 / 1.37 | 4525 | -1,013 | idea e27688 | ACTIVATED | 44.5 | -12.22 | 0.00 / 0.34 | 0.37 / 0.77 | STOP_FIRST / -2814 |
| NIFTY26OCT22600CE | 10:46-11:07 | 172.65 / 149.9 | 130 | -3,052 | none (own trade) | - | - | - | 0.31 / 0.22 | 0.31 / 0.33 | - / - |
| CGPOWER26NOV830CE | 11:00-12:13 | 32.4 / 35.0 | 850 | +2,093 | idea 012289 | ACTIVATED | 4.4 | -2.70 | 0.09 / 0.25 | 0.09 / 0.41 | OPEN / 417 |
| NIFTY26OCT22600CE | 11:08-11:10 | 165.75 / 152.05 | 65 | -962 | none (own trade) | - | - | - | -0.00 / 0.27 | -0.00 / 0.27 | - / - |
| NIFTY26OCT22700PE | 11:10-11:15 | 146.75 / 156.5 | 130 | +1,173 | none (own trade) | - | - | - | 0.28 / 0.12 | 0.55 / 0.30 | - / - |
| NIFTY26OCT22700PE | 11:16-12:24 | 169.3167 / 138.25 | 195 | -6,219 | none (own trade) | - | - | - | -0.04 / 0.89 | 0.52 / 1.25 | - / - |
| TATAPOWER26NOV335PE | 11:57-13:05 | 7.6 / 9.35 | 1450 | +2,459 | idea 796b78 | ACTIVATED | 2.0 | -3.18 | 0.24 / 0.43 | 0.95 / 0.43 | T1_BEFORE_STOP / 835 |
| ASHOKLEY26NOV140PE | 12:22-12:58 | 5.4 / 5.43 | 5000 | +38 | idea dead38 | ACTIVATED | 5.3 | 1.12 | 0.03 / 0.37 | 0.56 / 0.37 | T1_BEFORE_STOP / -666 |
| NIFTY26OCT22500CE | 12:28-14:12 | 221.8714 / 246.15 | 455 | +10,574 | none (own trade) | - | - | - | 0.40 / 0.51 | 0.70 / 0.84 | - / - |
| NIFTY26OCT22600CE | 13:22-14:11 | 166.075 / 193.575 | 130 | +3,446 | none (own trade) | - | - | - | 0.54 / 0.24 | 1.99 / 0.31 | - / - |
| HDFCBANK26NOV680PE | 14:08-15:06 | 13.0 / 13.0 | 1300 | -87 | idea 384ce6 | BEFORE_TRIGGER | 13.6 | -9.09 | 0.08 / 0.84 | 0.08 / 0.84 | NOT_ENTERED / - |
| NIFTY26OCT22700PE | 14:17-14:29 | 79.2 / 79.75 | 65 | -24 | none (own trade) | - | - | - | -0.06 / -0.03 | -0.06 / -0.03 | - / - |
| NIFTY26OCT22600CE | 14:30-14:39 | 197.55 / 195.25 | 65 | -227 | none (own trade) | - | - | - | 0.19 / 0.05 | 0.19 / 0.05 | - / - |
| NIFTY26OCT22550CE | 14:48-15:00 | 253.45 / 233.4 | 65 | -1,387 | none (own trade) | - | - | - | 0.06 / 0.28 | 0.06 / 0.28 | - / - |