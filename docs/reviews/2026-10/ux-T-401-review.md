# T-401 Portfolio redesign: trader and UX review

Date: 8 Oct 2026. Read: `T-401-portfolio-redesign.md`, `canvases/portfolio/project/{Main,Phone,States,Teaching}.dc.html`, `app/portfolio/page.jsx`, `broker_controller.py`, `holdings_controller.py`, `holdings_sync_service.py`, `zerodha_service.py`, `margins_service.py`, `lib/web-access.mjs`, T-391 spec, `tokens.json`. Kite Connect v3 portfolio docs (https://kite.trade/docs/connect/v3/portfolio/, read 8 Oct 2026). Prototype figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The direction is right. Advice, probabilities and win rates are gone. "In profit / in loss" is a count, the chart is on request, and margins are not fetched at all. The demo arithmetic checks out. The gaps are Kite semantics (T1, pledged, day change), the clock (auction freeze, expired token), the phone over plain HTTP, and a teaching canvas copied from Market insight.

## 2. Must-fix

1. **Quantity must follow Kite: T1, pledged, and where today's buys live.**
   - Why: Kite's holdings `quantity` is "Realised Quantity(T+2)". `t1_quantity` is separate, and `collateral_quantity` is "Quantity used as collateral". The backend keeps only `quantity` (`holdings_sync_service.py:109`), so shares bought yesterday are missing and P&L and weight are wrong. A CNC buy made today is a Kite *position*, not a holding, so it appears only in Personal trades.
   - Change: Qty = quantity + t1_quantity, with a "T1 n" tag and a "pledged n" tag (quantity only, no margin values). Add the line "Bought today (CNC) and F&O positions: Personal trades (T-391)". T-391 keeps MIS/NRML/CNC positions and their day P&L, so there is one owner per subject.
2. **Define day change and restore it per row.**
   - Why: the KPI "Day change +₹1,842.30" is a typed literal. No row carries a day figure, so it cannot be checked. Today's table has a "DAY CHG%" column (`page.jsx:1030`), and the canvas drops it. The backend turns a missing `day_change_percentage` into 0 (`holdings_sync_service.py:117-121`), which breaks "no assumed numbers".
   - Change: add a Day ₹ column = (qty + T1) × (LTP − Kite `close_price`), with the total as the sum. Any missing row makes the total UNAVAILABLE. Label Total P&L "unrealised, vs your Kite average, before charges".
3. **Honest data age and session states.**
   - Why: "prices Kite 3 s" (strip and KPI) cannot be true with a 60 s poll (spec §3). All six demo stocks are CM_CAS. Their LTP is frozen 15:15-15:35, and their close is known at 15:35 (`session_schedule.yaml:74-84`), so the tile "cached values · as of 15:29" shows an auction-frozen price with no label. The token-expired path (snapshot fallback with `X-Kite-Reauth-Required`, `zerodha_service.py:373-388`) has no state.
   - Change: count the age up from the quote time. From 15:15 grey CAS rows: "auction 15:15-15:35 · close after 15:35". Non-CAS rows stay live to 15:30. Add a state "Kite login expired (06:00) · snapshot as of <syncedAt>".
4. **The phone over plain-HTTP LAN.**
   - Why: M6 refuses account balances on the LAN (`web-access.mjs:126`). Yet Phone.dc.html shows quantity @ average and ₹ P&L per holding, which is equally sensitive. It also has no sync time or age. The drawer's `POST /portfolio/insights` is refused on a read-only phone (`web-access.mjs:166`).
   - Change: the user decides, and the spec records the decision. The options are (a) P&L % and quantity only until HTTPS, or (b) ₹ values allowed. Either way, add "synced hh:mm · prices as of", and say that facts on the phone are GET-only.
5. **Teaching built for this page.**
   - Why: Teaching.dc.html is the Market insight canvas. The glossary is PCR, OI build-up, max pain, IV and Model POP. The comparison block is "Who is building positions? · ATM ±2". The after-close review is corridor PCR. Only the WEIGHT 19.1% why-chip belongs here. The tour has 3 steps against its own "4-6 steps" rule.
   - Change: the glossary covers weight, average cost (Kite), T1, pledged, day change vs close, unrealised P&L, drawdown from the 52-week high, third-party consensus, and "rule-based, unproven". The tour gets 4 steps.
6. **Nothing dropped.**
   - Why: §8 says the table keeps filter chips and the imported-list toolbar, and that the drawer keeps beta, PE, red flags, fundamentals and peers. Main.dc.html draws none of them. The ticker filter and column sort (`page.jsx:907,1055-1064`) are not mapped.
   - Change: draw the filter (ticker, in profit / in loss), sortable headers, the import toolbar, and those drawer facts with their source and date.

## 3. Should-fix

- Sector: Kite holdings carry no sector. The backend writes "Unknown" (`holdings_sync_service.py:129`), so live sector weights would be one "Unknown" row. Name the source, and show "Unknown x%".
- "Analyst coverage (third-party) 28 analysts · as of 30 Sep": name the provider.
- Phone amounts use `toFixed` ("-₹6777.60"); use the Indian grouping used on the PC ("₹2,97,002.90").
- Never render the sync status `account` (a nickname) from `holdings_sync_status`.
- The Learn pill is about 20 px tall (2 px padding), below the 24 px minimum.
- `GET /zerodha/holdings` triggers a sync that rewrites the snapshot. A phone GET then makes a Kite call and a write; rate-limit it or serve the cache to the LAN.

## 4. Domain and accessibility errors

- T1 and pledged quantities are omitted (Kite portfolio docs, `t1_quantity`, `collateral_quantity`; `holdings_sync_service.py:109`).
- Day change defaults to 0 (`holdings_sync_service.py:117-121`; `zerodha_service.py:191`).
- A 15:29 cached price is shown unlabelled for CAS stocks (`session_schedule.yaml:76-77`).
- Light theme: `--down` #b0520f on the selected row `--s3` #e6e9ee is 4.25:1. This fails 4.5:1 at 12.5 px. On white it is 5.17:1.
- Up vs down is 1.22:1 dark (#79b8ff/#f0883e) and 1.29:1 light, so colour alone cannot carry the meaning. The printed "+"/"-" sign does, so keep it everywhere, including zero.
- These pass: dark `--down` on `--s1` 6.90:1, `--up` 8.42:1, `--dim` on `--s2` 5.62:1, DEMO pill 12.41:1.
- Arithmetic verified: invested ₹2,92,067.00, current ₹2,97,002.90, P&L +₹4,935.90 (+1.69%), 4 / 2, top 3 (ITC, HDFCBANK, RELIANCE) 60.5%, RELIANCE weight 19.1%, from the 52-week high -15.3% (1/1.18 − 1).

## 5. Keep

- Kite holdings are primary and the imported list is labelled "separate from Kite". The two are never mixed.
- Every advice, probability, win rate and "⚡ AI" label is removed. The weight why-text reads "not a call to act".
- "In profit / in loss" is a count, not a rate.
- The page makes no margins call (M6 respected).
- The drawer opens on demand, and the chart is opened through Live chart only.
- Prices follow the exchange calendar (not the browser's 15:30), and SSE is paused while the tab is hidden.
- P&L carries a printed sign, and number columns use tabular figures.
- The phone is read-only.
