# T-400 risk and sizing: independent review

Date: 8 Oct 2026. Branch `develop` working tree. Read-only review of `docs/designs/T-400-risk-and-sizing.md` (the
"design") and `docs/designs/T-400-risk-and-sizing-tickets.md` (the "tickets"). This file is the only output.

Reviewer hats: chief risk officer of a proprietary trading desk, and a research analyst for Indian F&O market structure.
The reviewer did not write the design. Nothing here is personal investment advice; it checks the system's formulas,
code paths and sources.

---

## 1. Verdict

**BUILD WITH CHANGES.**

The direction is right and most of it is well built on the existing code: the capital base from Kite instead of a typed
number, all-in loss per lot, "never tighten the stop", no invented fallbacks, advisory-only alerts, and honest
UNAVAILABLE states. Every worked example's arithmetic is correct to the paisa (section 5).

But the defects below would make the shipped numbers wrong or unsafe. Section 2 has the full list (M1-M8). They must
be fixed in the design and tickets before T-400.2 starts:
- the daily budget's open-risk formula ignores an unrealised loss that has already happened;
- the volatility and STOP_NEAR rules mix units (underlying points against premium points, setup ATR against daily ATR)
  and use a timeframe that the cards do not carry;
- "lots that fit = min of the available ones" fails open;
- the plan-exit reprice and theta use a calendar-time clock that understates intraday decay on multi-day options by
  about 5 times, and that reprice feeds sizing;
- the removal list misses sites, one of which crashes the gate module if the ticket is followed literally;
- the new margins route is reachable from the LAN over plain HTTP through the generic Athena rewrite;
- H4 has two different triggers in the design and the ticket;
- whether Kite's `opening_balance` includes collateral is not documented, yet the whole 1R rests on it.

None of these needs a new product decision. All are technical corrections.

---

## 2. Must-fix items

### M1. Daily budget: open risk is measured from LTP, so an unrealised loss already taken is not counted
- **What.** Design §5.6 and T-400.4 use `open_risk = Σ max(0, side × (LTP − current_stop)) × |qty| + exit charges + exit
  slippage`. `used = realised_loss + open_risk`.
- **Why it is wrong.** It measures only the loss still to come from the current price. The loss between entry and the
  current price is in neither term.
  - Example 3 leg B (entry 120, stop 96), but with LTP 100 instead of 121.50: open risk = 4 × 65 + 35.58 + 31.20 =
    **₹326.78**.
  - The day's real loss if the stop fills is (120 − 96) × 65 + entry charges 27.11 + exit charges 35.58 + exit slippage
    31.20 = **₹1,653.89**.
  - So the budget shows about ₹1,327 more room than exists. It gets worse the closer the trade is to its stop, which is
    exactly when the number matters.
  - In the other direction, a trailed stop above entry is counted as "risk", while the realised gain it protects is
    not credited. The rule is asymmetric.
- **A second hole.** I-15 takes `fills_basis.day_summary.closed_net`, which covers CLOSED legs only. A partial exit on
  a still-open leg, and the entry charges already paid on open legs, are excluded (`fills_basis.py:279-303`: `realised`
  spans all items, but `closed_net` spans closed items only).
- **Change.** Measure each open leg from its average entry, with all charges:
  - `pnl_at_stop(leg) = side × (current_stop − avg_entry) × qty − entry charges paid − exit charges at the stop − exit
    slippage`;
  - `worst_day_pnl = realised_net_today (all legs, including partial exits) + Σ_open min(0, pnl_at_stop)`;
  - `used = max(0, −worst_day_pnl)`.
  - Clipping each leg at 0 means locked-in profit is not spent as budget. That is conservative and symmetric. If the
    lead prefers to credit locked profit, drop the `min(0, ·)` and say so.
  - Recompute example 3 (`used` becomes 2,399.65 + 1,653.89 = ₹4,053.54, remaining ₹4,946.46) and the strip and day
    header strings. Also fix the H1 text: "Loss if the stop fills now: ₹1,724.28" is the LTP-to-stop figure, not the
    loss.
  - The same LTP-based formula is already in the working tree (`desk-v2.js:302`, "From each open trade's LTP to its
    current stop"). Fix it in the same ticket.

### M2. Stop-against-volatility and STOP_NEAR mix units and timeframes
- **What.**
  - Design §5.7 defines `d` in **underlying** points and `ATR_setup` as the ATR "of the timeframe the setup is read on".
    The fallback uses the "premium bars' ATR" with the same `d`.
  - Design H1 measures the distance "to the invalidation (or the stop)".
  - T-400.9 measures "the distance to the **current stop**" against ATR "from the **levels payload**".
- **Why it is wrong.**
  1. The tracker's `current_stop` is a **premium** level, compared with the option LTP (`personal_trades.py:648-671`).
     The levels payload's ATR is the underlying's **daily** ATR (`levels.py:184`, `inputs.atr`). Following T-400.9
     literally compares premium points with an underlying daily ATR, which is a meaningless ratio.
  2. The tracker does not poll the underlying spot for held options. H1's example ("NIFTY 24,978 is 38 pts from 24,940")
     needs an input that is not in section 4.
  3. No card carries a setup timeframe. The signal engine triggers and measures its own invalidation on **5m** ATR
     (`signal_engine/rules.py:257-260`, `replay_report.py:574`). `market_context.yaml:32` reads **15m** ATR, and every
     example uses 15m. On a random walk ATR scales roughly with √(bar length), so a 15m ATR is about 1.7 × the 5m ATR.
     An engine stop of 1.2 × ATR(5m) is about 0.7 × ATR(15m) and would be labelled TOO_TIGHT by a timeframe the setup
     never used.
  4. A daily ATR of an **option premium** (the fallback for TOO_WIDE) is not a stable quantity: the contract's gamma
     and theta regime changes every day.
- **Change.**
  - Each card and each personal position must carry `setup_timeframe` (from the source: the engine sends `5m`; personal
    levels say which they use). Without it, `stop_check` is UNAVAILABLE. Never default to 15m.
  - Define two explicit paths:
    - (a) underlying invalidation in underlying points ÷ underlying ATR of the same timeframe;
    - (b) premium stop distance |E − S| in premium points ÷ ATR of that contract's premium bars on the same timeframe.
    - TOO_WIDE (daily) applies only to path (a). Path (b) has no daily test.
  - H1 and T-400.9: add the underlying LTP as a named input (source, staleness rule, and UNAVAILABLE from 15:15 under
    RV-003). STOP_NEAR uses path (a) when the invalidation is the plan's stop, and path (b) otherwise. The two must
    never be mixed.
  - Fix the example 5 fixtures to name the path.

### M3. "Lots that fit = min of the available ones" fails open
- **What.** Design §5.2 and T-400.5: "`lots_that_fit = min(available ones)` … Any missing one is listed under
  `unavailable`."
- **Why it is wrong.**
  - If Kite live cash is unreadable, the card still says "fits 1" on risk and capital alone, though the user may not
    have the cash.
  - For futures and short options, `lots_by_margin` is UNAVAILABLE. A min over the rest still prints a number for an
    instrument whose binding constraint is unknown.
  - This contradicts the design's own rule ("A missing input makes the result UNAVAILABLE") and the CLAUDE.md fail-closed
    principle.
- **The code already does this.** `risk_budget.idea_sizing` adds `c or 0.0` and `s or 0.0` when costs or slippage are
  unknown (`risk_budget.py:207, 213`). `option_guide.round_trip_costs` returns `0.0` for a missing costs table
  (`option_guide.py:186-187`). Design §3.1 lists this module as "Already right (keep)". It is not.
- **Change.**
  - Every constraint that applies to the instrument (option buy: risk, cash, capital; futures or short: risk, margin,
    capital) is required. If any is UNAVAILABLE, `lots_that_fit` is UNAVAILABLE with the list. The partial minimum may
    be shown as "at most N by risk", never as "fits N".
  - Unknown costs or slippage make `loss_per_lot_all_in` UNAVAILABLE, never gross + 0.
  - Add both fail-closed tests to §11.3.

### M4. The plan-exit reprice and theta use a calendar-time clock: intraday decay on multi-day options is about 5× low
- **What.** `option_guide._modelled` reprices at the plan exit with `years_between` on a ÷365 calendar clock
  (`option_guide.py:286-297`). The result feeds `risk_per_lot_at_stop` (option B in design §6.1, which **sizes**) and
  `theta_to_plan_exit` (§5.8, P9).
- **Why it is wrong.**
  - On a calendar clock, 70 minutes of a 6-day option is 70 / 8,640 ≈ 0.8 % of the remaining variance time.
  - Index options are priced mostly over trading time. From Wednesday 14:05 to Tuesday 15:30 there are about 1,585
    trading minutes, so 70 trading minutes is about 4.4 % of the remaining variance.
  - For an ATM option, value is roughly proportional to √T, so the decay over 70 minutes is about:
    - calendar: 1 − √(1 − 0.008) ≈ 0.40 % of 164.30 ≈ 0.66 pts (the design's ₹46/lot);
    - trading time: 1 − √(1 − 0.044) ≈ 2.2 % ≈ 3.7 pts ≈ **₹240/lot**.
  - The design itself rejects the IV-based expected move because of this mismatch (§5.7, "a factor of about 2.4"), and
    then uses the same mismatched clock for theta and for the sizing reprice.
  - On expiry day all the remaining time is trading time, so example 6's ₹579 is unaffected. The error is on
    multi-day options.
  - This is my estimate from a trading-time variance model, not an exchange rule. That is the point: the design must not
    present a single calendar-clock number as the fact.
- **Change.**
  - For the plan-exit reprice used in sizing, use the larger of the calendar-clock and trading-clock results, which is
    conservative and consistent with the "larger of" rule.
  - For displayed theta, show the trading-clock figure, or both with the label "MODELLED; calendar clock understates
    intraday decay".
  - Keep R-17 labelled UNVERIFIED until B-002 settles which clock the chain IV is solved on.
  - Add a fixture: 6 DTE, 14:05 → 15:15, expect the trading-clock decay to be about 5 × the calendar one.

### M5. The removal list is incomplete, and one omission breaks the gate module
Section 6 lists the missing sites. The critical one:
- T-400.3 says "delete `_personal_limit`, `_per_trade_risk`, `_daily_loss_remaining`" in `risk_gate.py:203-245`.
- Those functions are still referenced in the `CHECKS` registry at `risk_gate.py:552-560`, which is evaluated at
  import. Deleting them without editing `CHECKS` raises a `NameError` when `risk_gate` is imported, and takes down the
  idea gate and the approval inbox.
- `levels.py:138-140` also still runs `("risk_reward", "per_trade_risk", "daily_loss_remaining")`.
- **Change.**
  - Add `risk_gate.py:27-28` (LABELS) and `:552-560` (CHECKS) and `levels.py:138-140` to the removal rows.
  - Add an import smoke test (`import orchestrator.ideas.risk_gate`) to `test_t400_no_test_limits.py`.
- Also decide `risk.yaml:115` `backtest_gate.max_drawdown_rupees: 7500` and its registry copy
  (`settings_registry.yaml:4070`):
  - `T-225-backtest-gate.md:224` records it as "7,500 (3 × `max_daily_loss_rupees`)", that is, 3 × the ₹2,500 test
    value.
  - It is an alert-quality gate (fail closed), so it must not simply be deleted. Its value must be re-sourced or
    explicitly re-adopted with its own reason. Otherwise the test value survives in disguise.

### M6. The margins route is exposed to the LAN, and the ticket returns more account data than the design uses
- **Read-only: yes.**
  - T-400.1 calls Kite `GET /user/margins/equity` only, which is a read [Z5].
  - Athena binds 127.0.0.1 (`deploy/systemd/mia-athena.service.in:21`).
  - The MCP allowlist (`mcp_sse_client.py:38-43`) is irrelevant here: the route uses direct REST via
    `kite_auth_service`, not MCP. The design's "get_margins is on the allowlist" argument does not apply to this path,
    so the safety has to come from the route itself.
- **Exposure.**
  - `next.config` rewrites `/mia-backend/athena/:path*` to Athena with no path filter.
  - `web-access.mjs:119-155` lets any GET through for a logged-in LAN session, and the Wi-Fi leg is plain HTTP (T-290).
  - So `GET /mia-backend/athena/broker/kite/margins` returns the account's cash, collateral, payin and M2M to any
    logged-in phone, in clear text on the home network. `/broker/kite/positions` is already exposed the same way, but
    balances are more sensitive.
  - Each uncached call also spends a Kite API call.
- **Data minimisation.**
  - The design uses two fields (`opening_balance`, `live_balance`).
  - T-400.1 returns about 14 fields (`collateral`, `adhoc_margin`, `intraday_payin`, `payout`, `m2m_*`, `span`,
    `exposure` …). None of them is read by any T-400 formula.
- **Change.**
  1. Return only `available.opening_balance`, `available.live_balance` (and `available.cash` if wanted for display),
     plus `fetched_at` and `source`.
  2. Refuse the route when the request carries the gateway mark `x-mia-lan-gateway` (the header is set by
     `lan-gateway.mjs:38`, and Next forwards it on a rewrite; verify with a test). Alternatively, add the path to a
     LAN-deny list in `web-access.mjs`. The Orchestrator reads it on loopback anyway.
  3. Map errors to fixed strings, never `f"…({error})"` as `_personal_error` does today (`broker_controller.py:358`).
  4. Add acceptance tests: a LAN-marked request gets 403; the response has exactly the 3 to 5 keys.

### M7. H4 DAILY_BUDGET_USED has two different triggers
- **What.** Design §7.2 H4: "**realised** net loss ≥ daily budget". T-400.9: "`DAILY_BUDGET_USED` (CRITICAL, once a day):
  **`used` ≥ daily_budget**", where `used` includes open risk.
- **Why it matters.** This is one of only three interrupting alerts.
  - On the ticket's trigger it fires with sound when a trade is merely open, and is then latched for the day even if
    the trade wins.
  - On the design's trigger it fires only on money actually lost.
- **Change.** Use the design's realised-net trigger for H4 (CRITICAL). The open-risk condition belongs to H3
  (DAILY_BUDGET_LOW, ACTION). Make the ticket text and example 5 agree.

### M8. The capital base rests on an undocumented field meaning
- **What.** §4.1 sets base = `available.opening_balance` and says pledged collateral "is left out by default".
- **Why it is wrong.** Kite Connect documents `opening_balance` only as "Opening balance at the day start" [Z5]. It
  does not say whether collateral is included. By contrast, `net` is documented as including collateral, and `cash` as
  raw cash including intraday pay-in. The design asserts an exclusion that the primary source does not state
  (UNVERIFIED). If `opening_balance` includes pledge margin, 1R is overstated by the collateral share, which is the
  exact error the design argues against.
- **Change.**
  - T-400.1 and T-400.2 acceptance gets a one-time live-machine check, run by the user, reading numbers only:
    compare `opening_balance` with `cash`, `collateral` and `intraday_payin` on a morning with no pay-in.
  - Record the result as a dated rule row in RULES-VERIFICATION.
  - Until then, compute base = `opening_balance − collateral` when `collateral` > 0 and the relation is unknown (this
    choice is conservative), and label the source `KITE_MARGINS (collateral relation unverified)`.

---

## 3. Should-fix items

1. **R notation is broken in the design's own examples.**
   - §5 says "R on its own means 1R", and the trade's own risk is an "R-multiple".
   - Yet example 2 ("win +1.149 R, loss −1.085 R"), example 5 ("0.04 R" for 65 / 1,560; "−1.08 R"), example 7
     ("about 1.085 R"), H8 and P6 use R for R-multiples. 65 / 1,560 = 0.04 of the trade's risk, while 65 / 3,000 =
     **0.02 R**.
   - A user who reads "0.04 R" on one line and "0.55 R" (of 1R) on the next is misled. Fix every string, and add a
     unit test that every rendered "R" divides by `one_r`.
2. **The break-even target is inconsistent.** §5.4 says the target is `risk.yaml rr_basis` (today **T2**). Example 2,
   P6 and §9.1 ("at R:R 1.25 to T1") use **T1**. Pick one. If `rr_basis` applies, the fixtures need T2.
3. **One planned risk per lot.** Sizing uses max(premium-stop loss, modelled invalidation loss) (§6.1), but
   `R_trade = |E − S| × L` and the open risk use the premium stop only.
   - Store `planned_risk_per_lot` at entry, and use it as the R-multiple denominator and in the daily-budget path, so
     that the R-multiples match what sized the trade.
   - The modelled reprice also holds IV constant. A put bought into a rally usually loses IV as well, so say "IV held
     at entry" on the line.
4. **STOP_HIT must cover the invalidation.**
   - The design sizes on the underlying invalidation but alerts CRITICAL only on the premium `current_stop` (H2).
     If the invalidation breaks first, nothing interrupts.
   - Fire H2 on whichever plan stop is crossed first. Say explicitly that premium-based H2 keeps working after 15:15,
     when spot-based checks go UNAVAILABLE (RV-003).
5. **The MIS square-off line is only true for MIS.**
   - Zerodha squares off **MIS** at 15:26 [Z1]. An option bought as NRML is not squared off, and it carries overnight
     risk, which D-001 forbids.
   - Kite positions carry `product`. Show the MIS line and charge only for MIS. For NRML, H7 should say "NRML: not
     auto squared off; overnight carry".
6. **The daily-budget recommendation exceeds its only source.**
   - L13 (the design's only cited source for a daily limit) calls **1 % of the account** common.
   - The design recommends 2-3 R, which is 2-3 % at 1 % per trade, and 4-6 % at the user's 2 %.
   - Because the daily budget is `daily_limit_r × 1R`, raising `risk_pct` silently doubles the daily budget.
   - Show the daily budget also as a percentage of the base, cite L13's 1 % beside "your setting", and keep it advisory.
7. **The 1-ATR threshold is a convention, not "the definition of ATR".**
   - ATR's definition [L8] says what an average bar's range is. It does not say that a stop inside it is noise.
   - Kaminski and Lo [L14] say that under a random walk **any** stop lowers expected return. That is not a
     justification for 1 × ATR in particular.
   - Label TOO_TIGHT and TOO_WIDE "convention (1 × ATR), not fitted; tune through T-187", as §8 already half-says.
   - TOO_WIDE uses a full daily ATR even at 14:05, when about 85 minutes remain. Say so in the text.
8. **The acceptance grep is too weak.** The T-400.3 regex needs `limit|budget|guardrail` *after* the number. It misses:
   - `settings_registry.yaml:51` `default: 1500` and `:70` `default: 2500`;
   - `"per_trade_limit": 1500` (`docs/PERSONAL_TRADES.md:201,337`);
   - `max_risk_per_trade_rupees` consumers (`coach.js:51-52`);
   - `max_drawdown_rupees: 7500`.

   Replace it with a key-name grep (`per_trade_loss|daily_loss_rupees|max_risk_per_trade_rupees|max_daily_loss_rupees|
   daily_loss_limit_rupees|effective_per_trade|ceilings`) plus a numeric grep reviewed by hand.
9. **The theta-per-day unit.** §9.1 prints "−14.61 pts/day" (a calendar-day BS theta; recomputed −14.61, correct) next
   to "₹46/lot to plan exit". Label it "calendar-day theta" (see M4).
10. **The example 6 convention is mixed.** The expiry-day case uses expiry at 15:30 (85 min). The 6-day case uses
    exactly 6 × 24 h from 14:05, which puts expiry at 14:05, not 15:30. The ₹46.24 matches the second convention; with
    15:30 it is ₹46.04. Use `option_expiry_at` for both.
11. **Kelly inputs differ between design and code.** Example 2 uses b = win_net / loss_all_in (after costs). The code's
    `kelly()` is fed the gross `abs(T1 − E) / abs(E − S)` (`risk_budget.py:250-253`). Make the ticket say which, and
    use after-costs.
12. **Monitoring loss while holding.** Interrupts are H2, H4, H7 and stale feed. Add, or confirm that the stale-feed
    event covers, "Kite session invalid / positions unreadable while a position is open". That is money at risk with
    no watcher.
13. **Base edge cases.**
    - `opening_balance` ≤ 0 (a debit balance) must give UNAVAILABLE. It is covered by T375-F6 only if the new parser
      reuses `_num` plus the positive check.
    - Intraday pay-in and withdrawal leave the frozen base stale. Show `intraday_payin` as a note, not as a base change.
    - If the first successful read is late (session renewed at 11:00), `opening_balance` is still the start-of-day
      value, which is correct, but `as_of` must show the read time.
14. **Ticket source keys.** T-400.6 cites "Kaminski and Lo, source R-8". The design key is L14 (R8 is the
    05-trading-domain key). Align them.

---

## 4. Source verification table

Accessed 8 Oct 2026 by the reviewer (web fetch). "Design says" is the design's §2 claim.

| Key | Claim in the design | Source fetched | Date | Result |
|---|---|---|---|---|
| S1 | 89 % of individual F&O traders lost in FY22; active loss-makers spent another 28 % of net losses on costs | https://www.sebi.gov.in/sebi_data/attachdocs/jan-2023/1674645296493.pdf (PDF behind the design's page URL) | 8 Oct 2026 | VERIFIED |
| S2 | 93 % lost FY22-FY24; about ₹2 lakh average loss including costs | https://www.sebi.gov.in/sebi_data/attachdocs/sep-2024/1727086965496.pdf | 8 Oct 2026 | VERIFIED |
| S3 | 91.0 % lost in FY25; ₹1,10,069 average | https://www.sebi.gov.in/sebi_data/attachdocs/jul-2025/1751900271726.pdf | 8 Oct 2026 | VERIFIED (Table 11). "PR 39/2025, 7 Jul 2025" not shown in the PDF: UNVERIFIED. S4 revises FY25 to 90.9 % |
| S4 | FY26: 87.7 % lost; ₹1.17 lakh average; options 92 % of losses; costs about ₹25,000 cr each in FY25 and FY26 | https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf | 8 Oct 2026 | VERIFIED. The average among loss-makers only is ₹1.47 lakh; ₹1.17 lakh is per person across all traders. Say which |
| S5 | Premium collected upfront from buyers from 1 Feb 2025; +2 % ELM on short options on expiry day; ₹15 lakh minimum contract value | https://www.sebi.gov.in/sebi_data/attachdocs/oct-2024/1727786261636.pdf (SEBI/HO/MRD/TPD-1/P/CIR/2024/132) | 8 Oct 2026 | VERIFIED (ELM from 20 Nov 2024; ₹15 lakh at introduction, ₹15-20 lakh band at review) |
| — | Peak margin (user asked; not used by the design) | SEBI/HO/MRD2/DCAP/CIR/P/2020/127, 20 Jul 2020 (fetched as a broker-hosted copy; the sebi.gov.in original was not opened) | 8 Oct 2026 | VERIFIED: at least 4 intraday snapshots, 25/50/75 % phases, 100 % from Sep 2021. Relevant only to the futures/short margin that stays UNAVAILABLE. Note: the circular is 2020/127, not 2020/146 |
| S6 | Intraday index-derivative limits ₹5,000 cr net / ₹10,000 cr gross FutEq | https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1756745625835.pdf | 8 Oct 2026 | VERIFIED (effective 1 Oct 2025). Not binding at retail size |
| N1 | NIFTY 65, BANKNIFTY 30 from Jan 2026 | https://nsearchives.nseindia.com/content/circulars/FAOP70616.pdf | 8 Oct 2026 | VERIFIED (first NIFTY weekly on the new lot: 6 Jan 2026) |
| N2 | Weekly and monthly expiries on Tuesday from 1 Sep 2025 | https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf | 8 Oct 2026 | VERIFIED |
| N3 | Holiday → previous trading day; index option tick 0.05 | https://www.nseindia.com/static/products-services/equity-derivatives-nifty50 | 8 Oct 2026 | VERIFIED |
| RV-003 | Index spot frozen from 15:15 in the closing session; F&O to 15:40 | SEBI circular of 16 Jan 2026, https://www.sebi.gov.in/sebi_data/attachdocs/jan-2026/1768576287344.pdf ; NSE/CMTR/73362 (18 Mar 2026) | 8 Oct 2026 | VERIFIED with nuance. The closing auction runs 15:15-15:35 from 3 Aug 2026, and F&O trades to 15:40. The *actual* index stays at the continuous-session prices after 15:15. A separate *indicative* close keeps updating, and the official close comes from the auction. "Frozen" is right for the actual index; name the indicative close as a possible later input |
| Z1 | Zerodha F&O MIS square-off 15:26; CAS stocks 15:12; non-CAS 15:25 | https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings | 8 Oct 2026 | VERIFIED (MIS only; Zerodha may change it: keep it in broker_rules.yaml with a date) |
| Z2 | Auto square-off charge ₹50 + 18 % GST per order | https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/auto-square-off | 8 Oct 2026 | VERIFIED (orders over the freeze quantity are split and each part is charged) |
| Z3 | ₹20/order; STT 0.15 % sell on premium; NSE 0.03553 %; SEBI ₹10/cr; stamp 0.003 % buy; GST 18 %; IPFT ₹0.01/cr | https://zerodha.com/charges | 8 Oct 2026 | VERIFIED (matches costs.yaml R-40 to R-47) |
| §6.4 | STT 0.15 % on intrinsic value when a long option is exercised | https://zerodha.com/charges ; NSE/FATAX/73524 (31 Mar 2026) | 8 Oct 2026 | VERIFIED (raised from 0.125 % by the Finance Act 2026, from 1 Apr 2026) |
| Z4 | F&O STT rates in force from 1 Apr 2026 | Zerodha STT article (design URL) and NSE/FATAX/73524 | 8 Oct 2026 | VERIFIED: options sale 0.10 → 0.15 %, exercise 0.125 → 0.15 %, futures 0.02 → 0.05 % |
| Z5 | `GET /user/margins/:segment` fields, including `opening_balance` and `live_balance` | https://kite.trade/docs/connect/v3/user/ | 8 Oct 2026 | VERIFIED that the fields exist. `opening_balance` = "Opening balance at the day start", `live_balance` = "Current available balance", and `net` includes collateral. **Whether `opening_balance` excludes collateral: UNVERIFIED** (M8) |
| Z6 | `POST /margins/orders`, `/margins/basket`, `/charges/orders` | https://kite.trade/docs/connect/v3/margins/ | 8 Oct 2026 | VERIFIED |
| Z7 | Kite MCP read tools include get_margins, get_positions, get_quotes, get_historical_data; no order-margin tool | https://github.com/zerodha/kite-mcp-server | 8 Oct 2026 | VERIFIED. The server also ships place/modify/cancel_order and the GTT writes, so the repo's deny-by-default allowlist (`mcp_sse_client.py:38-43`) is load-bearing. T-400.1 does not use MCP (M6) |
| Z8 | Varsity "5 % rule"; Tharp models; ATR example capping at 2 % | https://zerodha.com/varsity/chapter/position-sizing-active-traders-part-2/ ; …-part-3/ | 8 Oct 2026 | VERIFIED |
| Z9 | Buyers have negative theta; decay accelerates near expiry | https://zerodha.com/varsity/chapter/theta/ | — | Not re-fetched in this review (standard; consistent with L10) |
| Z10 | SL-M blocked for index options | https://zerodha.com/marketintel/bulletin/305785/stop-loss-market-sl-m-orders-blocked-for-index-options | 8 Oct 2026 | VERIFIED (bulletin of 20 Sep 2021; NSE stopped SL-M from 27 Sep 2021) |
| L1 | Tharp: R = the amount risked | https://vantharpinstitute.com//Tharps-Thoughts/911-10-10-2018.html | 8 Oct 2026 | VERIFIED (no percentage given) |
| L2 | "Never risk more than 2 %" | https://vantharpinstitute.com//Tharps-Thoughts/Weekly_553_Nov_22_2011.htm | 8 Oct 2026 | VERIFIED as quoted, and correctly attributed in the design to the guest writer D. Witkin. §8 should say "a guest article in Tharp's newsletter", not "the published ceiling". Tharp's own "1 % or less": UNVERIFIED (as the design already says) |
| L3 | Turtle rules (third-party mirror) | design URL | — | Not re-fetched; the design already flags it as a mirror |
| L5 | MacLean, Thorp, Ziemba (2010) | https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf | 8 Oct 2026 | VERIFIED (the paper exists and the title matches; its claims were not re-checked line by line) |
| L7 | Longest run ≈ log base 1/p of n(1 − p) | https://www.csun.edu/%7Ehcmth031/LongRunPredictions.pdf | 8 Oct 2026 | VERIFIED. Applied correctly with p = loss rate 0.55 |
| L8 | True Range; ATR(14) Wilder smoothing (Wilder 1978) | https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/average-true-range-atr-and-average-true-range-percent-atrp | 8 Oct 2026 | VERIFIED. It does **not** support "a stop inside 1 ATR is noise" (should-fix 7) |
| L12 | Rule of 16 uses trading days | https://www.cboe.com/insights/posts/inside-volatility-trading-options-and-markets-to-be-grateful-for | 8 Oct 2026 | VERIFIED. This same source supports M4 (trading-time clock) |
| L13 | Daily limit of 1 % of the account called common (practitioner) | https://topstepbrokerage.com/blog/the-value-of-setting-a-daily-loss-limit | 8 Oct 2026 | VERIFIED as practitioner. Note that 1 % is below the design's 2-3 R recommendation (should-fix 6) |
| L14 | Under a random walk a stop lowers expected return | https://dspace.mit.edu/handle/1721.1/114876 (published abstract) and the working-paper abstract https://swopec.hhs.se/sifrwp/abs/sifrwp0063.htm | 8 Oct 2026 | VERIFIED in substance from the working-paper abstract. It does not justify a 1 × ATR threshold (should-fix 7) |
| L4, L6, L9-L11 | Kelly 1956; Rotando-Thorp; Chandelier; OIC theta and gamma | design URLs | — | Not re-fetched (textbook results, context only; no number in the design depends on them) |
| N4, N5, N6 | NSE price bands; India VIX white paper; SPAN page | design URLs | — | Not re-fetched. The design already marks N4's minimum UNCONFIRMED and N6 as unreachable

---

## 5. Arithmetic check table

Recomputed independently (Python, costs.yaml rates: brokerage ₹20/order, NSE 0.03553 %, SEBI ₹10/cr, IPFT ₹0.01/cr,
STT 0.15 % sell, stamp 0.003 % buy, GST 18 % on brokerage + NSE + SEBI + IPFT; BS with r 5.2 %, ÷365, expiry 15:30).

| # | Item | Design | Recomputed | Result |
|---|---|---|---|---|
| 1 | Gross loss/lot (120 → 96) × 65 | 1,560.00 | 1,560.00 | OK |
| 1 | Charges at the stop (NSE 4.9884, SEBI 0.0140, STT 9.36, stamp 0.234, GST 8.1004) | 62.70 | 62.6969 | OK |
| 1 | Slippage (0.60 + 0.48) × 65 | 70.20 | 70.20 | OK |
| 1 | All-in/lot, in R | 1,692.90; 0.56 R | 1,692.90; 0.5643 R | OK |
| 1 | Lots by risk floor(3,000 / 1,692.90) | 1 | 1 (1.772) | OK |
| 1 | Buy charges, cash/lot, lots by cash | 27.11; 7,827.11; 36 | 27.1134; 7,827.11; 36 (36.54) | OK |
| 1 | Capital cap, lots by capital | 12,000; 1 | 12,000; 1 | OK |
| 1 | Worst case in R | 2.61 R | 2.609 R | OK |
| 2 | Charges E → T1, slippage | 69.44; 87.75 | 69.4376; 87.75 | OK |
| 2 | win_net | 1,792.81 | 1,792.81 | OK |
| 2 | p* after / before costs | 48.57 %; 44.44 % | 48.567 %; 44.444 % | OK |
| 2 | R-multiples win / loss | +1.149 / −1.085 | +1.1492 / −1.0852 | OK (but labelled "R": should-fix 1) |
| 2 | 1R 1,500 → lots | 0, DOES_NOT_FIT | 0 | OK |
| 2 | Kelly (p 0.52, b) | b 1.0590, f* 0.0668 | b 1.05902, f* 0.06675 | OK |
| 3 | Trade A charges, net | 59.65; −2,399.65 | 59.6579; −2,399.66 (−2,399.6579) | OK (paise rounding: the fixture must state its rounding step) |
| 3 | B exit charges, open risk | 35.58; 1,724.28 | 35.5835; 1,724.28 | Arithmetic OK; **formula wrong (M1)** |
| 3 | Used, remaining, 1R available | 4,123.93; 4,876.07; 3,000 | 4,123.93; 4,876.07; 3,000 | Arithmetic OK; corrected per M1: 4,053.54; 4,946.46; 3,000 |
| 4 | 25/38; 60/38; 60/230; 260/230 | 0.66; 1.58; 0.26; 1.13 | 0.658; 1.579; 0.261; 1.130 | OK (units: M2) |
| 5 | B exit at 95: charges, net | 62.57; −1,687.57 | 62.5721; −1,687.57 | OK |
| 5 | Realised, remaining | −4,087.22; 4,912.78 | −4,087.22; 4,912.78 | OK |
| 5 | After C (−2,000): remaining | 2,912.78 | 2,912.78 | OK |
| 5 | After D (−3,100): realised loss | 9,187.22 | 9,187.22 | OK |
| 5 | Slip 65 / 1,560; R_net | 0.04; −1.08 | 0.0417; −1.0818 | OK as R-multiples; as R it is 0.022 R (should-fix 1) |
| 6 | BS ATM, 85 min → 15 min, IV 12 % | 15.33 → 6.41; 8.91 pts; ₹579.35; 0.19 R | 15.3252 → 6.4122; 8.9130; ₹579.35; 0.193 R | OK |
| 6 | 6 DTE, 70 min | 164.30 → 163.59; ₹46.24 | 164.2977 → 163.5863; ₹46.24 (expiry 14:05); ₹46.04 with expiry 15:30 | OK; convention mixed (should-fix 10); clock understates (M4) |
| 6 | Theta/day 6 DTE (§9.1) | −14.61 pts | −14.609 | OK |
| 6 | Minutes at 14:05 | 70; 81; 95 | 70; 81; 95 | OK |
| 7 | Longest run ln(45) / ln(1/0.55) | 3.8067 / 0.5978 = 6.37 | 3.80666 / 0.59784 = 6.3674 | OK |
| 7 | Drawdown 1 % / 2 %; recovery | −6.2 %, 6.6 %; −12.1 %, 13.7 % | −6.199 %, 6.609 %; −12.071 %, 13.728 % | OK |
| §7 | H2: exit 95.50 net, R-multiple, R | 1,655.13; −1.06; 0.55 R | 1,655.13; −1.061; 0.552 | OK |
| §7 | H5: 2 lots avg 115, LTP 110, stop 96 | 1,929.97; 0.64 R; −0.42 | 1,929.97; 0.643; −0.417 | OK (LTP-based: M1) |
| §7 | P6: 132.90 / 1,560; / 3,000 | 0.09; 0.04 R | 0.085; 0.044 | OK |
| §7 | P1: 1,692.90 / 1,500 | 1.13 R | 1.129 | OK |
| §9.2 | used % 4,123.93 / 9,000 | 45.8 % | 45.82 % | OK (changes with M1) |

---

## 6. Missing removal sites

Found by `git grep` for the key names and for `1,?500 | 2,?500 | 7,?500` outside `docs/audit`, `docs/board-archive`,
`docs/reviews` and `evidence/`. These are not in design §10 or ticket T-400.3:

| File:line | What is there | Why it matters |
|---|---|---|
| `mia/orchestrator/ideas/risk_gate.py:552-560` | `CHECKS` registry references `_per_trade_risk`, `_daily_loss_remaining` | Deleting the helpers without this gives a NameError at import (M5) |
| `mia/orchestrator/ideas/risk_gate.py:27-28` | `LABELS` "Risk per trade (advisory)", "Daily loss left (advisory)" | Dead labels |
| `mia/orchestrator/ideas/levels.py:138-140` | runs `per_trade_risk`, `daily_loss_remaining` checks | Outside the listed 141-164 range |
| `mia/config/risk.yaml:115` and `mia/config/settings_registry.yaml:4070` | `max_drawdown_rupees: 7500` = 3 × ₹2,500 (`T-225-backtest-gate.md:224`) | Test value in disguise inside a fail-closed gate (M5) |
| `docs/designs/T-225-backtest-gate.md:224, 334, 572` | "7,500 (3 × `max_daily_loss_rupees`)" | Doc of the above |
| `mia/orchestrator/dashboard/coach.js:51-52` | `lim.max_risk_per_trade_rupees` | Goes permanently "unknown" after the router rename |
| `mia/orchestrator/dashboard/desk-model.js:89` | `b.effective_per_trade` (ceiling-derived) | Key removed by T-400.3 |
| `mia/orchestrator/dashboard/desk-v2.js:302` | open risk "From each open trade's LTP to its current stop" | Same formula defect as M1 |
| `mia/orchestrator/dashboard/plan-panel.js:166` | "Personal guardrails (advisory…)" words | Wording follows `premarket_plan` |
| `mia/athena/app/client/components/personal/OpenPositionCard.jsx:78-82` | "Per-trade budget (risk.yaml)" shows `sizing.budget` (₹1,500 today) | Not in T-400.11's file list |
| `scripts/settings_overview.py:29` | `LABELS` "Most one trade may lose", "Most you may lose in a day" | Design cites :44-50 only |
| `mia/trade_tracker/personal_trades.py:37-38` | `EVENT_TYPES` lacks the new types | New events need registering |
| `mia/orchestrator/tests/test_settings_registry.py:41` | asserts `per_trade_loss`, `daily_loss` keys exist | Fails when the rows are deleted |
| `mia/orchestrator/tests/test_idea_risk_gate.py:217`, `mia/orchestrator/tests/test_segments.py:114` | assert `/ideas/config` keys `max_risk_per_trade_rupees`, `max_daily_loss_rupees` | Fail after the rename |
| `mia/athena/app/client/tests/personal-trades.test.js:219-220` | `budget: 1500` | Listed in design §10 but not in any ticket (T-400.11 names it only as "fixtures use 3000") |
| `mia/orchestrator/dashboard/coach-content.json:285` | "your own Rs per-trade amount is a personal guardrail" | Wording |
| `docs/RELEASE-2026-10-06.md:25,80` | ₹1,500 / 2,500 as ceilings | Dated release note: leave as history, but say so in §10 |
| `docs/designs/T-391-personal-trades-redesign.md:145` | mentions the retired amounts | Already says retired: no change, list as checked |

Correctly left alone (verified): `trade_tracker/storage.py:248` and `orchestrator/risk.py:36-150` `daily_loss_rupees`
(MIA's own day-state loss, not a limit; only `risk.py:422-446` is a limit), `test_risk_today.py:25-28`,
`test_daily_risk_state.py`, `test_t220_index_risk.py`, `test_stock_risk.py` (5000/10000 fixture limits for the
engine), `candles.py`, `trade-alarm.js:33` (1500 ms), `aiad` token counts, and `settings/page.jsx` INFY 1500 prices.

---

## 7. What is right and must be kept

- **The capital base from Kite `opening_balance`, frozen for the day, with collateral excluded.** It is correct for
  option buying, because the premium is collected upfront in cash [S5]. Kite documents `opening_balance` as the balance
  at the day start [Z5]; whether it includes collateral must be confirmed (M8). Freezing the base avoids
  double-counting a loss that is already in the daily budget. Keep the optional
  `trading_capital_cap_rupees` as min(), never as max().
- **The three-way minimum (risk, cash, capital), with `binding` named,** once M3 makes it fail closed.
- **The larger of the premium-stop loss and the modelled invalidation loss** for option sizing. It is conservative and
  matches the existing `option_guide._modelled` "larger of delta × move and reprice" (once M4 fixes the clock).
- **Never tighten the stop; `DOES_NOT_FIT` means skip (R-083).** This is the correct professional answer to "the trade
  is too big".
- **All-in loss per lot:** gross plus round-trip charges plus exit slippage, with half the live spread when quoted.
- **Break-even after costs shown as the only "break-even".** It fixes a real understatement (48.6 % against 44.4 %).
- **Removal of every invented fallback** (`risk_pct` 1.0, `daily_limit_r` 3.0, cap 4 %) and of clamping. Showing "your
  setting: X (recommended Y-Z)" respects D-004 and D-006.
- **The alert taxonomy** (FACT / ADVISORY / ACTION / CRITICAL), fire once per level, UNAVAILABLE never fires, and only
  three interrupts. It is consistent with the alert-fatigue evidence in 05-trading-domain §11. Fix only H4's trigger
  (M7).
- **Rejecting an IV-based expected move for the warning** because of the clock mismatch. Apply the same reasoning to
  theta and the reprice (M4).
- **Futures and short-option lots UNAVAILABLE** rather than guessed, until a read-only margin source is allowed (open
  question 5).
- **Honest source rows** ("could not reach", UNCONFIRMED Tharp 1 %, practitioner-only daily limit) and the panel
  disagreements in §12.
- **The worked examples as exact-paise fixtures.** Every number recomputes (section 5). State the rounding step (per
  component or per total) in the fixture, because example 3's 59.65 versus 59.6579 depends on it.
- **The safety tests** (no order verbs, no raw body in logs) and the staged migration, each step in the release window.
