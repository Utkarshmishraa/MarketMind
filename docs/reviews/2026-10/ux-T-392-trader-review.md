# T-392 Market insight redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead (read-only). Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The structure is right:
- a context band;
- five questions, each with a factual answer card;
- "from <old tab>" panels;
- a field checklist with locations;
- one shared context builder that is never a gate.

That beats twelve tabs. The content needs fixing:
- Q1 sells OI walls as support and resistance, against the service's own caveat.
- Q3 claims bid/ask is unavailable when the feed carries it.
- Two different "Agreement index" values are on screen.
- The band's build-up summary misstates the chain.
- Charts are shown by default, against the user's decision.

All of these are wording, data-binding and default-visibility fixes.

| Moment | Under 10 s? | Blocker |
|---|---|---|
| 09:10 bias | No | no prior high/low/close, no event flag, data not dated "previous session"; doubtful VIX pre-open claim |
| 10:30 CE strike check | No | no spread; picker only ATM ±2; no delta or theta per lot |
| Expiry Tue 14:30 | Partly | weak max-pain caveat; IV and theta not flagged unstable |
| Data stale | Mostly | right treatment; two stale thresholds behind one builder |
| Beginner: PCR, build-up | Partly | wrong ΔOI baseline taught; PCR's two readings missing |

## 2. Must-fix

1. **Charts on demand.** Why: the user decided charts open on demand except on the Live chart page. Change:
   - Q5's answer becomes numbers: O/H/L, previous close and change, position between the walls, VIX, breadth. Add "Open chart" and a link to Live chart.
   - Q1 becomes a numeric strike table: CE OI | strike | PE OI, in L and lots, with ΔOI. Shading only, no chart.
   - This answers Q3.
2. **Q1 is not "support and resistance".** Why: WALLS_CAVEAT (`options.py:153-155`) says there is no evidence that the largest-OI strike acts as either. The holder side is unobservable, and a wall flips when its margin over the next strike is below 15%. The demo call wall 25,300 (92.5 L) leads 25,200 (88.4 L) by only 4.6%, so it is WEAK, yet it is shown as firm. Change:
   - Rename Q1 "Where is open interest concentrated?".
   - Each wall shows its runner-up, margin, a WEAK flag and the "recorded ATM ±20" window.
3. **One name per index.** Why: the band shows "Agreement index 64 · lean bullish" (the flow index), while Q4 shows "Agreement index 38 · mixed". That brings back problem P5. Change: use "Flow agreement index" and "Rule agreement index", phone included, each with its source. Drop "lean bullish".
4. **The band must not cherry-pick.** Why: "CE LB · PE SB" hides an ATM ±2 mix of calls 3 LB / 1 SC / 1 UN and puts 2 SB / 2 LU / 1 UN. Change: counts per side, with the strikes listed under "why?".
5. **Q3 from the real quote.** Why: at 10:30 the question is what exiting one lot costs. "Bid-ask is not in the Insight feed" is false: `options.py:102` reads best bid/ask from Kite depth, `atm_api` exposes them (`chain.py:108`), and the archive stores them. Change:
   - Show bid/ask, the spread in ₹, in ₹/lot and as % of premium against the 2.0% limit, with the quote age.
   - Rename Q3 "Is this option liquid, and what does it cost?". "Fair" is unanswerable while IV percentile is n/a (T-320).
   - Add delta (₹/lot per 10 index points) and theta (₹/lot per day), labelled "model, IV x%".
   - On expiry day, label IV and theta "unstable: under 1 day to the 15:30 settlement instant" (`years_to_expiry`).
6. **State the baselines.** Why: price change is measured from the previous close and OI change from previous-session OI (`options.py:96-101`). The design says "since the open", and States calls opening OI change "small and noisy". Change:
   - Every Δ reads "vs previous session (dd Oct)".
   - `oi_change_status` LOADING is visible.
   - At 09:10, all option data is dated previous session.
7. **PCR window.** Why: "all quoted (ATM ±20)" contradicts itself. The service's own label is "ALL_RECORDED (the quoted ATM+-20 window, not every listed strike)" (`options.py:237`), and NIFTY lists strikes far wider (R-05). Change: "ATM ±20 recorded window", never "all".
8. **Seller view out of Q4.** Why: "iron condor 24900 PE – 25300 CE · model POP 61%" next to the rule readings reads as a success rate. Those two legs are a strangle, not a condor, and MarketMind ideas are long only. Change: move it to Reference, collapsed (answers Q2), with the legs corrected and "model POP (risk-neutral), not a measured hit rate".
9. **The teaching review must not imply an edge.** Why: "Changed against you: PCR crossed below 1.0" and "context turned before the exit" treat PCR as predictive, and 1.0 is an invented threshold (the bands are 0.7 and 1.2, `market_context.yaml`). Change: show the context at entry and at exit as facts only.
10. **Expiry and stale behaviour.** Change:
    - Use one stale threshold for the band and the desk card (`labels.js` 120 s vs `market_context.yaml` 180 s), because they now share one builder.
    - Show the real expiry with any holiday shift: the next weekly expires Mon 19 Oct, because 20 Oct is a holiday (RV-006, NSE/FAOP/68747).
    - Q5: never switch series by itself. Show the next series alongside on expiry day.
    - From 15:15 show: "spot frozen · expiring series settles on the 15:30 index close (`session_schedule.yaml`) · options trade to 15:40", with NIFTY FUT as a labelled live proxy (RV-003).

## 3. Should-fix

- A deep-linked strike outside ATM ±2 must still appear in the Q3 picker.
- Q3: "1 lot ₹5,174 · capital cap ₹12,000 fits 2", plus the distance from the strike to the wall in the trade's way.
- Writer pressure, dominant writer and straddle decay are mapped but appear in no question. Place them.
- Radar weights and corridor confluence: label them "uncalibrated".
- A band "why?" also opens the glossary card and pushes the layout down mid-session. One action per click; render the card as an overlay.
- Phone: no expiry/DTE in the band, no per-card age and no stale tile. The Q5 chart is promised but absent.
- The OI glossary says "contracts … in units". NSE calls a lot a contract, while Kite reports units. Confirm the unit of the `min_option_volume/oi` gate floors (T-389 review §5).
- "Expiring OI unwinds by design" is inaccurate: OI is extinguished at settlement, and on expiry day it often builds intraday from same-day writing.
- Teach PCR's two readings (put writing or put hedging; OI cannot tell which), and teach that one trade can open or close a position for either side.

## 4. Missing information

- **09:10:** previous-day high/low/close, the event-day flag (`event_calendar.yaml`), the expiry-day flag.
- **Futures:** NIFTY FUT price, basis and VWAP (D-002 "futures VWAP later").
- **Option:** delta and theta per lot, IV vs the previous session, ATM straddle change since the open.
- **Walls:** runner-up, margin and movement through the day (`migration_velocity_pts_hr` is null).

## 5. Domain errors

- Walls described as support/resistance (`options.py:153`).
- Max pain glossary "buyers would lose the most": the service defines it as the strike where "the summed intrinsic value of all options … is smallest", with the caveat "no evidence it attracts price" (`options.py:150-152`).
- Δ measured "since the open": the baseline is the previous session.
- "All quoted (ATM ±20)": see must-fix 7 (`options.py:237`; R-05).
- A two-leg "iron condor".
- Two agreement-index values on one screen.
- "VIX shown from the pre-open": India VIX is computed from NIFTY option quotes, and options have no pre-open. UNVERIFIED; confirm against NSE's India VIX methodology (D-004).
- Default charts, against the user's decision.
- Correct: lot 65 (R-01); Tuesday expiries on 13 Oct (weekly) and 27 Oct (BANKNIFTY monthly); corridor PCR 0.80, strike PCR 0.68; straddle 0.70%; spot frozen 15:15-15:35 while options trade to 15:40 (RV-003); index VWAP UNAVAILABLE (D-002); VIX as context only (D-005).

## 6. Keep

- Band; questions instead of tabs; answer cards with source, age and "why these readings?".
- "From <old tab>" provenance and the field checklist with locations.
- One builder, never counted in any gate; "Kite-derived: not independent confirmation".
- Unclassified shown; "consistent with, not proof"; unvalidated/uncalibrated labels.
- OI in lots and the cost of one lot; polling only for the open question; zero chart requests before a drawer opens; read-only phone; paper bot as Reference.
