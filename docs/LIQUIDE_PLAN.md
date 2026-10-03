# Beating Liquide — how we measure it

Goal: MIA's alerts should be at least as useful as Liquide's and then better. "Better" is only claimed when
measured on the same sessions with the same rules; no performance promise is made without that evidence.

## Scoreboard (per session, both systems)

| Metric | Definition |
|---|---|
| Coverage | share of Liquide alerts where MIA flagged the same underlying/direction the same day |
| Timing | MIA watch/trigger time minus Liquide alert time (negative = MIA earlier) |
| Outcome | target hit / stop hit / time exit within the stated horizon, from minute bars |
| Net result | per-alert % after realistic option costs (spread + brokerage + taxes) |
| Noise | MIA alerts with no follow-through (neither target nor meaningful move) |

Sources: Liquide screenshots → AIAD reference ledger (`reference daily`, already built); MIA live inbox +
`replay_lab` live-session recorder; minute bars archived after close (`fetch_minute_history.py`).

## Monday 5 Oct

1. Pre-open: Kite login, `marketmind health`, SHADOW, forwarding off, recorder running.
2. During the session: capture every Liquide alert (screenshot → `evidence/daily_trades/2026-10-05/`).
3. After close: archive bars, replay the day, run the AIAD daily comparison → first scoreboard.

## Improvement backlog (ordered by expected impact)

1. Selection score (MIA T-011): rank candidates by measured follow-through, not rule agreement.
2. Sector strength + breadth inputs (T-010) at each watchlist minute.
3. News/event features with `known_at` (T-014) and F&O ban gate (done, T-013).
4. Option-level realism: live bid/ask/OI for the chosen contract (T-020) so outcomes include costs.
5. Exit logic tuned on outcomes (cost-to-cost, T-017) — only after ≥20 sessions of evidence.
