# Beating Liquide — design v2 (5 Oct 2026)

Goal (user, 5 Oct): beat Liquide on **accuracy and timing** and avoid losses as far as possible, with nothing
hardcoded. "Better" is claimed only when measured on the same sessions with the same rules and costs. MIA stays
SHADOW until the evidence below says otherwise; nothing here places orders.

## What we know (evidence, not opinion)

- Liquide's staged alerts are reproduced to the minute (16/17 reference events): break of the previous-day
  high/low, entry at the option's pullback high + tick, targets ≈ 0.28/0.52/0.76 daily ATR, stop ≈ 0.44 ATR,
  first-OTM strike. Its **selection** is not reproduced (its picks rank mid-pack on every price/volume feature).
- Liquide's own report: ≈ 65 option trades a month, ≈ 55 % accuracy counting cost-to-cost exits. It did not
  honour its own stops (NIFTY 22700 CE exited next day ≈ −57 %).
- MIA today copies the trigger rules, so it inherits their weaknesses: ideas are judged only by rule agreement,
  and **the idea path never consults `risk.yaml`** — the SWIGGY 27 OCT 255 PE replay card had reward:risk 0.85
  to T1 and risked Rs 2,464 per lot while `entry.min_risk_reward` is 1.5. That is the first loss to remove.

## Principles

1. **Measure, then change.** Every idea (ours and Liquide's) gets an outcome label from minute bars; every
   change is judged on net result after costs, out of sample.
2. **Nothing hardcoded.** Every threshold lives in versioned config (`config/ideas.yaml`, `config/risk.yaml`,
   a new `config/costs.yaml`); every idea and card records the config version it was made with. The dashboard
   reads limits from the API (done for the approval cards, `c6287e3`).
3. **No silent tuning.** A calibration job may *propose* new parameters; a promotion gate checks them on
   untouched sessions; the user approves; the old version stays for rollback.
4. **Losses first.** A filter that removes losing trades is worth more than one that adds winners.

## Architecture

```
Kite (1-min bars, option quotes, chain snapshots) ─┐
Liquide screenshots → reference ledger ────────────┤
                                                   ▼
          Outcome ledger (per idea: MFE/MAE, first touch T1/stop, time to T1, net after costs)
                                                   ▼
   Feature store (as-of only: breakout strength in ATR, volume ratio, VWAP distance, relative strength vs
   sector + NIFTY, breadth, gap, IV / IV rank, OI change, spread, days to expiry, time of day, events/news)
                                                   ▼
   Selection model (calibrated P(T1 before stop), expected value after costs) — walk-forward validated
                                                   ▼
   Risk gate (risk.yaml, every idea) → approval card (verdict + reasons) → Orchestrator approval → Tracker
                                                   ▼
   Daily scoreboard vs Liquide (coverage, timing delta, accuracy, net, worst loss, noise)
```

## Workstreams (board tickets)

| Ticket | What | Why it beats Liquide |
|---|---|---|
| T-181 | **Risk gate on every idea**, from `risk.yaml`: min reward:risk, per-trade rupee risk for 1 lot, spread/OI/volume from the live quote, premium chase since the signal, last entry time, trades per day, cooldown after stops, daily loss from the Tracker. Phase 1 annotates each card (PASS / BLOCK + reasons, nothing hidden, so today's comparison stays complete); phase 2 sends only PASS ideas to approval once the scoreboard shows the blocked ones lose | Removes structurally bad trades Liquide still sends |
| T-182 | **Outcome ledger + daily scoreboard**: one labeller for MIA ideas and Liquide references (merges `session_review` and the AIAD daily compare), costs from `config/costs.yaml` (spread, brokerage, STT, exchange fees) | The only fair accuracy/timing comparison |
| T-183 | **Keep the training data**: daily compressed archive of option-chain snapshots and 1-minute bars before the operational pruning (`INSIGHT_SNAPSHOT_DAYS`, 7 on this machine); the Kite subscription ends ≈ 4 Nov, so every session until then is irreplaceable | Without it nothing can be learned |
| T-184 | **Selection model**: feature store (as-of, leakage tests) + calibrated model of P(T1 before stop) and expected value after costs; interpretable first (logistic / gradient boosting with monotone constraints); publish only above a configured EV threshold. Needs ≥ 20 labelled sessions; pipeline built now. Absorbs T-011, T-025 | Accuracy: rank by measured follow-through, not rule agreement |
| T-185 | **Timing**: approaching alerts when price is within a configured ATR distance with rising volume; entry on retest/pullback instead of the first break (shorter stop → better reward:risk); premium-chase guard at approval time; timing delta vs Liquide per alert | Earlier and cheaper entries |
| T-186 | **Exit experiments** (replay, ≥ 20 sessions, before adoption): time stop when no follow-through within N minutes, stop to cost after a configured favourable move, underlying invalidation exit. Absorbs T-017 | Liquide's biggest losses came from exits it did not take |
| T-187 | **Parameter governance**: calibration proposes a new config version; promotion gate = out-of-sample net expectancy and max drawdown not worse, minimum sample size, user approval; config version on every card and report. Absorbs T-021 | Improvement without curve-fitting |
| T-188 | **Regime gate**: trend/range, India VIX, breadth decide which families trade (Liquide's 30 Sep calls were all against the daily trend — measure whether the aligned subset does better) | Fewer trades on bad days |

Order: T-181 phase 1 and T-183 this week (cheap, protect capital and data); T-182 next (needed to judge
anything); T-185/T-186 replay experiments; T-184/T-187 once ≥ 20 sessions are labelled; T-188 with T-184.

## Progress (5 Oct 2026 03:50 IST)

Built and deployed: T-181 risk gate on every card, T-182 scoreboard with real costs, T-183 data archive,
T-184/T-188 selection + regime pipeline, T-185/T-186 timing and exit variants (trailing notices on, others off),
T-187 promotion gate, T-190 per-trade historical backtest. What the data says so far (not yet evidence of edge):

| Measure | Result |
|---|---|
| Replay 29 Sep-1 Oct, MIA notified ideas | 55.6 % T1 before stop, -Rs 10,557 net after costs (27 trades) |
| Same days, Liquide reference alerts | 33 % T1 before stop, -Rs 8,611 net (6 trades) |
| Backtest 1 Jul-1 Oct (MODELLED, 16,257 trades) | Staged CE -Rs 789 / trade, staged PE -Rs 614 / trade (development sessions) |
| Why ~52 % accuracy still loses | Median reward:risk to T1 is only ~0.72 — the risk gate's 1.5 minimum blocks most of these |
| Regime hint (2 sessions) | CE against the NIFTY downtrend: 19 % T1, -Rs 2,311 / trade; PE with the trend: 70 %, +Rs 540 |
| Selection model | Does not beat the rule baseline yet (diagnostic sample) |

Next: the nightly batch fetches up to 2 years of history (T-190) so the selection model, regime gate and exit
variants can be judged on >= 20 sessions; the live session starting 5 Oct adds real option data every day.

## Decisions taken by the user (5 Oct)

Per-trade loss limit Rs 1,500 (daily Rs 2,500); accuracy = T1 before the stop, always with net rupees after
costs; the most recent 25 % of sessions stay untouched for testing (T-052); a bar touching stop and target counts
as the stop (T-053, research in `docs/research/T-053-ambiguous-bars.md`); trailing-stop notices on.

## Decisions still needed from the user

- **T-016** — medium-term stock family: initial stop and holding period (Liquide's cards show none).
- **T-199** — wording of the activation card ("Enter the trade now") before any notification is forwarded.
- **T-198** — when to switch the risk gate from "show" to "route only PASS ideas" (recommended: after 20 sessions
  of scoreboard show BLOCK ideas lose).
- **T-118** — review the draft AIAD knowledge question set; **T-116** — open questions on paid-AI escalation.

## Scoreboard (per session, both systems)

| Metric | Definition |
|---|---|
| Coverage | share of Liquide alerts where MIA flagged the same underlying/direction the same day |
| Timing | MIA watch/trigger time minus Liquide alert time (negative = MIA earlier) |
| Outcome | target hit / stop hit / time exit within the stated horizon, from minute bars |
| Net result | per-alert rupees and % after realistic option costs (spread + brokerage + taxes) |
| Worst loss | largest single-trade and single-day loss, against the configured limits |
| Noise | MIA alerts with no follow-through (neither target nor meaningful move) |

Sources: Liquide screenshots → AIAD reference ledger (`reference daily`); MIA live inbox + live-session
recorder; minute bars archived after close (`fetch_minute_history.py`); option snapshots (T-164, archived by T-183).
