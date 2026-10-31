# T-392: Market insight redesign, "context first, then questions"

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL, revised after the independent trader review**
(`docs/reviews/2026-10/ux-T-392-trader-review.md`, SHIP WITH CHANGES; every must-fix applied, see section 16. Where
this section and older text below disagree, section 16 wins).
Docs only. Canvas: `docs/designs/canvases/market-insight/` (`canvas.json`, `Main`, `Phone`, `States`, `Teaching`
`.dc.html`). All figures are **DEMO data**; the internal arithmetic is checked in section 6.

The base is the native page built in T-387 (`app/market-insight`, `components/market-insight/*`, 12 tabs) and its
field checklist (`tests/market-insight-fields.test.jsx`). Every field of the checklist stays reachable. Every Insight
number is Kite-derived and never counts as independent confirmation of Kite. Decision support only.

---

## 0. Summary

1. **Context first.** One band answers "what is the market doing near the money right now". It shows spot and expiry
   (ATM, step, trading days), PCR **by named window** (ATM ±2 corridor and recorded ATM ±20 window), OI walls with their
   distance in points, build-up near the money, the **flow and rule agreement indexes ("not a probability", named separately)**, VIX as volatility
   context only (D-005), and the data state (source, Kite age, "Kite-derived").
2. **Then questions, not tabs.** Twelve tabs become five questions plus a Reference corner:
   - Where is open interest concentrated?
   - Who is building positions?
   - Is this option liquid, and what does it cost?
   - What do the rules read?
   - How is the index moving?
3. Each question opens with a **factual answer card** (one or two sentences, with source and age, "why these
   readings?", and glossary terms), then the detail panels taken from the old tabs, each labelled "from <old tab>".
4. **Charts are reference only**: on-demand drawers, except where the chart is the answer. That is the index chart in
   "How is the index moving?" and the strike OI bars in "Where is open interest concentrated?".
5. **The same context feeds the Orchestrator case file**: one context summary per underlying, built once. The desk's
   "Market context" card is a subset of it with a deep link back to the right question and strike.

---

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | Twelve tabs, so the trader hunts: open interest appears in 6 tabs, PCR in 5 with different windows, walls in 3 | `MarketInsight.jsx TABS`; field checklist (oi, chain, smartMoney, atm, confluence screens) |
| P2 | Tab names describe tools, not questions ("Strike buildup lab", "Smart OI trends", "Price vs OI matrix") | `TABS` |
| P3 | Charts are loaded as whole tabs (index chart, option chart, OI timeline, quadrant, Smart OI) | `IndexChartTab`, `OptionChartTab`, `OiAnalyticsTab`, `StrikeLabTab`, `SmartOiTab` |
| P4 | One tab is not applicable (the paper trade bot) but sits beside live data | `TradeTrackerTab` "Not applicable" |
| P5 | The Orchestrator's market-context panel reads Insight separately, with its own thresholds; the two screens can disagree | `context-panel.js`, `config/market_context.yaml`, `components/market-insight/lib/labels.js` |
| P6 | Liquidity in units (OI "79.00 L") while the trader buys lots | field checklist `OI: 79.00 L (+1.50 L)` |

Kept: the T-372 honesty labels (agreement index, "Rule match (unvalidated)", "Score (uncalibrated)", PCR window on
every PCR, "consistent with", Unclassified build-up), the KITE_LIVE badge, "not available" for fields the service
does not send, Kite login via Settings only.

---

## 2. Trader's jobs by phase

| Phase | Question | Answer first |
|---|---|---|
| Pre-open 09:00-09:15 | Where are yesterday's walls; gap; VIX | context band with yesterday's date on OI, the pre-open gap |
| 09:15-09:30 | Is the opening move building positions or just noise? | Q2. Many strikes read Unclassified (materiality), and the page says why |
| In session | Before approving an idea on strike X: is it liquid, is IV dear, where is the wall? | the desk links to Q3 for that strike, then Q1 |
| Last hour, expiry Tuesday | What happens to OI on the expiring series; is spot frozen? | expiry and frozen-spot states (section 7) |
| After close | What did positioning do today? | historical mode with the date |

---

## 3. Information architecture

```
Market insight
├─ Strip: pair (NIFTY & BANKNIFTY | FINNIFTY & MIDCAP) · context index · session + IST · KITE_LIVE + age ·
│         "Kite-derived: not independent confirmation" · Learn · Tour · DEMO/LIVE
├─ Context band (selected index), each card with "why?":
│     Spot · expiry │ PCR by window │ OI walls │ Build-up ATM ±2 │ Agreement index │ Volatility · data
├─ Questions (left rail; a top row of chips on the phone)
│  Q1 Where is open interest concentrated?   Q2 Who is building positions?   Q3 Is this option liquid, and what does it cost?
│  Q4 What do the rules read?             Q5 How is the index moving?     Reference: original paper bot
└─ Question view: answer card → detail panels ("from <old tab>") → on-demand chart drawers
```

---

## 4. Layouts

### 4.1 1366x768

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ [NIFTY & BANKNIFTY][FIN & MID] [NIFTY][BANKNIFTY] OPEN 11:42 · KITE_LIVE 4 s · Kite-derived │ Learn │ Tour  │
├──────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ SPOT·EXPIRY why│ PCR BY WINDOW why│ OI WALLS why     │ BUILD-UP ±2 why │ AGREEMENT why│ VOLATILITY·DATA why │
│ 25,184.30 ▲0.42│ 0.80 · 0.94      │ 25,000 / 25,300  │ CE LB · PE SB   │ 64 / 100     │ VIX 12.84           │
│ ATM 25,200 · 4d│ ATM±2 · all ATM±20│ -184 / +116 pts │ 25,150-25,250   │ not a prob.  │ context only · 4 s  │
├─────────────────────┬────────────────────────────────────────────────────────────────────────────────────┤
│ ASK A QUESTION      │ Where is open interest concentrated?                        [why these readings?]     │
│▸Support/resistance  │ Put OI is largest at 25,000 and call OI at 25,300: a 300-point range, spot 116    │
│ Who is building?    │ points under the call wall. Max pain 25,150.        NIFTY · KITE_LIVE 4 s          │
│ Liquid and fair?    ├──────────────────────────────────────┬─────────────────────────────────────────────┤
│ What rules read?    │ Strike OI ATM ±4 (bars: the answer)   │ Walls and max pain                          │
│ Index moving?       │ 25000 ▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏▏         │ put wall 25,000 · 95.0 L · -184 pts         │
│ Reference: paper bot│ ...                                   │ call wall 25,300 · 92.5 L · +116 pts        │
│                     ├──────────────────────────────────────┴─────────────────────────────────────────────┤
│                     │ Intraday OI timeline (ATM ±20) · chart, reference only            [Open chart]     │
├─────────────────────┴────────────────────────────────────────────────────────────────────────────────────┤
│ Feeds the Orchestrator case file: corridor PCR, walls and distance, build-up at the idea's strike, age     │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 4.2 1920x1080

The band is one row of six cards. Questions rail 270 px. Detail panels are two-up, and Q2's ATM ±2 table shows
CE | strike | PE without horizontal scroll.

### 4.3 Phone 390x844

The strip with the index switch and source age. The band is a 2 x 2 grid (spot, PCR, walls, agreement). Questions are
large buttons. The answer card has three key rows. Charts open on the desk PC, except the index chart in Q5.
Read-only; nothing to write.

---

## 5. Questions: content and old-tab sources

| Question | Answer card (facts) | Panels shown | On demand (drawer) |
|---|---|---|---|
| Q1 Where is open interest concentrated? | the walls with OI and the distance in points, the range between them, max pain ("a reading, not a target"), near-wall flag (`market_context.yaml walls.near_wall_pct` 0.3%) | strike OI bars ATM ±4 (**the answer, shown**); walls, max pain, ATM straddle | intraday OI timeline (ATM ±20) |
| Q2 Who is building positions? | build-up classes at the strikes nearest spot, CE and PE, "consistent with, not proof" | the ATM ±2 build-up table (CE OI, ΔOI, LTP, class \| strike \| PE class, LTP, ΔOI, OI, strike PCR); OI-change premium flow (net, PE/CE short-build-up premium, flow agreement index) | strike build-up lab quadrant (with play); Smart OI trends (OHLC + Smart OI flow + volume) |
| Q3 Is this option liquid, and what does it cost? | for the chosen strike: premium with age, volume and OI **in lots**, IV, IV percentile ("n/a until 20 sessions", T-320), cost of 1 lot, the gate floors met or not, expiry with trading days and the theta note | the strike picker ATM ±2 for CE and PE; liquidity and fairness card; "bid-ask is not in the Insight feed; the Orchestrator gate reads it from the live quote" | price vs OI for the strike (CE/PE price, straddle + strike PCR, OI, OI change); 5-minute option chart with OTT and ADX/DMI |
| Q4 What do the rules read? | which strikes meet a rule condition (unvalidated), the agreement index, "no edge shown" | the rule readings table (reading, score (uncalibrated), reason); confluence and radar summary (corridor confluence, radar weights, state, AlphaTrend/TrendDir, Shonya, proximity); "Seller view (reference)" for option-seller strategies with model POP (risk-neutral) | the full ATM ±2 signals matrix with 5m chart buttons |
| Q5 How is the index moving? | change from the previous close in points and %, position between the walls, VIX change | **the index chart (the answer, shown)**: 1/3/5/15 m, walls marked; open/high/low, previous close, VIX, breadth (with the number quoted), index VWAP UNAVAILABLE (D-002) | — |
| Reference | "MarketMind never trades; the original paper bot is kept for comparison" | the bot's statistics and journal, read-only | — |

The ticker cards (all indices with range bars) move to the strip popover and to Q5.

---

## 6. Honest labels and arithmetic

- No certainty %, conviction or "AI top pick" (checklist honesty test). The "Agreement index" always carries "not a
  probability". "Score (uncalibrated)". "Rule match (unvalidated)". "Model POP (risk-neutral)".
- Every PCR names its window: "ATM ±2 corridor", "strike", "recorded ATM ±20 window". Bands 0.7 / 1.2 come from
  `market_context.yaml pcr` and are labelled "convention, uncalibrated".
- Build-up classes are shown as the service gives them; "Unclassified" below materiality.
- "Kite-derived: not independent confirmation" sits in the strip and in the Orchestrator context card.
- Units: OI in lakh units **and** in lots (units ÷ lot size from the instrument list), never ambiguous.

DEMO checks: corridor PCR = PE OI (72.6 + 68.1 + 60.3 + 44.0 + 30.2 = 275.2 L) ÷ CE OI (41.2 + 52.0 + 88.4 + 71.0 +
92.5 = 345.1 L) = 0.80. The strike PCR at 25200 is 60.3 ÷ 88.4 = 0.68. 25200 CE OI 88.4 L ÷ 65 = 1,36,000 lots. ATM
straddle 79.60 + 96.20 = 175.80 = 0.70% of 25,184.30. Distances: 25,300 − 25,184.30 = 115.7 points (0.46%) and
25,184.30 − 25,000 = 184.3. Change: 25,184.30 − 25,079.60 = +104.7 (+0.42%). 1 lot of 25200 CE = 79.60 × 65 = ₹5,174.

---

## 7. States

Data states: LIVE (KITE_LIVE, age < 120 s), STALE (amber with age; `STALE_AFTER_SECONDS` 120), FROZEN (index spot
15:15-15:35: spot-based values such as spot vs strike, ATM, IV, max pain distance read UNAVAILABLE; OI and premiums
stay live to the F&O close at 15:40), CLOSED (last snapshot with time), UNAVAILABLE (service or field missing, with
the reason). Page states: pre-open (yesterday's OI dated), opening minutes (noisy, many Unclassified), expiry Tuesday
(OI on the expiring series unwinds by design; the next series alongside; a holiday Tuesday moves to the previous
trading day), service down (band UNAVAILABLE; the desk card says "Market context unavailable"), field not provided,
pair switch (keeps the question and strike), paper bot not applicable, market closed (historical mode), DEMO, phone
read-only. See `States.dc.html`.

---

## 8. How it feeds the Orchestrator case file

- **One builder, two screens.** The context summary per underlying (corridor PCR with its window, all-quoted PCR,
  walls and distances, near-wall flag, build-up at ATM ±2 and at the idea's strike, agreement index, source and age)
  is built once on the server from Insight data and `market_context.yaml`. Today's `GET
  /api/orchestrator/market-context` is the natural home (it already caches per symbol for 15 s). The Market insight
  band and the Orchestrator case-file "Market context" card read the same object, so the two screens can never disagree.
- **Subset on the desk:** corridor PCR (window named), the wall in the trade's way with its distance, build-up at the
  idea's strike, agreement index, Insight age. Label: "context, not confirmation".
- **Deep link:** "Open in Market insight" on the desk card opens `/market-insight?index=NIFTY&q=q3&strike=25200CE`.
- **Never a gate:** context is shown in step 3 and the side card only. It is not counted by `risk_gate`, the backtest
  gate or any approval (Kite-derived, ARCHITECTURE section 2).

---

## 9. Teaching the user

The same five patterns as T-389 section 13:
- "why?" on every band card and every answer card.
- Glossary terms: OI, OI build-up, PCR window, IV and IV percentile, ATM ±2, OI wall, max pain, agreement index,
  Kite-derived, model POP, rule match (unvalidated), volatility context.
- A 5-step tour: band, questions, answer card, charts on demand, link to the desk.
- Learn lines under each answer card, for example "Short build-up = price down with OI up: consistent with new
  writing, not proof of who traded."
- The after-the-close review on Personal trades can show "context at your entry vs at your exit" from the stored snapshot.

Sources: `labels.js`, `market_context.yaml`, T-372, D-002, D-005, D-009.

---

## 10. Performance budget

| Item | Budget |
|---|---|
| Polling | session 15 s, indices 5 s and provider 30 s, as today; question data **only for the open question** (today only the active tab's data is polled, and that is kept); all paused while hidden |
| Context band | one request per index to the shared context endpoint (cached 15 s server-side) |
| Charts | zero chart requests until a drawer opens, except Q5's index chart (loaded when Q5 opens) and Q1's strike OI bars (from the OI payload, no chart library) |
| Patch | tables keyed by strike, patched in place; CLS 0 |
| Payload | the chain trimmed to the visible window (ATM ±2 / ±4 / ±10 chosen in the panel) |

---

## 11. Mapping: 12 tabs to the new structure (every field kept)

| Old tab | New place | Fields (field-checklist screen) |
|---|---|---|
| Live ATM ± 2 signals & matrix | Q2 build-up table; Q4 rule readings and the full matrix drawer; band (corridor PCR, ΔOI) | atm: strike matrix, buy/sell filters, top rule matches, spot & ATM, corridor total OI and CE:PE change, OI difference, corridor PCR, spot OTT & ADX, per-strike LTP/OI/ΔOI/build-up/OTT, strike PCR, dominant writer, action signal (rule match), T1/SL, credit/target, no-rule reason, score (uncalibrated), band, 5m chart buttons |
| Option confluence (ATM ± 2) | Q4 confluence summary; Q2 positioning flow; Q3 IV and volume per strike | confluence: index, corridor ±2/±3/±5, filters, high-score filter, spot, ATM, step/scope, overall confluence, PCR, net ΔOI, key anchors (support/resistance), CE & PE positioning flow, price behaviour (AlphaTrend, TrendDir, Shonya, proximity), per-strike OI/ΔOI/LTP/Vol/IV/flow/ΔDiff/PCR/score/bias, signal and interpretation, 5m chart, distance/moneyness |
| Index chart | Q5 (shown: the answer) | indexChart: index, interval 1/3/5/15 m, live candles |
| Option chart | Q3 drawer | optionChart: index, CE/PE, 5-min candles, ATM ±2 pills with LTP and OTT state, trigger badge (rule reading, unvalidated), premium, OTT line, distance from OTT, OI, build-up, option ADX, MAVG "not available", ADX & DMI panel, ATM ±2 table |
| Signal radar & trade guide | Q4 (readings, radar weights, state, agreement index); "Seller view (reference)" | radar: spot, regime title (rule match), agreement index, score, confluence radar weights, direction, state, positioning/price/walls/straddle, top rule match, option seller/buyer, lot, strategy, model POP, legs, net credit, cushion, theta, max risk, target exit, stop loss, rationale, regime, execution note |
| Smart trade bot | Reference corner | tracker: all statistics, journal and MAE/MFE, "not applicable" |
| Call vs put OI analytics | band (all-quoted PCR, walls); Q1 strike OI bars and the OI timeline drawer | oi: source badge, spot, PCR with its window and bias text, writer pressure, put/call walls with OI, OI timeline HUD (time, spot, PE/CE OI, diff, PCR), strike OI window ±10/±15/±20, change/total modes, legends, ATM, max pain |
| Strike buildup lab | Q2 drawer | lab: pair, live/historical, ±5/±7/±10, all/calls/puts, the four build-up counts, quadrant, ATM, spot, axes, watermarks, bubbles, play/live, time, hover card |
| Price vs OI matrix | Q3 drawer | pvo: index, mode, date, expiry, timeframe, strike/ATM, strike matrix hero, spot, straddle, strike PCR, live state, CE/PE price, straddle premium, CE/PE OI, insight, the six panels |
| Smart OI trends | Q2 drawer | smartOi: symbol, expiry, interval, mode, date, range, strike bounds, spot, refresh, legend, OHLC, Smart OI, put/call OI change, PE-CE, OI PCR, Vol PCR, neutral 1.00, selected candle |
| Option chain matrix | Q1 (walls, max pain), Q2 (classes), Q3 (LTP, IV, volume, OI per strike); the full chain in a Q3 panel "Full chain" | chain: symbol, ±2/±10/±15/all, centred/table, spot, ATM, PCR with its window, max pain, ATM ±2 buying/selling, source, call/put headers, build-up, volume, OI change %, OI, LTP, strike, signal, IV, max pain tag |
| Smart money & walls | Q2 OI-change premium flow; Q1 walls, range, straddle | smartMoney: flow title, source, spot, flow agreement index /100, bias, label, net classed premium flow, PE/CE short-build-up premium, flow bias, OI walls & straddle, range, put floor, call resistance, ATM straddle with decay |
| Header + ticker | strip (pair, session, source, Kite link, refresh); Q5 and the strip popover (index cards with range, VIX, breadth) | header, ticker |

The field-checklist test stays and gains a `location` column. Every field must render inside its new question, so a
regrouping can never silently drop one.

---

## 12. Trader's checklist

- **Can the trader answer in 10 seconds without hunting?** The band answers "what now". Each question opens with one
  factual answer and its age.
- **Points, ₹, lots and age together?** Walls in points from spot; liquidity in lots and the cost of 1 lot in ₹; the
  age on every card.
- **Certainty or advice?** None. The agreement index is "not a probability"; rules are unvalidated; seller strategies
  are "reference"; context is never confirmation.
- **09:16:** the opening-noise state; many Unclassified; yesterday's walls dated.
- **15:20 on expiry Tuesday:** spot frozen (spot-based values UNAVAILABLE); expiring-series OI caveat; the next series alongside.
- **Kite stale:** amber with the age in the band and on every card; the desk card greys too.

---

## 13. Open questions (5)

Answered by the trader review: the seller view goes to Reference, collapsed (Q2); no chart is shown by default, and numbers answer Q1 and Q5 (Q3); one shared builder now, with one stale threshold (Q4); never switch series by itself, show the next series alongside on expiry day (Q5).

1. Which single stale limit for the band and the desk card: 120 s (labels.js) or 180 s (market_context.yaml)?
2. Should NIFTY FUT (price, basis, futures VWAP) become a permanent band card, not only the 15:15 proxy?
3. Are the five questions the right ones after the renames ("Where is open interest concentrated?", "Is this option liquid, and what does it cost?")?
4. Should delta and theta per lot also appear on the desk case file's step 4?
5. Domain assumption to confirm: India VIX before 09:15 (options have no pre-open; NSE VIX methodology, D-004).

---

## 14. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-392.1 | Shared context summary builder (server) used by both screens | `core/orchestrator/market_context*.py`, `config/market_context.yaml` | one object; the desk card and the band match field by field | pytest |
| T-392.2 | Context band | new `components/market-insight/ContextBand.jsx` | six cards, each with window, age and "why?" | vitest |
| T-392.3 | Question shell and answer cards | `MarketInsight.jsx`, new `Questions.jsx`, `AnswerCard.jsx` | the old tab state maps to a question; deep link `?q=&strike=` | vitest |
| T-392.4 | Q1-Q5 panels from the existing tab components (no data change) | the existing tab components split into panels | the field checklist passes with locations | `market-insight-fields.test.jsx` |
| T-392.5 | Chart drawers on demand; Q5 chart shown | `CandlesChart.jsx`, `MultiLine.jsx`, drawer | zero chart requests before opening (except Q5) | vitest + e2e |
| T-392.6 | Lots alongside units *Codex* | `lib/format.js` | OI shown as L units and lots | vitest |
| T-392.7 | Frozen-spot and expiry states | `usePoll.js`, labels | 15:15-15:35 spot-based UNAVAILABLE | vitest with a fake clock |
| T-392.8 | Desk deep link "Open in Market insight" | `context-panel.js` | opens the right question and strike | e2e |
| T-392.9 | Teaching content for this page | `teach-content.yaml` | sources exist; honesty test extended | node + vitest |
| T-392.10 | Phone layout | CSS | 390x844: no horizontal scroll | e2e |

---

## 15. Canvas

`docs/designs/canvases/market-insight/`:
- `Main.dc.html`: interactive. Pair and index, band "why?", questions, strike picker, chart drawers, glossary, Learn mode, tour.
- `Phone.dc.html`: band, questions, answer card.
- `States.dc.html`: data lifecycle, build-up classes, rule readings, page states.
- `Teaching.dc.html`: patterns, glossary, tour.


---

## 16. Revision after the trader review (8 Oct)

| Must-fix | Change in spec and canvas |
|---|---|
| 1 Charts on demand | No chart by default anywhere on the page. Q1 is a numeric strike table (CE OI \| strike \| PE OI, in L and lots, with ΔOI; shading only). Q5 answers with numbers: O/H/L, previous session H/L/C, change, position between the largest OI strikes, VIX, breadth, NIFTY FUT and basis. "Open chart" and "Open in Live chart" are available |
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
