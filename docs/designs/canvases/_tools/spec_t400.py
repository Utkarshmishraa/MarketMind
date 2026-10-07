p = r'C:\DONOTDELETE\MarketMind\docs\designs\T-389-orchestrator-desk-redesign.md'
s = open(p, encoding='utf-8').read()


def rep(a, b):
    global s
    assert a in s, a[:80]
    s = s.replace(a, b)


rep("""- **Account R** = rupees ÷ 1R. 1R comes from `risk_budget.yaml`: `risk_pct: 2.0` × reference equity
  `manual_rupees: 300000` = **Rs 6,000**. Used for sizing, open risk and the day figures. Shown as "0.24 R (acct)".""",
"""- **Account R** = rupees ÷ 1R. Per **T-400** (risk and sizing; pending its independent review), 1R = your setting
  `risk_budget.yaml risk_pct` (today 2%, recommended 0.5-1%) × **Kite start-of-day cash** (`/user/margins/equity`
  `available.opening_balance`, first read at or after 09:00, frozen for the day), not a typed number. The demo assumes
  start-of-day cash Rs 3,00,000, so 1R = **Rs 6,000**, and live cash Rs 2,85,000. Used for sizing, open risk and the
  day figures. Shown as "0.26 R".""")
rep("""`lots that fit = min(floor(1R ÷ risk per lot), floor(capital cap ÷ premium per lot))`, with the capital cap
`max_capital_per_trade_pct: 4` × Rs 3,00,000 = **Rs 12,000**. Both inputs and the source are named in step 4. The
retired Rs 1,500 / Rs 2,500 amounts never appear: `guardrails.yaml` has `enabled: false`. Guardrail lines and
LIMIT_LOSS_EXIT appear only when that file is enabled, and are labelled advisory. The strip shows **Day P&L** (realised net · open gross) and **Open risk to stops** (Σ(LTP − stop) × qty, in ₹ and R, with
"N trades without a stop").""",
"""Following T-400 sections 5 and 7:
- `loss_per_lot_all_in = |E − S| × L + charges(E → S) + slippage` (half the live spread per side).
- `one_r_available = min(1R, daily_remaining)`.
- `lots that fit = min(by risk = ⌊one_r_available ÷ all-in loss⌋, by cash = ⌊live cash ÷ (premium + buy charges)⌋,
  by capital cap = ⌊cap ÷ premium per lot⌋)`. The cap is `max_capital_per_trade_pct: 4` × base = Rs 12,000 in the demo.
- Step 4 names the binding limit. It also shows the **worst case** (premium to zero, in ₹ and R) and the
  **break-even after costs** at the `rr_basis` target.
- **Daily budget** = `daily_limit_r` (3) × 1R. Used = realised net loss + open risk to stops. An open leg without a
  stop makes "used" UNAVAILABLE and names the leg.
- The strip shows: realised net · open (gross) · open risk to stops (or UNAVAILABLE with the leg named) · daily budget used.

The retired Rs 1,500 / Rs 2,500 amounts never appear (T-400 section 10; `guardrails.yaml` `enabled: false`).""")
rep("| P1 BANKNIFTY 56500 PE, 1 lot 30 | (182.40 − 205.50) × 30 = −693; stop risk 21.50 × 30 = 645 = 0.11 R; trade R −23.10 ÷ 21.50 = −1.07; slip 1.60 × 30 = 48; T1 40.50 × 30 = 1,215; T2 64.50 × 30 = 1,935, R:R T2 3.00; by risk ⌊6,000 ÷ 645⌋ = 9; by cap ⌊12,000 ÷ 6,165⌋ = 1 |",
    "| P1 BANKNIFTY 56500 PE, 1 lot 30 | (182.40 − 205.50) × 30 = −693; stop risk 21.50 × 30 = 645, all-in 645 + 50 + slippage 0.25 × 30 × 2 = 710 = 0.12 R; trade R −23.10 ÷ 21.50 = −1.07; slip 1.60 × 30 = 48; T1 40.50 × 30 = 1,215; T2 64.50 × 30 = 1,935, R:R T2 3.00; at entry by risk ⌊6,000 ÷ 710⌋ = 8, by cash ⌊2,85,000 ÷ 6,192⌋ = 46, by cap ⌊12,000 ÷ 6,165⌋ = 1 |")
rep("| A1 RELIANCE 1420 CE, lot 250 (illustrative) | 5.80 × 250 = 1,450 = 0.24 R; T1 9.40 → 2,350, 1.62; T2 12.20 → 3,050, 2.10; spread 0.10 × 250 = 25 (0.33%); by risk 4, by cap ⌊12,000 ÷ 7,800⌋ = 1; break-even (1,450 + 60) ÷ (1,450 + 2,350) = 39.7% |",
    "| A1 RELIANCE 1420 CE, lot 250 (illustrative) | 5.80 × 250 = 1,450; all-in 1,450 + 60 + 0.05 × 250 × 2 = 1,535 = 0.26 R; T1 9.40 → 2,350, 1.62; T2 12.20 → 3,050, 2.10; spread 0.10 × 250 = 25 (0.33%); by risk ⌊6,000 ÷ 1,535⌋ = 3, by cash ⌊2,85,000 ÷ 7,827⌋ = 36, by cap ⌊12,000 ÷ 7,800⌋ = 1; worst case 7,800 + 27 = 7,827 = 1.30 R; break-even at T2 1,535 ÷ (2,965 + 1,535) = 34.1% after costs, 1 ÷ 3.10 = 32.3% before |")
rep("| W1 NIFTY 25300 CE | risk 16 × 65 = 1,040 = 0.17 R; T1 22 → 1,430 (1.38); T2 28 → 1,820 (1.75); now 92.40 vs 96.00 = −3.8% |",
    "| W1 NIFTY 25300 CE | risk 16 × 65 = 1,040, all-in 1,102 = 0.18 R; T1 22 → 1,430 (1.38); T2 28 → 1,820 (1.75); now 92.40 vs 96.00 = −3.8%; by risk 5, by cash 45, by cap 1 |")
rep("| Strip | realised net 1,078.91 − 1,410.87 = −331.96; open gross −693 + 871 + 179 = +357; open risk to stops: P2 (131.60 − 104.00) × 65 = 1,794 = 0.30 R, P1 already past its stop, P3 no stop |",
    "| Strip | realised net 1,078.91 − 1,410.87 = −331.96; open gross −693 + 871 + 179 = +357; open risk: P2 (131.60 − 104.00) × 65 = 1,794 = 0.30 R known, P1 already past its stop, P3 has no stop → open risk and daily budget used UNAVAILABLE (T-400 5.6); daily budget 3 × 6,000 = 18,000 |")
rep("| Critical | filled square | on a held trade: STOP_HIT, TRAILING_STOP_HIT, TIME_EXIT, EXPIRY_EXIT, contract invalid; Kite stale past the critical limit while a trade is open; DAILY_LIMIT_REACHED and LIMIT_LOSS_EXIT **only when `guardrails.yaml` is enabled**, labelled advisory |",
    "| Critical | filled square | on a held trade: STOP_HIT, TRAILING_STOP_HIT, TIME_EXIT, EXPIRY_EXIT, PLAN_EXIT_REACHED (15:15, T-400 H7), contract invalid; DAILY_BUDGET_USED (realised net loss ≥ daily budget, once a day, information only, T-400 H4); Kite stale past the critical limit while a trade is open. DAILY_LIMIT_REACHED and LIMIT_LOSS_EXIT (the retired guardrail amounts) are removed |")
rep("| Action | triangle | held: TARGET_n_HIT, TRAIL_MOVED/STOP_TRAILED/STOP_TO_COST, STOP_NEAR, EARLY_EXIT_WARNING |",
    "| Action | triangle | held: TARGET_n_HIT, TRAIL_MOVED/STOP_TRAILED/STOP_TO_COST, STOP_NEAR (≤ 1 ATR of the setup timeframe, T-400 H1), EARLY_EXIT_WARNING, PLAN_EXIT_NEAR (20 min before 15:15, H6); DAILY_BUDGET_LOW (remaining < 1R, once a day, H3) |")
rep("| T-389.6 | Case file steps 1-7 with the money layer (section 7) | `desk-case.js` | each kind matches section 6; sizing reads `risk_budget.yaml`; no retired amounts | node per kind + grep |",
    "| T-389.6 | Case file steps 1-7 with the money layer (section 7) | `desk-case.js` | each kind matches section 6; sizing reads the T-400 sizing payload (Kite start-of-day cash, all-in loss, risk/cash/cap, daily budget); no retired amounts | node per kind + grep |")
open(p, 'w', encoding='utf-8').write(s)
print('T-389 updated')
