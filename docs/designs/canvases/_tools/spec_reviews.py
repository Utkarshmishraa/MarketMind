D = r'C:\DONOTDELETE\MarketMind\docs\designs\\'


def patch(name, pairs, append=''):
    p = D + name
    s = open(p, encoding='utf-8').read()
    for a, b in pairs:
        assert a in s, (name, a[:90])
        s = s.replace(a, b)
    s = s + append
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', name)


patch('T-391-personal-trades-redesign.md', [
    ("Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL** for the user's sign-off on the UX design page.",
     "Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL, revised after the independent trader review**\n(`docs/reviews/2026-10/ux-T-391-trader-review.md`, SHIP WITH CHANGES; every must-fix applied, see section 16)."),
    ("""Account R vs trade R (T-389 7.1); sizing as min(by risk, by capital cap) from `risk_budget.yaml` (1R Rs 6,000, cap
Rs 12,000); every level in points, ₹ per lot and R; P&L always with its basis; open risk to stops in the strip. The
retired Rs 1,500 / Rs 2,500 amounts and "limit 5" never appear. "Trades today" is a count only. The daily 3R figure
appears only in Performance, labelled "information only".""",
     """**Labels.** "trade R" means result ÷ this trade's risk to the **stop recorded at entry**. The MIA rule stop at entry is
preferred, as the Tracker does; otherwise your own first stop. A later stop move never changes it and is shown as a
fact. "R (acct)" means rupees ÷ 1R. A bare "R" never appears.

**Sizing (T-400, pending its review).** 1R = your risk percent × Kite start-of-day cash, frozen for the day (demo
Rs 6,000 of Rs 3,00,000). Lots that fit = min(by risk on the all-in loss, by cash, by capital cap), with the binding
limit named. Risk at the stop includes exit charges and slippage.

**Strip.**
- Realised today (net, **including partial exits**).
- Open P&L (gross) with Kite age.
- Open risk to stops: "₹1,794 = 0.30 R (acct) + UNKNOWN (1 trade without a stop) · from LTP".
- Reconcile state.

The retired Rs 1,500 / Rs 2,500 amounts and "limit 5" never appear. "Trades today" is a count. The 3R daily figure is
dropped from this page (review Q5; R-100 sets no stop-the-day rule).

Every level is shown in points, ₹ per lot and R, and P&L always carries its basis."""),
    ("| C1 NIFTY 25050 PE | gross (98.30 − 80.75) × 65 = 1,140.75;", "| C1 NIFTY 25050 PE (charges = 0.01 R (acct) = 0.11 trade R) | gross (98.30 − 80.75) × 65 = 1,140.75;"),
    ("| Strip | net −331.96; gross −211.25; charges 120.71; open +357 |",
     "| Strip | realised net −331.96 (no partial exit today); charges 120.71; open −693 + 871 + 178.75 = **+356.75** |\n| T2 trade R | stop recorded at entry 108.00 (MIA rule; also your first stop): 13.40 ÷ 10.20 = +1.31; your stop moved to 104.00 at 11:30 (fact) |\n| C2 chased fill | idea entry 82.80, fill 92.60: +11.8%, slippage 9.80 × 65 = ₹637 = 0.11 R (acct); risk at stop 6.20 → 16.00 pts (₹403 → ₹1,040, 2.6x); slip past the stop 4.80 × 65 = ₹312 = 0.30 trade R |\n| E1 partial exit (Tue 06 Oct) | buy 60 @ 210.00; sell 30 @ 224.00, 30 @ 199.00: gross 420 − 330 = +90; charges 60 + STT 19.04 + NSE 8.99 + SEBI 0.03 + stamp 0.38 + GST 12.42 = 100.86; net −10.86; trade R +0.11 gross, −0.01 net |"),
    ("1. Should the trade file open step 7 (the review) automatically when a selected trade closes, or wait for a click?\n2. Price chart of a trade: on demand only (proposed). Equity curve and calendar: shown by default in Performance as\n   \"the answer\". Agree?\n3. Should the R distribution and the rule checks also include MANUAL journal trades, or Kite trades only (proposed:\n   Kite only, MANUAL counted separately)?\n4. Is the STOP_DISCIPLINE cut-off of −1.1 trade R right for options, where slippage past a stop is common?\n   (A domain assumption for the trader reviewer.)\n5. Should the 3R daily figure (`risk_budget.yaml daily_limit_r`) appear at all, given D-006, or only when the user turns guardrails on?",
     "Answered by the trader review: no auto-open, a \"Review ready\" chip instead (Q1); charts on demand everywhere here, with tables by default (Q2); Kite trades only, MANUAL separate (Q3); keep −1.1 labelled \"convention, unvalidated\" and always print the slip (Q4); drop the 3R figure (Q5).\n\n1. Should the nightly reconcile run automatically after the contract note arrives, or only on \"Reconcile day\"?\n2. Is the Console tradebook import still needed once the nightly reconcile reads the tradebook (it would be the same file)?\n3. Should a trade closed by the broker square-off carry its own outcome class (SQUARED_OFF) in the analytics?\n4. Learn mode default OFF during the session (as the review asks), ON outside it: agree?\n5. Domain assumptions: the RMS square-off charge (Rs 50 + GST per order, T-400 Z2) is to be verified on zerodha.com/charges; the Console export range is UNVERIFIED."),
], append='''

---

## 16. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 R labels and net R | "trade R" and "R (acct)" everywhere. C1 is +1.90 net, C2 is −1.36 net, and charges read 0.01 R (acct) = 0.11 trade R. The phone reads "risk ₹645 = 0.11 R (acct)". Open P&L is +₹356.75. The Teaching example was recomputed from C2 |
| 2 Denominator frozen at the stop recorded at entry | step 4 "Stop recorded at entry … (R uses this)". T2 events: stop set 108.00 at 11:13, moved to 104.00 at 11:30, so trade R is +1.31. Tracker fix: keep the stop history and use the first stop (`personal_trades.py:947-952`) |
| 3 Rule levels kept for unlinked trades | step 2 "MIA rule levels for this position (not an idea)" in points, ₹/lot and R. UNAVAILABLE with the reason when the levels request failed (T3) |
| 4 Partial exits | strip "Realised today (incl. partial exits)". Trade file "held 1 of 2 lots · realised … · open …". The E1 demo has three orders; there is a States tile |
| 5 15:15 and square-off | MIS/NRML tag on every row. "plan exit 15:15 · Zerodha MIS square-off 15:26 (Zerodha support, read 6 Oct 2026) · F&O close 15:40". TIME EXIT is CRITICAL at 15:15. Fact "exit by broker square-off"; "charges model may be incomplete" until the RMS charge is verified. EXPIRES TODAY; physical-settlement note for stock options |
| 6 Stop reached | T1 step 6 "past the stop 1.60 pts · ₹48 · since 11:41 · qty to exit 30 · exit is a limit order (no SL-M on options)". C2 "exit 3 min after the stop was reached" |
| 7 Chased fill cost | "Idea entry / your fill 82.80 / 92.60 (+11.8%)" · slippage ₹637/lot = 0.11 R (acct) · risk per lot ₹403 → ₹1,040 (2.6x) |
| 8 Calendar | built from `market_calendar.json`. 1 Oct 2026 is a Thursday; 2 Oct is an NSE holiday (marked); weekends are blank. E2 moved to Thu 01 Oct, E1 to Tue 06 Oct |
| 9 Charts on demand | Performance shows an equity table by day (net, cumulative, drawdown in ₹ and R (acct)) and a trade-R bucket table, each with "Open chart". The calendar is a table |
| 10 Night reconciliation | "Reconcile the day" block in Journal, import and reconcile. It matches fills against the Console tradebook by trade id, qty and price, compares modelled charges with the contract note, and shows differences without ever correcting them (T-376). Reconcile state in the strip; States tile |

Should-fix applied:
- open risk "known + UNKNOWN · from LTP"; T3 "no stop alert can fire";
- after Set my stop the chip reads "OPEN · STOP SET" (no HOLD);
- trade count only;
- lots by risk on the all-in loss (T-400);
- why and glossary as overlays; Learn default OFF in session;
- weekly rule adherence x/n per rule; max drawdown in R (acct); "Average trade R (net)";
- the phone has Copy and the NO STOP count.

Domain fixes:
- the NIFTY VWAP cause renamed "NIFTY FUT VWAP lost" (D-002);
- the stop-and-trail glossary includes your own stop;
- the Console export range is marked UNVERIFIED;
- the month view shows "needs n 20" for every rate.
''')

patch('T-392-market-insight-redesign.md', [
    ("Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL** for the user's sign-off on the UX design page.",
     "Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL, revised after the independent trader review**\n(`docs/reviews/2026-10/ux-T-392-trader-review.md`, SHIP WITH CHANGES; every must-fix applied, see section 16. Where\nthis section and older text below disagree, section 16 wins)."),
    ("1. Are the five questions the right ones, or should \"Is this option liquid and fair?\" merge with \"What do the rules read?\"\n2. Should the option-seller strategies (iron condor with model POP) stay visible at all? MarketMind's ideas are long\n   options only (proposed: Reference, collapsed).\n3. The strike OI bars and the index chart are shown as answers; all other charts are on demand. Agree?\n4. Should the context summary move server-side into one shared builder now (recommended), or keep the two readers until a later release?\n5. Domain assumption for the trader reviewer: on expiry Tuesday after 15:15, should the band switch to the next weekly\n   series by default?",
     "Answered by the trader review: the seller view goes to Reference, collapsed (Q2); no chart is shown by default, and numbers answer Q1 and Q5 (Q3); one shared builder now, with one stale threshold (Q4); never switch series by itself, show the next series alongside on expiry day (Q5).\n\n1. Which single stale limit for the band and the desk card: 120 s (labels.js) or 180 s (market_context.yaml)?\n2. Should NIFTY FUT (price, basis, futures VWAP) become a permanent band card, not only the 15:15 proxy?\n3. Are the five questions the right ones after the renames (\"Where is open interest concentrated?\", \"Is this option liquid, and what does it cost?\")?\n4. Should delta and theta per lot also appear on the desk case file's step 4?\n5. Domain assumption to confirm: India VIX before 09:15 (options have no pre-open; NSE VIX methodology, D-004)."),
], append='''

---

## 16. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 Charts on demand | No chart by default anywhere on the page. Q1 is a numeric strike table (CE OI \\| strike \\| PE OI, in L and lots, with ΔOI; shading only). Q5 answers with numbers: O/H/L, previous session H/L/C, change, position between the largest OI strikes, VIX, breadth, NIFTY FUT and basis. "Open chart" and "Open in Live chart" are available |
| 2 Not support/resistance | Q1 renamed "Where is open interest concentrated?". Each side shows the top strike, runner-up, margin and WEAK under 15% (call 25,300 at 4.4% over 25,200 = WEAK; put 25,000 at 15.6%), the recorded ATM ±20 window, and the WALLS_CAVEAT text (`options.py:153-155`) |
| 3 Two indexes, two names | "Flow agreement index" (band, Q2) and "Rule agreement index" (Q4), phone included, each with its source; "lean bullish" dropped |
| 4 No cherry-picking | the band shows counts per side ("C 3·1·1 · P 2·2·1": calls 3 LB · 1 SC · 1 UN, puts 2 SB · 2 LU · 1 UN), with the strikes under "why?" |
| 5 Q3 from the real quote | renamed "Is this option liquid, and what does it cost?". Bid/ask from Kite depth with its age; spread in ₹, ₹/lot and % of premium against 2.0%; volume and OI in lots. Delta in ₹/lot per 10 index points and theta in ₹/lot per day, both "model, IV x%". On expiry day IV and theta are labelled unstable. Cost of 1 lot and lots that fit the capital cap; the largest OI strike in the way, with its distance |
| 6 Baselines | every Δ reads "vs previous session (06 Oct)"; `oi_change_status` LOADING is a state; at 09:10 all option data is dated previous session |
| 7 PCR window | "recorded ATM ±20 window", never "all" |
| 8 Seller view | moved to Reference, collapsed: "Short strangle: sell 24900 PE and 25300 CE (two legs; not an iron condor). Model POP 61% (risk-neutral), not a measured hit rate" |
| 9 Teaching review | context at entry and at exit shown as facts only; no PCR threshold (1.0 or the 0.7/1.2 bands) is taught as a signal; PCR's two readings (writing or hedging) are taught |
| 10 Expiry and stale | one stale limit shared by the band and the desk card (Q1). Real expiry with holiday shift (next weekly Mon 19 Oct, 20 Oct holiday); never an automatic series switch. From 15:15: "spot frozen · expiring series settles on the 15:30 index close · options trade to 15:40", with NIFTY FUT as a labelled live proxy and spot-based values UNAVAILABLE |

Should-fix applied:
- a deep-linked strike is added to the Q3 picker;
- writer pressure and dominant writer placed in Q2;
- radar weights and confluence labelled uncalibrated;
- band "why?" is one action per click and an overlay;
- the phone band has expiry, per-card age and the stale limit;
- the OI glossary explains units vs lots (NSE contract = lot);
- "expiring OI unwinds by design" replaced by "extinguished at settlement, often builds intraday from same-day writing";
- max pain defined as the strike with the smallest summed intrinsic value (`options.py:150-152`);
- "VIX from the pre-open" marked UNVERIFIED.
''')
